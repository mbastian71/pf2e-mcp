"""Old rule names and what they became in the Remaster.

Source: the "Remaster Changes" journal in Foundry's pf2e data (tables of old name, status, new name), plus a few entries it
lacks. The index stores one row per old name; `targets` are the names of the new records.
"""
import html
import json
import re

from .common import norm

JOURNAL = 'journals/remaster-changes.json'
KINDS = {'Class Features': 'class feature', 'Feats': 'feat', 'Spells': 'spell', 'Equipment': 'equipment', 'Bestiaries': 'creature'}
STATUS = {'rename': 'renamed', 'altered mechanics': 'changed', 'renamed, altered mechanics': 'renamed and changed'}
# Not in Foundry's list: (kind, old, status, new).
EXTRA = [
    ('spell', 'Weird', 'replaced by a different effect', 'Phantasmagoria'),
    ('spell', 'Phantasmal Killer', 'replaced by a different effect', 'Vision of Death'),
    ('condition', 'Flat-Footed', 'renamed', 'Off-Guard'),
]
_LINK = re.compile(r'@UUID\[([^\]]*)\](?:\{([^}]*)\})?')


def _plain(cell):
    return html.unescape(re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', cell))).strip()


def _link_name(m):
    """Record name of a link. A few links in the journal point to the wrong record: then the label counts."""
    name, label = re.split(r'\.(?:Item|Actor)\.', m[1])[-1], m[2]
    if label and '.JournalEntryPage.' in m[1]:
        return label
    return label if label and not set(norm(label).split()) & set(norm(name).split()) else name


def _split(old):
    """'A, A (Greater), A (Major)' -> three names; commas inside brackets don't count."""
    return [x.strip() for x in re.split(r',\s*(?![^()]*\))', old) if x.strip()]


def parse(journal):
    """[(kind, old name, status, new name as text, [names of the new records])]"""
    out = []
    for page in journal.get('pages') or []:
        content = (page.get('text') or {}).get('content') or ''
        kind = KINDS.get(page.get('name'))
        for row in re.findall(r'<tr.*?</tr>', content, re.S) if kind else []:
            if '<td' not in row:
                continue
            cells = [_plain(c) for c in re.findall(r'<td[^>]*>(.*?)</td>', row, re.S)]
            if len(cells) < 2 or not cells[0]:
                continue
            old, new = _LINK.sub(_link_name, cells[0]), cells[-1]
            status = cells[-2].lower() if len(cells) > 2 else ('removed' if new.lower().startswith('removed') else 'renamed')
            if new.startswith('See '):  # points to a Foundry journal page, useless here
                new = ''
            links = [_link_name(m) for m in _LINK.finditer(new)]
            text = '' if new == '—' else _LINK.sub(_link_name, new)
            olds = _split(old)
            for i, o in enumerate(olds):
                mine = [links[i]] if len(olds) > 1 and len(links) == len(olds) else links
                out.append((kind, o, STATUS.get(status, status), mine[0] if len(mine) == 1 and len(olds) > 1 else text, mine or ([text] if text else [])))
        if page.get('name') in ('Rules and Languages', 'Equipment'):
            group = 'material'
            for m in re.finditer(r'<h\d[^>]*>(.*?)</h\d>|<li[^>]*>(.*?)</li>', content, re.S):
                if m[1] is not None:
                    group = _plain(m[1]).lower().rstrip('s')
                elif r := re.fullmatch(r'(.+?) is now (.+?)\.?', _plain(m[2])):
                    new = r[2][0].upper() + r[2][1:]
                    out.append((group, r[1], 'renamed', new, [new]))
    return out


def store(db, root):
    db.execute('DROP TABLE IF EXISTS renames')
    db.execute('CREATE TABLE renames (kind TEXT, old TEXT, nold TEXT, status TEXT, new TEXT, targets TEXT)')
    db.execute('CREATE INDEX renames_nold ON renames(nold)')
    path = root / JOURNAL
    rows = parse(json.loads(path.read_text(encoding='utf-8'))) if path.exists() else []
    known = {norm(r[1]) for r in rows}
    rows += [(k, o, s, n, [n]) for k, o, s, n in EXTRA if norm(o) not in known]
    db.executemany('INSERT INTO renames VALUES (?,?,?,?,?,?)',
                   [(k, o, norm(o), s, n, json.dumps(t, ensure_ascii=False)) for k, o, s, n, t in rows])
    return len(rows)
