"""Build the local SQLite index from public sources.

Sources:
  foundry  Foundry VTT pf2e system data (packs/pf2e), pre-Remaster and Remaster. Cloned on first run.
  fg-orc   The free PF2-ORC-*.mod modules installed with Fantasy Grounds (never purchased modules).

Usage: pf2e-mcp-index [--update]   (--update pulls the latest Foundry data first)
"""
import argparse
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile

from . import freshness, renames
from .common import DB_PATH, FG_MODULE_GLOB, FG_MODULES, FOUNDRY_DIR, FOUNDRY_REPO, HOME, clean_text, norm

# Foundry packs that are not rules records (adventure bestiaries, journals, macros...).
SKIP_PACK_WORDS = ('bestiary', 'journals', 'macros', 'rollable-tables', 'iconics', 'pregens', 'criticaldeck', 'vehicles',
                   'npc-gallery', 'hazards', 'kingmaker', 'adventure', 'pathfinder-society-boons', 'action-macros')
FOUNDRY_FIELDS = {
    'spell': ('damage', 'heightening', 'defense', 'area', 'range', 'target', 'duration', 'time', 'cost', 'requirements', 'counteraction'),
    'feat': ('actionType', 'actions', 'prerequisites', 'frequency', 'category', 'maxTakable', 'subfeatures'),
    'action': ('actionType', 'actions', 'frequency', 'category'),
    'class': ('hp', 'keyAbility', 'perception', 'savingThrows', 'attacks', 'defenses', 'trainedSkills', 'spellcasting', 'classDC', 'items'),
    'ancestry': ('hp', 'speed', 'size', 'boosts', 'flaws', 'vision', 'languages', 'additionalLanguages', 'reach', 'items'),
    'heritage': ('ancestry',),
    'background': ('boosts', 'trainedSkills', 'items'),
    'deity': ('domains', 'font', 'sanctification', 'skill', 'attribute', 'weapons', 'spells', 'category'),
}
ITEM_FIELDS = ('price', 'bulk', 'usage', 'damage', 'group', 'range', 'reload', 'hands', 'category', 'baseItem', 'bonus', 'bonusDamage',
               'acBonus', 'dexCap', 'strength', 'checkPenalty', 'speedPenalty', 'hardness', 'hp', 'runes', 'apex', 'uses', 'consumableType',
               'stackGroup', 'speed', 'specific')
SKIP_TYPES = {'npc', 'hazard', 'vehicle', 'character', 'familiar', 'party', 'army'}  # creatures: not indexed
ITEM_TYPES = {'equipment', 'weapon', 'armor', 'shield', 'consumable', 'ammo', 'backpack', 'treasure', 'kit'}

FG_SKIP = {'image', 'imagedata', 'library', 'list', 'lists', 'refmanualdata', 'refmanualindex', 'tables', 'battle',
           'treasureparcels', 'npc', 'npcdata', 'skills'}
FG_TYPE = {'feats': 'feat', 'spells': 'spell', 'classes': 'class', 'equipment': 'item', 'magicitems': 'item', 'weapon': 'item',
           'armor': 'item', 'backgrounds': 'background', 'races': 'ancestry', 'ancestries': 'ancestry', 'activity': 'action',
           'traits': 'trait', 'trait': 'trait', 'affliction': 'affliction'}
FG_NESTED = ('classfeatures', 'racialtraits', 'lookupdata_features', 'heritages', 'features')


def schema(db):
    db.executescript('''
        DROP TABLE IF EXISTS records; DROP TABLE IF EXISTS records_fts;
        CREATE TABLE records (id INTEGER PRIMARY KEY, source TEXT, book TEXT, type TEXT, category TEXT, name TEXT, nname TEXT,
                              level INTEGER, rarity TEXT, traits TEXT, remaster INTEGER, payload TEXT, text TEXT);
        CREATE INDEX records_nname ON records(nname);
        CREATE VIRTUAL TABLE records_fts USING fts5(name, text, content='records', content_rowid='id');
    ''')


def git(*args):
    try:
        subprocess.run(['git', *args], check=True)
    except FileNotFoundError:
        sys.exit('git is not installed: https://git-scm.com/downloads')
    except subprocess.CalledProcessError:
        sys.exit('The download failed (see above). Check the internet connection and run pf2e-mcp-index again.')


