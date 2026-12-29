"""Outdated entries on a Fantasy Grounds sheet. A sheet keeps the copy it was given and never follows the module, so an entry can
lack automation that a module update added later, or come from a pre-Remaster book. Compared with the free ORC modules only
(Player Core, Player Core 2, GM Core, Monster Core); purchased modules are never read."""
import json
import re
import sqlite3

from .common import norm

ITEMS = ('equipment', 'weapon', 'armor', 'shield', 'consumable', 'treasure', 'backpack', 'ammo', 'kit')
# list on the sheet: (heading, Foundry types, FG types, kind in the table of renames)
KINDS = {'featlist': ('feat', ('feat',), ('feat',), 'feat'),
         'specialabilitylist': ('feature', ('feat',), ('classfeature', 'feat'), 'class feature'),
         'inventorylist': ('item', ITEMS, ('item',), 'equipment'),
         'spell': ('spell', ('spell',), ('spell',), 'spell')}
OLD_BOOKS = ('core rulebook', 'core rules', 'advanced players guide', 'gamemastery guide', 'bestiary')
NEW_BOOK = re.compile(r'\b(player core|gm core|monster core|npc core|remaster(ed)?|orc)\b')
NOISE = {'pathfinder', '2', '2e', 'rpg', 'second', 'edition', 'the', 'and', 'player', 'players', 'gm', 'guide', 'remastered', 'lost', 'omens', 'pg'}
TEXTS = ('text', 'description', 'effects', 'effectsbenefits')


def _t(e, path):
    return (e.findtext(path) or '').strip()


def spellings(name):
    """The name as written, then with fewer and fewer of the player's notes: '[W] Heal Grad 5 (S2)' -> ..., 'Heal'."""
    out = [plain(name)]
    n = re.sub(r'^\s*\[[^\]]*\]\s*', '', out[0])
    while n:
        short = re.sub(r'\s+(?:(?:rank|grad|rang)\s+\d+\w*|\d+(?:st|nd|rd|th)[ -]rank)$', '', n, flags=re.I)
        out += [n, short]
        n = re.sub(r'\s*(?:\([^()]*\)|\[[^\]]*\])$', '', short) if short[-1:] in (')', ']') else ''
    return list(dict.fromkeys(x for x in out if x))


def plain(name):
    """The name without the player's tags: '*(S) Heal (Rank 3)' -> 'Heal'. Other brackets, such as item grades, stay."""
    n = re.sub(r'^[\s*]*(?:\([^()]{1,3}\)\s*)*', '', name.replace('\\n', ' '))
    n = re.sub(r'\s*[\[(](?:rank|grad|rang|study|ma|ae|split slot)\b[^\])]*[\])]', '', n, flags=re.I)
    return re.sub(r'[\s*]+$', '', n).strip()


def _book(title):
    return frozenset(norm(title).split()) - NOISE


def _words(text):
    return set(re.findall(r'[a-z]{4,}', norm(text)))


def _likeness(a, b):
    """Shared share of the words of two texts, 0 to 1."""
    x, y = _words(a), _words(b)
    return len(x & y) / len(x | y) if x and y else 1.0


def _num(v):
    try:
        return f'{float(v):g}'
    except (TypeError, ValueError):
        return v or ''


def _dice(s):
    """'d6,d6' and '2d6' -> the same text."""
    count = {}
    for n, die in re.findall(r'(\d*)(d\d+)', s):
        count[die] = count.get(die, 0) + int(n or 1)
    return '+'.join(f'{n}{die}' for die, n in sorted(count.items()))


def _signature(actions):
    """Casts, rolls and effects as a comparable set. Order and display settings don't count."""
    out = []
    for a in actions:
        lines = sorted((_dice(d.get('dice', '')), d.get('dicestat', ''), _num(d.get('dicemod') or 0), _num(d.get('bonus') or 0), d.get('stat', ''),
                        _num(d.get('statmult') or 1) if d.get('stat') else '', d.get('type', '').lower().strip())
                       for k in ('damagelist', 'heallist') for d in a.get(k, []))
        keys = {'cast': ('atktype', 'savetype', 'onmissdamage'), 'effect': ('label', 'durunit', 'resultstate')}.get(a.get('type'), ())
        out.append((a.get('type', ''), *(re.sub(r'\s+', ' ', a.get(k, '')).strip() for k in keys),
                    _num(a.get('durmod') or 0) if a.get('type') == 'effect' else '', str(lines)))
    return sorted(out)


