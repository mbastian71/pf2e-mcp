"""PF2e rules lookup MCP server (stdio), built from public sources only.

Sources: Foundry VTT pf2e system data (Remaster and pre-Remaster), the free PF2-ORC modules installed with
Fantasy Grounds, and Archives of Nethys looked up live, but only when the user asks for it or agrees. Build the index first: pf2e-mcp-index
"""
import contextlib
import json
import os
import re
import sqlite3
from pathlib import Path
from typing import Literal

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from . import aon, character, details, editions, feats, freshness, mechanics
from .common import DB_PATH, fts_terms, norm

# Folder with Fantasy Grounds character exports (XML). Unset: the character tools say so, everything else works.
EXPORTS = Path(os.environ['PF2E_MCP_EXPORTS']).expanduser() if os.environ.get('PF2E_MCP_EXPORTS') else None
GUIDES = Path(__file__).resolve().parent / 'guides'
ERRATA_URL = 'https://paizo.com/pathfinder/faq'
ASK_AON = ('Call the aon tool without user_agreed: it answers from its cache, or tells you to ask the user before it '
           'contacts Archives of Nethys.')
ITEM_TYPES = {'equipment', 'weapon', 'armor', 'shield', 'consumable', 'treasure', 'backpack', 'ammo', 'kit'}

mcp = MCPServer(
    'pf2e-rules',
    instructions=(
        'Pathfinder 2e rules data from public sources: Foundry VTT pf2e data ("foundry", Remaster and pre-Remaster, '
        'with machine-readable rule elements), the free Fantasy Grounds ORC modules ("fg-orc", with FG automation '
        'strings and spell actions; reference only: search and get use them when Foundry has nothing, or with source="fg-orc" when you check '
        'a Fantasy Grounds sheet or its automation, or when Foundry and Archives of Nethys disagree), optional live Archives of Nethys lookups (aon, aon_record) and the user\'s FG character '
        'exports (list_characters, character, and for checking a sheet character_details, character_outdated and character_feats). Prefer Remaster records unless the user asks about pre-Remaster content. '
        'Old names lead to the Remaster record: when a name changed, tell the user both names. '
        'Foundry is community-maintained: when it disagrees with Archives of Nethys, also read the module\'s version (get with '
        'source="fg-orc"), tell the user what each of the three says and cite the record text instead of picking one silently. '
        'When the local data has no answer, try aon: it answers from its cache without asking. Contacting the '
        'Archives of Nethys website needs a yes from the user (user_agreed), unless they explicitly asked to check it. It has what the local index lacks: creatures, and the pre-Remaster versions of '
        'remastered rules. This server does not check errata. When sources disagree or a rule looks wrong, say so and give '
        f'the user the link to Paizo\'s FAQ and errata, {ERRATA_URL}; the page blocks automated access, so do not fetch it. '
        'If a result has data_warning, the local rules data is outdated: tell the user what it says. data_status checks it at any time. '
        'Before giving strategy or advice, checking a character for mistakes (audit), or reading a character export the user gives you '
        '(Pathbuilder, Foundry, Fantasy Grounds), read the matching template with the guide tool.'
    ),
)


def _exports():
    if EXPORTS is None:
        raise ToolError('No export folder: set PF2E_MCP_EXPORTS to the folder with the character exports (XML).')
    if not EXPORTS.is_dir():
        raise ToolError(f'No export folder at {EXPORTS} (PF2E_MCP_EXPORTS).')
    return EXPORTS


def _export(name):
    """(file, <character>) of an export. Only files inside the export folder are ever opened."""
    folder = _exports()
    if re.search(r'[/\\]', name):
        raise ToolError(f'"{name}": give only the name, without a folder. The file must be in {folder}. Use list_characters.')
    name = re.sub(r'\.xml$', '', name.strip(), flags=re.I)
    try:
        path, c = character.find(folder, name)
    except LookupError as e:
        raise ToolError(str(e)) from e
    except (SyntaxError, ValueError, OSError) as e:  # ParseError is a SyntaxError
        raise ToolError(f'Could not read {name}.xml: {e}') from e
    if not path.resolve().is_relative_to(folder.resolve()):
        raise ToolError(f'No export named "{name}". Use list_characters.')
    return path, c


