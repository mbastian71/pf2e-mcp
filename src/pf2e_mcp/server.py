"""PF2e rules lookup MCP server (stdio), built from public sources only.

Sources: Foundry VTT pf2e system data (Remaster and pre-Remaster), the free PF2-ORC modules installed with
Fantasy Grounds, and Archives of Nethys looked up live, but only when the user asks for it or agrees. Build the index first: pf2e-mcp-index
"""
import contextlib
import json
import os
import sqlite3
from pathlib import Path
from typing import Literal

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from . import aon, character, mechanics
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
        'strings and spell actions), optional live Archives of Nethys lookups (aon, aon_record) and the user\'s FG character '
        'exports (list_characters, character). Prefer Remaster records unless the user asks about pre-Remaster content. '
        'Foundry is community-maintained: when sources disagree, say so and cite the record text instead of picking one '
        'silently. When the local data has no answer, try aon: it answers from its cache without asking. Contacting the '
        'Archives of Nethys website needs a yes from the user (user_agreed), unless they explicitly asked to check it. It has what the local index lacks: creatures, and the pre-Remaster versions of '
        'remastered rules. This server does not check errata. When sources disagree or a rule looks wrong, say so and give '
        f'the user the link to Paizo\'s FAQ and errata, {ERRATA_URL}; the page blocks automated access, so do not fetch it. '
        'Before giving strategy or advice, or reading a character export the user gives you '
        '(Pathbuilder, Foundry, Fantasy Grounds), read the matching template with the guide tool.'
    ),
)


def _exports():
    if EXPORTS is None:
        raise ToolError('No export folder: set PF2E_MCP_EXPORTS to the folder with the character exports (XML).')
    if not EXPORTS.is_dir():
        raise ToolError(f'No export folder at {EXPORTS} (PF2E_MCP_EXPORTS).')
    return EXPORTS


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


def _find(db, name, type_=None, source=None, remaster=None):
    sql, args = _filters(type_, source, remaster)
    rows = db.execute(f'SELECT * FROM records r WHERE r.nname = ?{sql} ORDER BY r.remaster DESC, r.source', [norm(name), *args]).fetchall()
    if not rows:
        rows = db.execute(f'SELECT r.* FROM records_fts f JOIN records r ON r.id = f.rowid WHERE records_fts MATCH ?{sql} '
                          'ORDER BY bm25(records_fts, 10.0, 1.0) LIMIT 5', ['name : ' + ' '.join(_terms(name, 'name')), *args]).fetchall()
    return rows


@mcp.tool()
def search(query: str, type: str | None = None, source: str | None = None, remaster: bool | None = None, limit: int = 15) -> list[dict]:
    """Full-text search over names and rules text in the local data (all words must appear).

    query: words to find, e.g. "darkvision heritage" or "persistent fire damage".
    type: optional record type. Foundry types: spell, feat, action, effect, condition, deity, ancestry, heritage,
          background, class, equipment, weapon, armor, shield, consumable, ammo, treasure, backpack, kit.
          FG types: spell, feat, classfeature, ancestryfeature, item, action, background, class, ancestry,
          lookupdata (heritages, bloodlines, domains, deities...), trait, affliction.
    source: "foundry" or "fg-orc". remaster: true/false to restrict to Remaster or pre-Remaster records.
    """
    sql, args = _filters(type, source, remaster)
    with _db() as db:
        rows = db.execute(
            "SELECT r.source, r.book, r.type, r.name, r.level, r.remaster, snippet(records_fts, 1, '[', ']', '…', 12) AS snip "
            f'FROM records_fts f JOIN records r ON r.id = f.rowid WHERE records_fts MATCH ?{sql} '
            'ORDER BY bm25(records_fts, 10.0, 1.0) LIMIT ?', [' '.join(_terms(query, 'query')), *args, max(1, min(limit, 50))]).fetchall()
    if not rows:
        raise ToolError(f'Nothing in the local data matches "{query}" with these filters. Try fewer words or filters first. If that '
                        f'finds nothing either: {ASK_AON}')
    return [{'name': r['name'], 'source': r['source'], 'book': r['book'], 'type': r['type'], 'level': r['level'],
             'remaster': bool(r['remaster']), 'snippet': r['snip']} for r in rows]