def _actions(e):
    out = []
    for a in e.find('actions') if e.find('actions') is not None else []:
        d = {x.tag: (x.text or '').strip() for x in a if len(x) == 0}
        for lst in ('damagelist', 'heallist'):
            if a.find(lst) is not None:
                d[lst] = [{x.tag: (x.text or '').strip() for x in line} for line in a.find(lst)]
        out.append(d)
    return out


def _has_actions(e):
    """Actions on the entry itself or on its activities."""
    return any(len(a) for a in e.iter('actions'))


def _entries(c):
    for path in ('featlist', 'specialabilitylist', 'inventorylist'):
        for x in c.find(path) if c.find(path) is not None else []:
            yield path, x, ''
    for s in c.find('spellset') if c.find('spellset') is not None else []:
        for lv in s.find('levels') if s.find('levels') is not None else []:
            for x in lv.find('spells') if lv.find('spells') is not None else []:
                yield 'spell', x, f"{_t(s, 'label')} {lv.tag.replace('level', 'rank ')}"


def _marks(names):
    return ','.join('?' * len(names))


class _Index:
    def __init__(self, db):
        self.db = db
        self.old = {b for b in (_book(r[0]) for r in db.execute("SELECT DISTINCT book FROM records WHERE source = 'foundry' AND remaster = 0")) if b}
        self.old -= {_book(r[0]) for r in db.execute("SELECT DISTINCT book FROM records WHERE source = 'foundry' AND remaster = 1")}

    def rows(self, name, source, types):
        return self.db.execute(f'SELECT * FROM records WHERE nname = ? AND source = ? AND type IN ({_marks(types)})', [norm(name), source, *types]).fetchall()

    def renamed(self, name, kind):
        return self.db.execute('SELECT * FROM renames WHERE nold = ? AND kind = ?', [norm(name), kind]).fetchall()

    def is_old_book(self, source):
        return any(o <= _book(source) for o in self.old)


def _edition(ix, path, name, source, text, orc):
    """(verdict, reason): old, check, kept (old, but there is nothing newer), or None if nothing is odd."""
    _, types, _, kind = KINDS[path]
    rows = ix.rows(name, 'foundry', types)
    current = [r for r in rows if r['remaster']]
    changes = ix.renamed(name, kind)
    if not current:
        for ch in changes:
            if json.loads(ch['targets']):
                return 'old', f"the Remaster has {ch['new']} ({ch['status']})"
        if changes:
            return 'kept', f"{changes[0]['status']} in the Remaster"
        return ('kept', 'only a pre-Remaster version exists') if rows else (None, '')
    if path == 'specialabilitylist' or not source:  # the source of a class feature is its class
        like = max((_likeness(text, r['text']) for r in [*orc, *current]), default=1.0) if text else 1.0
        return ('check', f'no book given, and the text shares only {like:.0%} of its words with the current one') if like < 0.45 else (None, '')
    if NEW_BOOK.search(norm(source)):
        return None, ''
    books = {r['book'] for r in current}
    now = ' / '.join(sorted(books))
    if any(x in norm(source) for x in OLD_BOOKS):
        return 'old', f'copy from {source}; now in {now}'
    same = [b for b in books if _book(b) <= _book(source) or _book(source) <= _book(b) and _book(source)]
    if same:
        return ('check', f'from {source}; that book has a remastered printing') if any('Remastered' in b or 'Guns' in b for b in same) else (None, '')
    if ix.is_old_book(source):
        return 'old', f'copy from {source}; now in {now}'
    return 'check', f'copy from {source}; the current version is in {now}'