def _db():
    if not DB_PATH.exists():
        raise ToolError(f'No index at {DB_PATH}. Run: pf2e-mcp-index')
    db = sqlite3.connect(f'file:{DB_PATH}?mode=ro', uri=True)
    db.row_factory = sqlite3.Row
    return contextlib.closing(db)


def _or_ask(found):
    if found is None:
        raise ToolError('Not in the cache, so this would contact the Archives of Nethys website. Ask the user first, then '
                        'call again with user_agreed=true.')
    return found


def _row(r, text_limit=4000):
    d = {k: r[k] for k in ('source', 'book', 'type', 'category', 'name', 'level', 'rarity', 'traits')}
    d['remaster'] = bool(r['remaster'])
    d['data'] = json.loads(r['payload'])
    d['text'] = r['text'][:text_limit] + ('…' if len(r['text']) > text_limit else '')
    return d


def _unique(rows):
    """Without repeats: FG lists some features once per class with the same text."""
    seen, out = set(), []
    for r in rows:
        key = (r['source'], r['type'], ' '.join(r['text'].split()))
        if not r['text'] or key not in seen:
            seen.add(key)
            out.append(r)
    return out


def _filters(type_, source, remaster):
    sql, args = '', []
    if type_:
        sql += ' AND r.type = ?'
        args.append(type_)
    if source:
        sql += ' AND r.source = ?'
        args.append(source)
    if remaster is not None:
        sql += ' AND r.remaster = ?'
        args.append(1 if remaster else 0)
    return sql, args


def _terms(text, what):
    t = fts_terms(text)
    if not t:
        raise ToolError(f'Empty {what}.')
    return t


def _find(db, name, type_=None, source=None):
    """Records with exactly this name (spelling variants aside), Remaster first."""
    sql, args = _filters(type_, source, None)
    return db.execute(f'SELECT * FROM records r WHERE r.nname = ?{sql} ORDER BY r.remaster DESC, r.source', [norm(name), *args]).fetchall()


def _similar(db, name, type_=None, source=None):
    sql, args = _filters(type_, source, None)
    rows = db.execute(f'SELECT r.name FROM records_fts f JOIN records r ON r.id = f.rowid WHERE records_fts MATCH ?{sql} '
                      'ORDER BY bm25(records_fts, 10.0, 1.0) LIMIT 20', ['name : ' + ' '.join(_terms(name, 'name')), *args]).fetchall()
    return list(dict.fromkeys(r['name'] for r in rows))[:8]


KIND_TYPES = {'spell': {'spell'}, 'feat': {'feat'}, 'equipment': ITEM_TYPES | {'item'}}


def _changes(db, name, type_=None):
    """What the Remaster did to this old name: [{old_name, kind, status, new_name, targets}]."""
    try:
        rows = db.execute('SELECT * FROM renames WHERE nold = ?', [norm(name)]).fetchall()
    except sqlite3.OperationalError as e:
        raise ToolError('The index was built by an older version. Run: pf2e-mcp-index') from e
    return [{'old_name': r['old'], 'kind': r['kind'], 'status': r['status'], 'new_name': r['new'] or None, 'targets': json.loads(r['targets'])}
            for r in rows if not type_ or type_ in KIND_TYPES.get(r['kind'], {type_})]


def _public(changes):
    return [{k: v for k, v in c.items() if k != 'targets'} for c in changes]


def _successors(db, changes, type_=None, source=None):
    """Remaster records the old name leads to."""
    out = {}
    for c in changes:
        for t in c['targets']:
            for r in _find(db, t, type_, source):
                if r['remaster'] and (type_ or r['type'] in KIND_TYPES.get(c['kind'], {r['type']})):
                    out[r['id']] = r
    return list(out.values())


def _need_orc(source):
    """Don't answer "nothing found" when the modules were asked for and aren't there."""
    if source == 'fg-orc' and (gone := freshness.orc_missing()):
        raise ToolError(f'Not found, but the data is incomplete. {gone}')


