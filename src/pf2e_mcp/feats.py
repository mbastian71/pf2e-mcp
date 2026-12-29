"""Do the feats on a Fantasy Grounds sheet fit the character? Level, skill ranks, attributes and other feats, as far as the
prerequisites can be read by a program. Everything else is listed as unchecked, never guessed."""
import json
import re
import sqlite3

from .common import norm
from .editions import _t, spellings

RANKS = ('untrained', 'trained', 'expert', 'master', 'legendary')
SKILLS = ('acrobatics', 'arcana', 'athletics', 'crafting', 'deception', 'diplomacy', 'intimidation', 'medicine', 'nature', 'occultism',
          'performance', 'religion', 'society', 'stealth', 'survival', 'thievery', 'perception')
SAVES = ('fortitude', 'reflex', 'will')
ATTRIBUTES = ('strength', 'dexterity', 'constitution', 'intelligence', 'wisdom', 'charisma')
RANK_CLAUSE = re.compile(r'^(trained|expert|master|legendary) in (.+)$', re.I)
ATTRIBUTE = re.compile(r'^(str|dex|con|int|wis|cha)[a-z]* \+(\d+)$', re.I)
EITHER = re.compile(r'^(trained|expert|master|legendary) in either (.+?) or (.+?),? and (trained|expert|master|legendary) in the other$', re.I)
RECALL = ('arcana', 'crafting', 'lore', 'medicine', 'nature', 'occultism', 'religion', 'society')
# 'leaf order' is on a sheet as 'Animal (Druidic Order)' or 'Order Explorer (Leaf)'.
SUBCLASS = 'order|innovation|instinct|racket|muse|methodology|mystery|patron|doctrine|bloodline'
# What happened in the story, and groups a character belongs to: no sheet shows that.
GM_ONLY = re.compile(r"\baffiliation$|^(?:a )?member of\b|^you(?:'ve| have) (?!an? |the )", re.I)
REAL_FEATS = ('class', 'ancestry', 'skill', 'general')  # 'classfeature' and the like are not chosen and often not on the sheet


def _int(v):
    try:
        return int(float(v))
    except (TypeError, ValueError, OverflowError):
        return 0


class _Sheet:
    def __init__(self, c):
        def kids(path):
            x = c.find(path)
            return list(x) if x is not None else []
        self.level = _int(_t(c, 'level'))
        self.attributes = {a: _int(_t(c, f'abilities/{a}/bonus')) for a in ATTRIBUTES}
        self.ranks, self.lores = {}, []
        for s in kids('skilllist'):
            label, rank = norm(_t(s, 'label')), self._rank(_t(s, 'proflevel'))
            if label == 'lore':
                self.lores.append((norm(_t(s, 'sublabel')), rank))
            self.ranks[label] = max(rank, self.ranks.get(label, 0))
        for s in SAVES:
            self.ranks[s] = self._rank(_t(c, f'saves/{s}/proflevel'))
        self.feats = kids('featlist')
        self.senses = f" {norm(_t(c, 'senses'))} "
        self.heritages = [set(m[1].split()) for x in kids('traitlist') if (m := re.match(r'heritage\W+(.+)', norm(_t(x, 'name'))))]
        self.traditions = {_t(x, 'tradition').lower() for x in kids('spellset') if re.search(r'sorcer|bloodline', _t(x, 'label'), re.I)} - {''}
        self.words = [set(norm(re.sub(r'[()]', ' ', _t(x, 'name'))).split()) for path in ('featlist', 'specialabilitylist') for x in kids(path)]
        self.names = {norm(n) for path in ('featlist', 'specialabilitylist') for x in kids(path) for n in _names(_t(x, 'name'))}

    @staticmethod
    def _rank(s):
        return RANKS.index(s.lower()) if s.lower() in RANKS else 0

    def rank(self, what):
        """The rank in a skill, save or Lore; None if this isn't one."""
        what = re.sub(r' (?:saves?|saving throws?)$', '', norm(what))
        if what in self.ranks or what in (*SKILLS, 'lore'):  # 'expert in Lore': in any
            return self.ranks.get(what, 0)
        if what.endswith(' lore') or what.startswith('lore '):
            name = re.sub(r'^lore | lore$', '', what)
            if re.match(r'(?:at least|any|an?|one)\b', name):
                return None
            return max((r for n, r in self.lores if f' {name} ' in f' {n} '), default=0)
        return None


