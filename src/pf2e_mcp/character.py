"""Compact summary of a Fantasy Grounds PF2e character export (XML), for tactics and spell advice."""
import re
import unicodedata
from xml.etree.ElementTree import ParseError

from .details import characters

SKILL_ATTR = {'acrobatics': 'dexterity', 'arcana': 'intelligence', 'athletics': 'strength', 'crafting': 'intelligence',
              'deception': 'charisma', 'diplomacy': 'charisma', 'intimidation': 'charisma', 'medicine': 'wisdom',
              'nature': 'wisdom', 'occultism': 'intelligence', 'performance': 'charisma', 'religion': 'wisdom',
              'society': 'intelligence', 'stealth': 'dexterity', 'survival': 'wisdom', 'thievery': 'dexterity',
              'perception': 'wisdom'}


def _t(e, path, default=''):
    v = e.findtext(path)
    return v.strip() if v and v.strip() else default


def _i(e, path):
    try:
        return int(float(_t(e, path, '0')))
    except ValueError:
        return 0


def _kids(e, path):
    """Children of e/path, or [] if absent (avoids Element truth tests)."""
    x = e.find(path)
    return list(x) if x is not None else []


def _base_spell(n):
    n = n.replace('\\n', '').strip()
    n = re.sub(r'^[\s*]*(\((?:S|B)\)\s*)+', '', n)
    n = re.sub(r'^\*', '', n)
    return re.sub(r'\s*\((?:MA|Split Slot)\)', '', n).strip()


def summarize(c):
    """c: the <character> element."""
    attrs = {a.tag: _i(a, 'bonus') for a in _kids(c, 'abilities')}
    out = {
        'name': _t(c, 'name'), 'level': _i(c, 'level'),
        'classes': [f"{_t(x, 'name')} {_t(x, 'level')}" for x in _kids(c, 'classes')],
        'ancestry': _t(c, 'race'), 'background': _t(c, 'background'), 'size': _t(c, 'size'),
        'speed': _i(c, 'speed/total'), 'attribute_modifiers': attrs,
        'hp_max': _i(c, 'hp/total') or (_i(c, 'hp/classtotal') + _i(c, 'hp/ancestry')), 'ac': _i(c, 'ac/totals/general'),
        'saves': {s.tag: {'total': _i(s, 'total'), 'rank': _t(s, 'proflevel')} for s in _kids(c, 'saves')},
        'languages': [_t(x, 'name') for x in _kids(c, 'languagelist') if _t(x, 'name')],
    }
    skills = {}
    for s in _kids(c, 'skilllist'):
        label = _t(s, 'label')
        sub = _t(s, 'sublabel')
        name = f'{label} ({sub})' if sub else label
        attr = SKILL_ATTR.get(label.lower(), 'intelligence' if label.lower() == 'lore' else None)
        rank = _t(s, 'proflevel', 'untrained')
        if rank == 'untrained' and label.lower() != 'perception':
            continue
        total = _i(s, 'total') if s.find('total') is not None else _i(s, 'prof') + attrs.get(attr, 0) + _i(s, 'misc')
        skills[name] = {'rank': rank, 'total': total}
    out['skills'] = skills
    casting = []
    for sc in _kids(c, 'spellset'):
        entry = {'name': _t(sc, 'label'), 'tradition': _t(sc, 'tradition'),
                 'type': 'focus' if _t(sc, 'castertype') == 'points' else (_t(sc, 'castertype') or 'prepared'),
                 'spell_dc': _i(sc, 'dc/total') or None}
        slots, spells = {}, {}
        for lv in _kids(sc, 'levels'):
            rank = _i(lv, 'level')
            avail = _i(sc, f'availablelevel{rank}')
            names = sorted({_base_spell(_t(s, 'name')) for s in _kids(lv, 'spells') if _t(s, 'name')}, key=str.lower)
            names = [n for n in names if not re.search(r'dummy|to be determined', n, re.I)]
            if avail and entry['type'] != 'focus':
                slots['cantrips' if rank == 0 else f'rank {rank}'] = avail
            if names:
                spells['cantrips' if rank == 0 else f'rank {rank}'] = names
        entry['slots_per_day'] = slots
        entry['spells'] = spells
        if slots or spells:
            casting.append(entry)
    out['spellcasting'] = casting
    out['focus_points'] = _i(c, 'sp/total')
    out['feats'] = sorted({f"{_t(x, 'name')} ({_t(x, 'level', '?')})" for x in _kids(c, 'featlist') if _t(x, 'name')}, key=str.lower)
    out['class_and_ancestry_features'] = sorted({_t(x, 'name') for x in _kids(c, 'specialabilitylist') if _t(x, 'name')}, key=str.lower)
    weapons = []
    for w in _kids(c, 'weaponlist'):
        dmg = ', '.join(f"{_t(d, 'dice')}{'+' + _t(d, 'bonus') if _i(d, 'bonus') else ''} {_t(d, 'type')}".strip()
                        for d in _kids(w, 'damagelist') if _t(d, 'dice'))
        weapons.append({'name': _t(w, 'name'), 'attack': _i(w, 'attack1'), 'damage': dmg, 'traits': _t(w, 'traits')})
    out['weapons'] = weapons
    worn, consumables, other = [], [], []
    for it in _kids(c, 'inventorylist'):
        name = _t(it, 'name')
        if not name:
            continue
        carried = _i(it, 'carried')  # 0 not carried, 1 carried, 2 equipped/worn
        typ = (_t(it, 'type') + ' ' + _t(it, 'traits')).lower()
        count = _i(it, 'count') or 1
        if carried == 0:
            continue
        if re.search(r'consumable|potion|elixir|scroll|talisman|alchemical|oil|bomb|ammunition|wand', typ):
            consumables.append(f'{name} x{count}' if count > 1 else name)
        elif carried == 2:
            worn.append(name)
        else:
            other.append(name)
    out['equipped_or_invested'] = worn
    out['consumables'] = consumables
    out['other_carried'] = other
    return out