def _not_found(db, name, type_=None, source=None, what='Nothing'):
    _need_orc(source)
    similar = _similar(db, name, type_, source)
    hint = f' Similar names, not necessarily what is meant: {"; ".join(similar)}.' if similar else ''
    return ToolError(f'{what} named "{name}" in the local data.{hint} Try the search tool first. If that finds nothing either: {ASK_AON}')


@mcp.tool()
def search(query: str, type: str | None = None, source: str | None = None, remaster: bool | None = None, limit: int = 15) -> list[dict]:
    """Full-text search over names and rules text in the local data. All words must appear; if no record has them all,
    the closest ones come back marked partial_match.

    query: words to find, e.g. "darkvision heritage" or "persistent fire damage".
    type: optional record type. Foundry types: spell, feat, action, effect, condition, deity, ancestry, heritage,
          background, class, equipment, weapon, armor, shield, consumable, ammo, treasure, backpack, kit.
          FG types: spell, feat, classfeature, ancestryfeature, item, action, background, class, ancestry,
          lookupdata (heritages, bloodlines, domains, deities...), trait, affliction.
    If the query is the old name of something the Remaster renamed or removed, the first entries say so (old_name, status,
    new_name).
    source: leave it out for rules questions: Foundry answers, and the free Fantasy Grounds modules only if Foundry has nothing.
    "fg-orc" searches those modules only, for work on FG sheets and automation. remaster: true/false to restrict to Remaster or
    pre-Remaster records.
    """
    sql, args = _filters(type, source, remaster)
    with _db() as db:
        changes = _public(_changes(db, query, type))
        terms = _terms(query, 'query')

        def run(match, sql, args):
            return db.execute(
                "SELECT r.source, r.book, r.type, r.name, r.level, r.remaster, snippet(records_fts, 1, '[', ']', '…', 12) AS snip "
                f'FROM records_fts f JOIN records r ON r.id = f.rowid WHERE records_fts MATCH ?{sql} '
                'ORDER BY bm25(records_fts, 10.0, 1.0) LIMIT ?', [match, *args, max(1, min(limit, 50))]).fetchall()

        # Foundry first; the FG modules only fill gaps, unless they are asked for.
        scopes = [(sql, args)] if source else [(sql + ' AND r.source = ?', [*args, s]) for s in ('foundry', 'fg-orc')]
        rows = next((r for s in scopes if (r := run(' '.join(terms), *s))), [])
        partial = not rows and len(terms) > 1
        if partial:
            rows = next((r for s in scopes if (r := run(' OR '.join(terms), *s))), [])
    if not rows and not changes:
        _need_orc(source)
        raise ToolError(f'Nothing in the local data matches "{query}" with these filters. Try fewer words or filters first. If that '
                        f'finds nothing either: {ASK_AON}')
    return changes + [{'name': r['name'], 'source': r['source'], 'book': r['book'], 'type': r['type'], 'level': r['level'],
             'remaster': bool(r['remaster']), 'snippet': r['snip'], **({'partial_match': True} if partial else {})} for r in rows]