def remove(folder):
    def writable(func, path, _):  # git's files are read-only, which stops deleting on Windows
        os.chmod(path, 0o700)
        func(path)
    if folder.exists():
        shutil.rmtree(folder, onerror=writable)


def update():
    """Fetch the newest Foundry data."""
    if FOUNDRY_DIR != HOME / 'foundry':
        git('-C', str(FOUNDRY_DIR), 'pull', '--ff-only')  # the user's own copy: stay on its branch
        return
    # Foundry starts a new main branch now and then; a pull would stay on the old one.
    git('-C', str(FOUNDRY_DIR), 'fetch', '--depth', '1', 'origin', 'HEAD')
    git('-C', str(FOUNDRY_DIR), 'checkout', '--quiet', '--detach', 'FETCH_HEAD')


def foundry(db):
    if not (FOUNDRY_DIR / 'packs').exists():
        if FOUNDRY_DIR.exists() and any(FOUNDRY_DIR.iterdir()) and FOUNDRY_DIR != HOME / 'foundry':
            sys.exit(f'{FOUNDRY_DIR} (PF2E_MCP_FOUNDRY) has no Foundry data in packs/. Set it to an empty folder or to a copy of the pf2e data.')
        print('Downloading the Foundry pf2e data (about 400 MB)...', file=sys.stderr)
        # Into a second folder first, so that an interrupted download is simply started again.
        part = FOUNDRY_DIR.with_name(FOUNDRY_DIR.name + '.part')
        remove(part)
        part.parent.mkdir(parents=True, exist_ok=True)
        git('clone', '--depth', '1', '--filter=blob:none', '--sparse', FOUNDRY_REPO, str(part))
        git('-C', str(part), 'sparse-checkout', 'set', 'packs/pf2e')
        remove(FOUNDRY_DIR)  # empty, or left over from an interrupted download
        part.replace(FOUNDRY_DIR)
    root = FOUNDRY_DIR / 'packs' / 'pf2e'
    n = 0
    for path in root.rglob('*.json'):
        rel = path.relative_to(root)
        if path.name.startswith('_') or any(w in rel.parts[0] for w in SKIP_PACK_WORDS):
            continue
        try:
            d = json.loads(path.read_text(encoding='utf-8'))
        except (ValueError, OSError):
            continue
        if not isinstance(d, dict) or 'system' not in d or not d.get('name') or d.get('type') in SKIP_TYPES:
            continue
        s = d['system']
        t = d.get('type')
        pub = s.get('publication') or {}
        lvl = s.get('level')
        lvl = lvl.get('value') if isinstance(lvl, dict) else lvl
        traits = s.get('traits') or {}
        payload = {k: s[k] for k in FOUNDRY_FIELDS.get(t, ITEM_FIELDS if t in ITEM_TYPES else ()) if s.get(k) not in (None, '', [], {})}
        if traits.get('traditions'):
            payload['traditions'] = traits['traditions']
        if s.get('rules'):
            payload['rules'] = s['rules']
        payload['pack'] = rel.parts[0]
        text = clean_text((s.get('description') or {}).get('value', ''))
        cat = s.get('category') if isinstance(s.get('category'), str) else None
        db.execute('INSERT INTO records (source, book, type, category, name, nname, level, rarity, traits, remaster, payload, text) '
                   'VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                   ('foundry', pub.get('title') or '', t, cat, d['name'], norm(d['name']), lvl if isinstance(lvl, int) else None,
                    traits.get('rarity'), ', '.join(traits.get('value') or []), 1 if pub.get('remaster') else 0,
                    json.dumps(payload, ensure_ascii=False), text))
        n += 1
    return n


def _fg_actions(e):
    a = e.find('actions')
    if a is None or len(a) == 0:
        return None
    out = []
    for c in a:
        d = {k.tag: (k.text or '').strip() for k in c if len(k) == 0 and (k.text or '').strip()}
        for lst in ('damagelist', 'heallist'):
            sub = c.find(lst)
            if sub is not None:
                d[lst] = [{k.tag: (k.text or '').strip() for k in x if (k.text or '').strip()} for x in sub]
        out.append(d)
    return out