@mcp.tool()
def get(name: str, type: str | None = None, source: str | None = None, include_legacy: bool = False) -> dict:
    """Every record with this name from Foundry and the free FG modules, side by side. Each record has
    remaster: true/false.

    Foundry records include rule elements and spell damage/heightening; FG records include the automation string
    and spell actions. Pre-Remaster Foundry records are left out unless include_legacy is true or no Remaster record
    exists. Foundry only keeps pre-Remaster content that was never remastered; for the pre-Remaster version of a
    remastered rule (Magic Missile, True Strike, flat-footed...), try the aon tool.
    """
    with _db() as db:
        rows = _find(db, name, type, source)
    if not rows:
        raise ToolError(f'Nothing named "{name}" in the local data. Try the search tool first. If that finds nothing either: {ASK_AON}')
    has_remaster = any(r['remaster'] for r in rows if r['source'] == 'foundry')
    keep = [r for r in rows if include_legacy or r['remaster'] or not has_remaster]
    out = {'records': [_row(r) for r in keep[:8]]}
    if include_legacy and has_remaster and not any(not r['remaster'] for r in rows):
        out['note'] = ('No pre-Remaster record in the local data: Foundry replaced it with the Remaster version. '
                       f'Archives of Nethys has both. {ASK_AON}')
    return out


@mcp.tool(name='aon')
def aon_lookup(name: str, category: str | None = None, user_agreed: bool = False, limit: int = 5, refresh: bool = False) -> list[dict]:
    """Look a name up on Archives of Nethys, which has both pre-Remaster and Remaster rules and all creatures.
    Use it when the local data (search, get) has no answer, or when the user asks for it. Cached answers come back at
    once. Anything else contacts a website and needs the user's yes.

    user_agreed: true only if the user explicitly asked to check Archives of Nethys or agreed to it. Leave it out
    first; if the answer isn't cached, the tool says so, and you ask the user.

    category: optional AoN category, e.g. spell, feat, equipment, creature, ancestry, class, background, deity,
    condition, action, trait. Each result has aon_id, and pre_remaster_version / remaster_version lists the AoN ids
    of the other version (fetch them with aon_record). Answers are cached (30 days, empty answers 1 day), so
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
        rows = _find(db, name, 'spell')
    fd = next((r for r in rows if r['source'] == 'foundry' and r['remaster']), None) or next((r for r in rows if r['source'] == 'foundry'), None)
    fg = next((r for r in rows if r['source'] == 'fg-orc'), None)
    if not fd and not fg:
        raise ToolError(f'No spell named "{name}" in the local data. {ASK_AON}')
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
    result = {'spell': (fd or fg)['name'], 'base_rank': base,
            'foundry_record': f"{fd['book']} ({'Remaster' if fd['remaster'] else 'pre-Remaster'})" if fd else None,
            'fg_record': f"FG ORC {fg['book']}" if fg else None, 'by_rank': table, 'ranks_that_differ': differ,
            'note': 'Differences are leads, not verdicts: check the spell text (get tool).'}
    if out_warning:
        result['warning'] = out_warning
    return result


@mcp.tool()
def suggest_fg_automation(name: str, type: str | None = None) -> dict:
    """Translate the Foundry rule elements of a feat, feature, heritage or item into Fantasy Grounds automation
    strings, next to the automation the free FG module currently has. Only unconditional rules with a direct FG
    equivalent are translated; conditional, choice-based and formula rules are listed as manual. Foundry "effect"
    records are temporary buffs and get no automation. Suggestions are a starting point to review."""
    with _db() as db:
        rows = _find(db, name, type)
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
            'needs_manual_work': manual, 'fg_orc_current_automation': current}


@mcp.tool()
def list_characters() -> list[str]:
    """Names of the Fantasy Grounds character exports (XML) available to the character tool."""
    return sorted(p.stem for p in _exports().glob('*.xml'))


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
    exports = _exports()
    path = character.find_export(exports, Path(name).stem)
    # Only files inside the export folder are ever opened.
    if not path or not path.resolve().is_relative_to(exports.resolve()):
        raise ToolError(f'No export named "{name}". Use list_characters.')
    try:
        return character.summarize(path)
    except (ValueError, OSError) as e:
        raise ToolError(f'Could not read {path.name}: {e}') from e


@mcp.tool()
def guide(topic: Literal['advice', 'pathbuilder', 'foundry', 'fantasy-grounds']) -> str:
    """Templates to work from. Read the matching one before you start.

    advice: how to build strategy or rules advice on checked facts, with or without a character.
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


def main():
    mcp.run()


if __name__ == '__main__':
    main()