@mcp.tool()
def get(name: str, type: str | None = None, source: str | None = None, include_legacy: bool = False) -> dict:
    """Every record with this name from Foundry. The free Fantasy Grounds modules only fill in when Foundry has no Remaster
    record; also_in_fg_orc says that they have one too. source="fg-orc" reads theirs: use it to check a Fantasy Grounds
    sheet or its automation, or as a third source when Foundry and Archives of Nethys disagree. Each record has remaster: true/false.

    Foundry records include rule elements and spell damage/heightening; FG records include the automation string
    and spell actions. Pre-Remaster Foundry records are left out unless include_legacy is true or no Remaster record
    exists. An old name (Magic Missile, True Strike, flat-footed...) leads to the Remaster record, and remaster_changes says
    what happened to the name: tell the user. The old text itself is mostly not in the local data: try the aon tool.
    """
    with _db() as db:
        rows = _find(db, name, type, source)
        changes = _changes(db, name, type)
        successors = [] if any(r['remaster'] for r in rows) else _successors(db, changes, type, source)
        if not rows and not changes:
            raise _not_found(db, name, type, source)
    in_fg = False
    if not source and any(r['remaster'] and r['source'] == 'foundry' for r in [*rows, *successors]):
        in_fg = any(r['source'] == 'fg-orc' for r in [*rows, *successors])
        rows, successors = ([r for r in a if r['source'] == 'foundry'] for a in (rows, successors))
    has_remaster = any(r['remaster'] for r in rows if r['source'] == 'foundry')
    keep = [r for r in rows if include_legacy or r['remaster'] or not has_remaster]
    out = {'records': [_row(r) for r in _unique(successors + keep)[:8]]}
    if in_fg:
        out['also_in_fg_orc'] = True
    if changes:
        out['remaster_changes'] = _public(changes)
    if not out['records']:
        out['note'] = f'No record in the local data, only the name change. For the text: {ASK_AON}'
    elif not successors and not any(r['remaster'] for r in keep) and not changes:
        out['note'] = 'Pre-Remaster record, no Remaster version known here. Tell the user it is a legacy rule; aon links versions with new names.'
    if include_legacy and has_remaster and not any(not r['remaster'] for r in rows):
        out['note'] = ('No pre-Remaster record in the local data: Foundry replaced it with the Remaster version. '
                       f'Archives of Nethys has both. {ASK_AON}')
    if warning := freshness.reminder():
        out['data_warning'] = warning
    return out


@mcp.tool()
def data_status() -> dict:
    """Is the local rules data outdated? Compares the Foundry data with the newest rules change on GitHub (asked at most once a day)
    and the free Fantasy Grounds ORC modules in the index with the files installed now. For each: status (current, outdated,
    unknown, missing), detail, and fix: the command the user runs in a terminal. Call it before an audit, or when the user
    asks how current the rules are. unknown is not current: say that it couldn't be checked.
    missing: tell the user that the ORC modules were not found and how to add them."""
    with _db():
        return freshness.status()


@mcp.tool()
def get_many(names: list[str], type: str | None = None, source: str | None = None, text_limit: int = 1200) -> dict:
    """get for up to 25 names in one call, for example all feats or spells of a character. Returns {name: result}; a name
    that isn't found has an "error" with similar names. Texts are cut at text_limit characters (use get for a full one)."""
    if not names:
        raise ToolError('Give at least one name.')
    limit = max(200, min(text_limit, 4000))
    out = {}
    for name in names[:25]:
        try:
            res = get(name, type, source)
        except ToolError as e:
            out[name] = {'error': str(e).split(' Try the search tool')[0]}
            continue
        for r in res['records']:
            if len(r['text']) > limit:
                r['text'] = r['text'][:limit] + '…'
        out[name] = res
    if len(names) > 25:
        out['not_looked_up'] = {'names': names[25:]}
    return out


@mcp.tool(name='aon')
def aon_lookup(name: str, category: str | None = None, user_agreed: bool = False, limit: int = 5, refresh: bool = False) -> list[dict]:
    """Look a name up on Archives of Nethys, which has both pre-Remaster and Remaster rules and all creatures.
    Use it when the local data (search, get) has no answer, or when the user asks for it. Cached answers come back at
    once. Anything else contacts a website and needs the user's yes.

    user_agreed: true only if the user explicitly asked to check Archives of Nethys or agreed to it. Leave it out
    first; if the answer isn't cached, the tool says so, and you ask the user.

    category: optional AoN category, e.g. spell, feat, equipment, creature, ancestry, class, background, deity,
    condition, action, trait. Each result has aon_id and edition: "legacy" means a Remaster version exists,
    so prefer that one and tell the user the name changed if it did. pre_remaster_version / remaster_version list the AoN
    ids of the other version (fetch them with aon_record), other_version_names their names if known. Answers are cached (30 days, empty answers 1 day), so
    repeating a lookup costs nothing; refresh=true bypasses the cache. A result marked stale came from an expired
    cache entry because AoN couldn't be reached.
    """
    if not norm(name):
        raise ToolError('Empty name.')
    try:
        return _or_ask(aon.search(name, category, max(1, min(limit, aon.FETCH_SIZE)), refresh, fetch=user_agreed))
    except aon.AonError as e:
        raise ToolError(f'Archives of Nethys lookup failed: {e}') from e