def compare(c, db):
    """c: the <character> element. {count, groups: {group: [{kind, name, detail, places}]}, both, elsewhere, has_orc}."""
    db.row_factory = sqlite3.Row
    ix = _Index(db)
    groups = {k: {} for k in ('automation', 'actions', 'spells', 'old', 'check', 'kept')}
    present, elsewhere = {}, {}
    n = 0
    for where, x, place in _entries(c):
        names = spellings(_t(x, 'name'))
        if not names:
            continue
        n += 1
        label, types, fg_types, kind = KINDS[where]
        name = next((s for s in names if ix.rows(s, 'fg-orc', fg_types) or ix.rows(s, 'foundry', types) or ix.renamed(s, kind)), names[0])
        present.setdefault((where, norm(name)), name)
        orc = ix.rows(name, 'fg-orc', fg_types)
        text = max((''.join(e.itertext()) for t in TEXTS for e in x.findall(t)), key=len, default='')
        verdict, why = _edition(ix, where, name, _t(x, 'source'), text, orc)

        def add(group, detail):
            groups[group].setdefault((label, name, detail), []).append(place)
        if verdict:
            add(verdict, why)
        have = ' '.join(_t(x, 'automation').split())
        data = [json.loads(r['payload']) for r in orc]
        want = sorted({' '.join(d.get('automation', '').split()) for d in data})
        if any(want) and have not in want:
            add('automation', f"sheet: {have or 'none'} | module: {' or '.join(w or 'none' for w in want)}")
        if any(d.get('actions') for d in data):
            if not _has_actions(x):
                add('actions', 'the sheet has none, the module has some')
            elif where == 'spell' and all(_signature(_actions(x)) != _signature(d.get('actions') or []) for d in data):
                add('spells', 'casts, rolls or effects differ')
        if not orc and where != 'specialabilitylist':
            elsewhere.setdefault(_t(x, 'source') or 'no book given', set()).add(name)
    both = []
    for (where, key), name in present.items():
        for ch in ix.renamed(name, KINDS[where][3]):
            both += [f'{name} and {t}' for t in json.loads(ch['targets']) if norm(t) != key and (where, norm(t)) in present]
    return {'count': n, 'both': sorted(set(both)), 'elsewhere': {b: len(v) for b, v in sorted(elsewhere.items(), key=lambda i: (-len(i[1]), i[0]))},
            'has_orc': db.execute("SELECT 1 FROM records WHERE source = 'fg-orc' LIMIT 1").fetchone() is not None,
            'groups': {g: [{'kind': kind, 'name': name, 'detail': detail, 'places': [p for p in dict.fromkeys(places) if p]}
                           for (kind, name, detail), places in sorted(found.items())] for g, found in groups.items()}}


def report(c, db):
    """The comparison as text."""
    r = compare(c, db)
    titles = (('automation', 'MODULE UPDATED? The current module has other automation than this copy (or someone changed it by hand)'),
              ('actions', 'MODULE UPDATED? The current module has actions, this copy has none'),
              ('spells', 'SPELL ACTIONS differ from the current module (older copy, or corrected by hand; compare before replacing)'),
              ('old', 'PRE-REMASTER COPY: a Remaster version exists'), ('check', 'TO CHECK: possibly an older version'),
              ('kept', 'PRE-REMASTER, NOTHING NEWER KNOWN: fine if the group allows it'))
    out = [f"{_t(c, 'name')}: {r['count']} feats, features, items and spells compared"]
    for key, title in titles:
        out.append(f'\n{title}: {len(r["groups"][key]) or "none"}')
        for e in r['groups'][key]:
            out.append(f"  {e['kind']} | {e['name']} | {e['detail']}" + (f" | {', '.join(e['places'])}" if e['places'] else ''))
    out.append(f"\nOLD AND NEW VERSION BOTH ON THE SHEET: {'; '.join(r['both']) or 'none'}")
    if r['elsewhere']:
        out.append('\nNOT COMPARED WITH A MODULE (not in the free ones), number per book: '
                   + ', '.join(f'{b} {n}' for b, n in r['elsewhere'].items()))
    if not r['has_orc']:
        out.append('\nThe index has no free FG modules, so automation and actions were not compared. Run pf2e-mcp-index on the computer with Fantasy Grounds.')
    return '\n'.join(out)