def _fg_records(node, ctx):
    for c in node:
        if c.find('name') is not None and len(c) > 1:
            yield c, ctx
            for sub in FG_NESTED:
                s = c.find(sub)
                if s is not None:
                    for f in s:
                        if f.find('name') is not None:
                            yield f, ctx + [sub]
        elif c.tag not in FG_SKIP:
            yield from _fg_records(c, ctx + [c.tag])


def fg_orc(db):
    n = 0
    for mod in sorted(FG_MODULES.glob(FG_MODULE_GLOB)):
        try:
            z = zipfile.ZipFile(mod)
        except (zipfile.BadZipFile, OSError) as e:
            print(f'skipping {mod.name}: {e}', file=sys.stderr)
            continue
        with z:
            names = z.namelist()
            book = mod.stem.replace('PF2-ORC-', '')
            for member in ('db.xml', 'client.xml'):
                if member not in names:
                    continue
                try:
                    root = ET.parse(io.BytesIO(z.read(member))).getroot()
                except (ET.ParseError, zipfile.BadZipFile, OSError) as e:
                    print(f'skipping {mod.name}/{member}: {e}', file=sys.stderr)
                    continue
                conts = []
                for c in root:
                    conts += [(x.tag, x) for x in c] if c.tag == 'reference' else [(c.tag, c)]
                for tag, c in conts:
                    if tag in FG_SKIP:
                        continue
                    for r, ctx in _fg_records(c, []):
                        t = 'classfeature' if 'classfeatures' in ctx else ('ancestryfeature' if 'racialtraits' in ctx else FG_TYPE.get(tag, tag))
                        fields = {}
                        text_parts = []
                        for k in r:
                            if k.tag == 'actions' and len(k):
                                continue
                            v = ' '.join(''.join(k.itertext()).split())
                            if not v or k.tag in FG_NESTED:
                                continue
                            if k.tag in ('text', 'description', 'effects', 'effectsbenefits', 'heightened', 'success', 'failure',
                                         'critsuccess', 'critfailure', 'special', 'howtouse'):
                                text_parts.append(v)
                                if k.tag == 'heightened':
                                    fields['heightened'] = v
                            else:
                                fields[k.tag] = v
                        acts = _fg_actions(r)
                        if acts:
                            fields['actions'] = acts
                        nested_auto = [x.text.strip() for x in r.iter('automation') if (x.text or '').strip()]
                        if nested_auto:
                            fields['automation_all'] = ''.join(nested_auto)
                        lvl = fields.get('level')
                        name = fields.get('name', '').strip()
                        db.execute('INSERT INTO records (source, book, type, category, name, nname, level, rarity, traits, remaster, payload, text) '
                                   'VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                                   ('fg-orc', book, t, fields.get('lookupdatatype') or fields.get('category'), name, norm(name),
                                    int(lvl) if (lvl or '').isdigit() else None, None, fields.get('traits', ''), 1,
                                    json.dumps(fields, ensure_ascii=False), '\n'.join(text_parts)))
                        n += 1
    return n


def main():
    ap = argparse.ArgumentParser(description='Build the local rules index.')
    ap.add_argument('--update', action='store_true', help='pull the latest Foundry data first')
    args = ap.parse_args()
    HOME.mkdir(parents=True, exist_ok=True)
    if args.update and (FOUNDRY_DIR / '.git').exists():
        update()
    tmp = DB_PATH.with_suffix('.tmp')
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(tmp)
    schema(db)
    nf = foundry(db)
    if not nf:
        db.close()
        tmp.unlink()
        sys.exit(f'No Foundry records found in {FOUNDRY_DIR}. The old index, if any, is unchanged. Delete that folder and run pf2e-mcp-index again.')
    ng = fg_orc(db)
    modules = sorted(FG_MODULES.glob(FG_MODULE_GLOB))
    freshness.store(db, FOUNDRY_DIR, modules)
    nr = renames.store(db, FOUNDRY_DIR / 'packs' / 'pf2e')
    db.execute("INSERT INTO records_fts(records_fts) VALUES('rebuild')")
    db.commit()
    db.close()
    tmp.replace(DB_PATH)
    print(f'indexed {nf} Foundry and {ng} FG ORC records and {nr} Remaster name changes into {DB_PATH}')
    names = {m.name for m in modules}
    if gone := freshness.missing(names, names):
        print(f'NOTE: {gone}\nRules questions work without them. Checking Fantasy Grounds sheets for outdated entries does not.')


if __name__ == '__main__':
    main()