@mcp.tool()
def aon_record(aon_ids: list[str], user_agreed: bool = False, refresh: bool = False) -> list[dict]:
    """Archives of Nethys records by id, e.g. ["spell-119"], as listed in pre_remaster_version / remaster_version of
    an aon result. One entry per id: the record, or not_found, or unavailable (AoN unreachable and not cached).
    Served from the cache when possible; at most one request for all ids that aren't cached.

    user_agreed: as for aon, only needed when a record isn't cached; a yes to the aon lookup also covers the records
    it links to."""
    if not any(str(i).strip() for i in aon_ids or []):
        raise ToolError('Give at least one AoN id.')
    try:
        return _or_ask(aon.by_id(aon_ids[:20], refresh, fetch=user_agreed))
    except aon.AonError as e:
        raise ToolError(f'Archives of Nethys lookup failed: {e}') from e


@mcp.tool()
def spell_damage(name: str, max_rank: int = 10) -> dict:
    """Damage and healing of a spell by rank: Foundry's total next to every FG damage/heal action as a separate
    option (FG stores alternatives such as 1- vs 2-action versions, damage types to choose from, or save outcomes as
    separate actions). A rank is flagged when Foundry's value matches no FG option (nor all FG options together,
    for spells that FG splits into one action per damage type). Persistent damage is left out. A warning is added
    when FG's own Heightened text says damage grows but no FG action scales (catches spells Foundry doesn't model)."""
    with _db() as db:
        changes = _changes(db, name, 'spell')
        rows = _find(db, name, 'spell')
        if not any(r['remaster'] for r in rows):
            rows = _successors(db, changes, 'spell') or rows
        if not rows:
            raise _not_found(db, name, 'spell', what='No spell')
    fd = next((r for r in rows if r['source'] == 'foundry' and r['remaster']), None) or next((r for r in rows if r['source'] == 'foundry'), None)
    fg = next((r for r in rows if r['source'] == 'fg-orc'), None)
    base = (fd['level'] if fd else None) or (fg['level'] if fg else 1) or 1
    fdp = json.loads(fd['payload']) if fd else {}
    fga = json.loads(fg['payload']).get('actions') if fg else None
    table, differ = [], []
    for rank in range(base, max(base, min(max_rank, 10)) + 1):
        row = {'rank': rank}
        flagged = False
        for label, healing in (('damage', False), ('healing', True)):
            f = mechanics.foundry_damage(fdp, base, rank, healing) if fd else None
            fsig = mechanics.signature(f[0], f[1]) if f and (f[0] or f[1]) else None
            opts = mechanics.fg_damage_options(fga, rank, healing) if fg else []
            if fsig:
                row[f'foundry_{label}'] = fsig
            if opts:
                row[f'fg_{label}_options'] = opts
            if fsig and opts and fsig not in mechanics.fg_candidates(fga, rank, healing):
                flagged = True
        if flagged:
            differ.append(rank)
        table.append(row)
    out_warning = None
    if fg:
        fgp = json.loads(fg['payload'])
        if mechanics.heightening_gap(fgp.get('heightened', ''), fga):
            out_warning = (f"FG's Heightened text says the damage or healing grows ({fgp.get('heightened', '')[:120]}), but none "
                           'of its FG damage/heal actions scales with rank, so FG rolls base damage at every rank.')
    warnings = [out_warning] if out_warning else []
    if not fd or not fg:
        warnings.append(f"Nothing to compare: no {'Foundry' if not fd else 'free FG'} record. ranks_that_differ is empty for that reason only.")
    if not fg and (gone := freshness.orc_missing()):
        warnings.append(gone)
    if fd and not any(k.startswith('foundry_') for row in table for k in row):
        why = 'its formula depends on the character' if fdp.get('damage') else 'it has no damage entry'
        warnings.append(f'No Foundry value: {why}. Read the text.')
    if fg and not any(k.startswith('fg_') for row in table for k in row):
        warnings.append('No FG value: the FG record has no damage or heal action.')
    heightening = fdp.get('heightening') or {}
    step = heightening.get('interval') if heightening.get('type') == 'interval' else None
    said = {int(n) for n in re.findall(r'Heightened \(\+(\d+)\)', fd['text'])} if fd else set()
    if step and said and step not in said:
        warnings.append(f"Foundry's data grows every {step} rank(s), but the rules text says (+{min(said)}). Trust the text, not the "
                        f'Foundry values above rank {base}.')
    effects = [a['label'] for a in fga or [] if a.get('type') == 'effect' and re.search(r'\b(DMG|PERS|FHEAL|REGEN)\b', a.get('label', ''))]
    if effects:
        warnings.append('FG also has damage or healing in effects, which is not compared: ' + ' | '.join(effects[:6]))
    result = {'spell': (fd or fg)['name'], 'base_rank': base,
            'foundry_record': f"{fd['book']} ({'Remaster' if fd['remaster'] else 'pre-Remaster'})" if fd else None,
            'fg_record': f"FG ORC {fg['book']}" if fg else None, 'by_rank': table, 'ranks_that_differ': differ,
            'note': 'Persistent and splash damage are left out. Differences are leads, not verdicts: check the spell text (get tool).'}
    if changes:
        result['remaster_changes'] = _public(changes)
    if warnings:
        result['warnings'] = warnings
    return result