def _skill_clause(rank, names, sheet):
    """True, False or None (can't tell) for 'trained in <names>'."""
    if re.fullmatch(r'(?:at least one|any|a) skill', names.strip(), re.I):
        return any(r >= RANKS.index(rank.lower()) for s, r in sheet.ranks.items() if s not in (*SAVES, 'perception'))
    if re.fullmatch(r'an? (?:skill with the )?recall knowledge (?:action|skill)', names.strip(), re.I):
        return any(sheet.ranks.get(s, 0) >= RANKS.index(rank.lower()) for s in RECALL)
    names = re.sub(r'^(?:either|at least one of)\s+', '', names.strip(), flags=re.I)
    every = re.search(r'\band\b', names) is not None
    if every and re.search(r'\bor\b', names):
        return None
    have = [sheet.rank(n) for n in re.split(r'\s*,\s*(?:(?:and|or)\s+)?|\s+(?:and|or)\s+', names) if n]
    if not have or None in have:
        return None
    return (all if every else any)(r >= RANKS.index(rank.lower()) for r in have)


def _alternative(text, sheet, db):
    """One prerequisite without an 'or': True, False or None."""
    text = text.strip().rstrip('.')
    if m := ATTRIBUTE.match(text):
        return sheet.attributes[next(a for a in ATTRIBUTES if a.startswith(m[1].lower()))] >= int(m[2])
    if norm(text) in sheet.names:
        return True
    if norm(text) in ('low light vision', 'darkvision', 'scent'):
        return f' {norm(text)} ' in sheet.senses or None  # it can come from something else on the sheet
    if m := re.match(r'bloodline (?:that|the) grants (\w+) spells$', text, re.I):
        return m[1].lower() in sheet.traditions if sheet.traditions else None
    if (m := re.match(r'(?!(?:you|any|an?|at least|born)\b)(.+) heritage$', text, re.I)) and sheet.heritages:
        want = set(norm(m[1]).split())
        return any(h <= want or want <= h for h in sheet.heritages)
    kinds = {r[0] for r in db.execute("SELECT category FROM records WHERE nname = ? AND type = 'feat' AND source = 'foundry'", [norm(text)])}
    if not kinds or not kinds <= set(REAL_FEATS):
        return None
    for old, targets in db.execute("SELECT nold, targets FROM renames WHERE kind = 'feat'"):
        if norm(text) in {norm(t) for t in json.loads(targets)} and old in sheet.names:
            return True  # the sheet still has the old name
    return False


def _met(text, sheet, db):
    if m := RANK_CLAUSE.match(text.strip()):
        if both := EITHER.match(text.strip()):
            have = [sheet.rank(both[2]), sheet.rank(both[3])]
            if None in have:
                return None
            low, high = sorted(have)
            return high >= RANKS.index(both[1].lower()) and low >= RANKS.index(both[4].lower())
        return _skill_clause(m[1], m[2], sheet)
    if (m := re.match(rf'(.+) ({SUBCLASS})$', text.strip(), re.I)) and not re.search(r'\band\b', text):
        for one in re.split(r'\s*,\s*(?:or\s+)?|\s+or\s+', m[1]):
            want = set(norm(one if re.search(rf'\b(?:{SUBCLASS})$', one, re.I) else f'{one} {m[2]}').split())
            if any(want <= have for have in sheet.words):
                return True
        return None  # the sheet can name it differently
    if re.search(r'\band\b', text):
        return _alternative(text, sheet, db)  # a feat's name can contain "and"
    if (whole := _alternative(text, sheet, db)) is not None:  # or a comma: "In Lightning, Life"
        return whole
    got = [_alternative(t, sheet, db) for t in re.split(r'\s*,\s*(?:or\s+)?|\s+or\s+', text) if t]
    return True if True in got else None if None in got or not got else False