def _key(s):
    """Comparable form of a name in any script: no case, accents or punctuation."""
    s = ''.join(c for c in unicodedata.normalize('NFKD', s) if not unicodedata.combining(c)).casefold()
    return ' '.join(re.findall(r'\w+', s.replace('_', ' ')))


def exports(directory):
    return sorted((p for p in directory.iterdir() if p.suffix.lower() == '.xml'), key=lambda p: p.name.casefold())


def find(directory, name):
    """(file, <character>) for a file name or a character's name. LookupError if there is none or more than one."""
    files, want = exports(directory), _key(name)
    if not want:
        raise LookupError('Empty name.')
    hits = [p for p in files if p.stem.casefold() == name.strip().casefold()] or [p for p in files if _key(p.stem) == want]
    if len(hits) == 1:
        found = characters(hits[0])
        if len(found) == 1:
            return hits[0], found[0]
        same = [c for c in found if _key(_t(c, 'name')) == want]
        if len(same) == 1:
            return hits[0], same[0]
        raise LookupError(f"{hits[0].name} has several characters. Name one: {', '.join(_t(c, 'name') for c in found)}.")
    if not hits:
        inside = []
        for p in files:
            try:
                inside += [(p, c) for c in characters(p) if _key(_t(c, 'name')) == want]
            except (ParseError, ValueError, OSError):
                continue
        if len(inside) == 1:
            return inside[0]
        hits = [p for p, _ in inside] or [p for p in files if want in _key(p.stem)]
        if not inside and len(hits) == 1:
            return find(directory, hits[0].stem)
    if hits:
        raise LookupError(f'"{name}" fits several exports: {", ".join(dict.fromkeys(p.stem for p in hits))}. Give the full file name.')
    raise LookupError(f'No export named "{name}". Use list_characters.')