@mcp.tool()
def suggest_fg_automation(name: str, type: str | None = None) -> dict:
    """Translate the Foundry rule elements of a feat, feature, heritage or item into Fantasy Grounds automation
    strings, next to the automation the free FG module currently has. Only unconditional rules with a direct FG
    equivalent are translated; conditional, choice-based and formula rules are listed as manual. Foundry "effect"
    records are temporary buffs and get no automation. Suggestions are a starting point to review."""
    with _db() as db:
        rows = _find(db, name, type)
        if not any(r['remaster'] for r in rows):
            rows = _successors(db, _changes(db, name, type), type) or rows
        if not rows:
            raise _not_found(db, name, type)
    fds = [r for r in rows if r['source'] == 'foundry']
    fd = next((r for r in fds if r['remaster'] and r['type'] != 'effect'), None) or next((r for r in fds if r['type'] != 'effect'), None) \
        or (fds[0] if fds else None)
    if not fd:
        raise ToolError(f'No Foundry record named "{name}".')
    fg = next((r for r in rows if r['source'] == 'fg-orc'), None)
    fgd = json.loads(fg['payload']) if fg else {}
    current = (fgd.get('automation_all') or fgd.get('automation')) if fg else None
    if fd['type'] == 'effect':
        return {'name': fd['name'], 'foundry_record': f"{fd['book']} (effect)", 'suggested_fg_automation': '',
                'needs_manual_work': ['Foundry effect = temporary buff: make it an FG effect, not permanent automation'],
                'fg_orc_current_automation': current}
    payload = json.loads(fd['payload'])
    sugg, manual = mechanics.suggest_automation(payload.get('rules'), item=fd['type'] in ITEM_TYPES, record_name=fd['name'])
    return {'name': fd['name'], 'foundry_record': f"{fd['book']} ({fd['type']})", 'suggested_fg_automation': ''.join(sugg),
            'needs_manual_work': manual, 'fg_orc_current_automation': current,
            **({'warning': gone} if not fg and (gone := freshness.orc_missing()) else {})}


@mcp.tool()
def list_characters() -> list[str]:
    """Names of the Fantasy Grounds character exports (XML) available to the character tool."""
    return [p.stem for p in character.exports(_exports())]