def split(text):
    """The prerequisites of a sheet entry, one long line: commas separate them, but also the skills of one prerequisite."""
    out = []
    for block in text.split(';'):
        parts = [p.strip() for p in block.split(',') if p.strip()]
        while parts:
            one = parts.pop(0)
            if (m := RANK_CLAUSE.match(one)) and norm(m[2]) in SKILLS:
                n = next((i + 1 for i, p in enumerate(parts) if re.match(r'(?:and|or)\s', p) and norm(p.split(' ', 1)[1]) in SKILLS), 0)
                if n and all(norm(p) in SKILLS for p in parts[:n - 1]):
                    one = ', '.join([one, *parts[:n]])
                    parts = parts[n:]
            out.append(one)
    return out


def _names(name):
    """The spellings of a feat's name, also without a choice after a dash or colon: 'Domain Initiate - Fire'."""
    out = spellings(name)
    return list(dict.fromkeys([*out, *(s for n in out if (s := re.split(r'\s+[-–]\s+|:\s+', n)[0]))]))


def _candidates(db, x):
    """The records this entry can be. Foundry calls feats of the same name 'Tumble Behind (Rogue)' and '(Swashbuckler)', the sheet only
    'Tumble Behind': the level and traits of the entry tell them apart, if it has them."""
    for n in _names(_t(x, 'name')):
        key = norm(n)
        if not key:
            continue
        rows = [r for r in db.execute("SELECT * FROM records WHERE type = 'feat' AND (nname = ? OR nname > ? AND nname < ?)", (key, key + ' ', key + '!'))
                if r['nname'] == key or norm(re.sub(r'\s*\([^()]*\)$', '', r['name'])) == key]
        rows = [r for r in rows if r['source'] == 'foundry'] or rows
        rows = [r for r in rows if r['category'] in REAL_FEATS] or rows
        level, traits = _int(_t(x, 'level')), set(norm(_t(x, 'traits')).split())
        rows = [r for r in rows if level and r['level'] == level] or rows
        shared = [len(traits & set(norm(r['traits']).split())) for r in rows]
        rows = [r for r, s in zip(rows, shared) if s == max(shared)]
        if rows := [r for r in rows if r['remaster']] or rows:
            return rows
    return []


def _judge(level, wants, taken, sheet, db):
    """(problems, prerequisites that can't be read) if the feat has this level and these prerequisites."""
    problems, unread = [], []
    if level > sheet.level:
        problems.append((f'is a level {level} feat, but the character is level {sheet.level}', True))
    elif 0 < taken < level:
        problems.append((f'is a level {level} feat, but the sheet says it was taken at level {taken}', False))
    for want in wants:
        met = _met(want, sheet, db)
        if met is False:
            problems.append((f'needs: {want}', False))
        elif met is None:
            unread.append(want)
    return problems, unread


def _wants(record, x):
    given = json.loads(record['payload']).get('prerequisites') if record else None
    return [p['value'] for p in given.get('value') or []] if isinstance(given, dict) else split(given or _t(x, 'prerequisites'))


def check(c, db):
    """c: the <character> element. {checked, findings: [{feat, problem, certain}], unchecked: [{feat, prerequisite, gm_only}], unknown: [feat]}."""
    db.row_factory = sqlite3.Row
    sheet = _Sheet(c)
    findings, unchecked, unknown, seen, n = [], [], [], set(), 0
    for x in sheet.feats:
        name = (spellings(_t(x, 'name')) or [''])[0]
        if not name or norm(name) in seen:
            continue
        seen.add(norm(name))
        rows, taken = _candidates(db, x), _int(_t(x, 'level_applied'))
        if rows:
            n += 1
        else:
            unknown.append(name)
        # Several feats can share the name: the one that fits best counts.
        judged = sorted((_judge((r['level'] if r else 0) or _int(_t(x, 'level')), _wants(r, x), taken, sheet, db) for r in rows or [None]),
                        key=lambda j: len(j[0]))
        problems, unread = judged[0]
        if taken > sheet.level:
            problems = [*problems, (f'was taken at level {taken} according to the sheet, but the character is level {sheet.level}', False)]
        findings += [{'feat': name, 'problem': p, 'certain': certain and len(judged) == 1} for p, certain in problems]
        if not judged[0][0] and judged[-1][0]:
            unread = [*unread, 'several feats have this name, and not all of them fit']
        unchecked += [{'feat': name, 'prerequisite': want, 'gm_only': GM_ONLY.search(want) is not None} for want in unread]
    return {'checked': n, 'findings': findings, 'unchecked': unchecked, 'unknown': unknown}