@mcp.tool(name='character')
def character_sheet(name: str) -> dict:
    """Summary of a character from its Fantasy Grounds export: level, classes, attribute modifiers, AC, HP, saves,
    trained skills with the sheet's totals, every spellcasting entry with spell DC, slots per day and spells by rank
    (deduplicated; prepared casters list their whole spellbook), focus points, feats, features, weapons, worn items
    and consumables.

    name: a character name from list_characters (or a file name in the export folder).
    Use this first for questions like "which spells should my wizard cast against undead" or "how can my bard
    handle this negotiation", then look up the rules details of the options with get.
    """
    path, c = _export(name)
    return {'file': path.name, **character.summarize(c)}


@mcp.tool()
def character_details(name: str, part: Literal['build', 'gear', 'spells', 'automation', 'spell_actions', 'notes']) -> str:
    """The values of a Fantasy Grounds export needed to check the sheet for mistakes, one part at a time. For questions
    and advice, character is enough. Read the guide "audit" first.

    build: attributes, boosts, HP, AC, saves, proficiencies, skills with their parts, feats, features.
    gear: Bulk, coins, items, attacks. spells: entries, DCs, slots, spells by rank. notes: the player's notes.
    automation: effects and the automation of feats, features, items and activities.
    spell_actions: casts, damage, healing and effects of every spell.
    """
    path, c = _export(name)
    return f'FILE {path.name}\n{details.details(c, part)}'


@mcp.tool()
def character_outdated(name: str) -> str:
    """Outdated entries on a Fantasy Grounds sheet. A sheet keeps the copy it was given, so this compares every feat, feature, item
    and spell with the current free modules (Player Core, Player Core 2, GM Core, Monster Core): automation or actions that a
    module update added or changed, copies from pre-Remaster books that have a Remaster version, and old and new versions side by side.
    A difference can also be the player's own correction. Part of the guide "audit"."""
    path, c = _export(name)
    with _db() as db:
        try:
            text = editions.report(c, db)
        except sqlite3.OperationalError as e:
            raise ToolError('The index was built by an older version. Run: pf2e-mcp-index') from e
    return f'FILE {path.name}\n{freshness.orc_note()}{text}'


@mcp.tool()
def character_feats(name: str) -> dict:
    """Feats on a Fantasy Grounds sheet whose level or prerequisites don't fit. Checked are the feat's level, skill ranks, attributes and
    other feats, against the sheet as it is now, not as it was when the feat was taken. unchecked lists the prerequisites that need reading,
    such as a class feature (gm_only: only the group knows, such as an affiliation or something that happened in the story), unknown the feats without a record. A finding is a lead: another rule can waive a prerequisite. Part of the guide "audit"."""
    path, c = _export(name)
    with _db() as db:
        return {'file': path.name, **feats.check(c, db)}


@mcp.tool()
def guide(topic: Literal['advice', 'audit', 'pathbuilder', 'foundry', 'fantasy-grounds']) -> str:
    """Templates to work from. Read the matching one before you start.

    advice: how to build strategy or rules advice on checked facts, with or without a character.
    audit: how to check a character sheet for mistakes, missing choices and wrong Fantasy Grounds automation.
    pathbuilder, foundry, fantasy-grounds: how to read a character export the user gives you in that format: where the
    values are, how to calculate the ones that are missing, and what is easy to misread.
    """
    return (GUIDES / f'{topic}.md').read_text(encoding='utf-8')


@mcp.prompt()
def tactics(situation: str, character: str = '') -> str:
    """Advice for a combat, social or exploration situation, with or without a character."""
    who = (f'Character: {character} (a name for the character tool, or an export: read the guide for its format first).'
           if character else 'No character given: advise for the level and class or role in the situation.')
    return f'Read the guide "advice" and follow it.\n{who}\nSituation: {situation}'


@mcp.prompt()
def audit(character: str, campaign_rules: str = '') -> str:
    """Check a character sheet for mistakes, missing choices and wrong Fantasy Grounds automation."""
    return ('Read the guide "audit" and follow it.\n'
            f'Character: {character} (a name for the character_details tool, an export, or several characters).\n'
            f'Campaign rules: {campaign_rules or "not given; ask as the guide says."}')


def main():
    mcp.run()


if __name__ == '__main__':
    main()
