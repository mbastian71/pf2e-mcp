"""Shared paths and helpers."""
import os
import re
import unicodedata
from pathlib import Path

HOME = Path(os.environ.get('PF2E_MCP_HOME') or Path.home() / '.cache' / 'pf2e-mcp').expanduser()
DB_PATH = HOME / 'pf2e.sqlite'
FOUNDRY_DIR = Path(os.environ.get('PF2E_MCP_FOUNDRY') or HOME / 'foundry').expanduser()
FOUNDRY_REPO = 'https://github.com/foundryvtt/pf2e.git'


def _fg_modules():
    """PF2E_MCP_FG_MODULES, else the first usual Fantasy Grounds data folder that exists (Linux, macOS, Windows)."""
    if os.environ.get('PF2E_MCP_FG_MODULES'):
        return Path(os.environ['PF2E_MCP_FG_MODULES']).expanduser()
    home = Path.home()
    usual = [home / '.smiteworks' / 'fgdata', home / 'SmiteWorks' / 'Fantasy Grounds',
             home / 'AppData' / 'Roaming' / 'SmiteWorks' / 'Fantasy Grounds']
    return next((d for d in usual if d.is_dir()), usual[0]) / 'modules'


FG_MODULES = _fg_modules()
# Only the free ORC modules. Purchased modules are deliberately never indexed.
FG_MODULE_GLOB = 'PF2-ORC-*.mod'


def norm(name):
    """Comparable form of a record name: 'Accolade Robe - Greater' == 'Accolade Robe (Greater)'."""
    n = unicodedata.normalize('NFKD', name or '').encode('ascii', 'ignore').decode().lower()
    n = n.replace('&', ' and ')
    n = re.sub(r"[’'`]", '', n)
    n = re.sub(r'[^a-z0-9]+', ' ', n)
    return ' '.join(n.split())


def fts_terms(text):
    """Words as the FTS5 unicode61 tokenizer indexes them ("hunter's" -> hunter, s), each quoted for MATCH."""
    t = unicodedata.normalize('NFKD', text or '').encode('ascii', 'ignore').decode().lower()
    return ['"' + w + '"' for w in re.findall(r'[a-z0-9]+', t)]


def _split_top(s, sep):
    """Split at `sep`, but not inside brackets."""
    out, depth, cur = [], 0, ''
    for ch in s:
        depth += {'(': 1, '[': 1, ')': -1, ']': -1}.get(ch, 0)
        if ch == sep and depth == 0:
            out.append(cur)
            cur = ''
        else:
            cur += ch
    return out + [cur]


_VARS = [(r'@actor\.(?:system\.)?skills\.(\w+)\.rank', r'\1 rank'), (r'@(?:actor|self)\.level', 'level'), (r'@item\.level', 'item level'), (r'@item\.rank', 'spell rank'),
         (r'@actor\.abilities\.(\w+)\.mod', lambda m: m[1].capitalize() + ' modifier'),
         (r'@item\.(?:system\.)?damage\.dice', 'number of weapon dice'), (r'@item\.(?:system\.)?damage\.damageType', "weapon's type"),
         (r'@[\w.]+\.(\w+)', lambda m: re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', m[1]).lower())]


def _formula(s):
    """A Foundry roll formula in words where it depends on the character: floor(level/2)d6."""
    plain = '@' not in s and not re.search(r'[a-z]{3,}\(', s)
    for pat, rep in _VARS:
        s = re.sub(pat, rep, s)
    if plain:
        return s.replace('(', '').replace(')', '')
    while s.startswith('(') and s.endswith(')') and _balanced(s[1:-1]):
        s = s[1:-1]
    return s


def _balanced(s):
    depth = 0
    for ch in s:
        depth += {'(': 1, ')': -1}.get(ch, 0)
        if depth < 0:
            return False
    return depth == 0


def _damage(inner):
    """'(2d6)[persistent,fire]|options:x' -> '2d6 persistent fire'"""
    out = []
    for part in _split_top(_split_top(inner, '|')[0], ','):
        m = re.fullmatch(r'(.*?)\[([^\[\]]*)\]', part.strip(), re.S)
        formula, types = (m[1], m[2]) if m else (part.strip(), '')
        formula = re.sub(r'\[([^\]]*)\]', r' \1', formula)  # inner flavor such as [splash]
        out.append(f"{_formula(formula)} {_formula(types.replace(',', ' '))}".strip())
    return ' and '.join(out)


def _params(inner):
    parts = _split_top(inner, '|')
    named = dict(p.split(':', 1) for p in parts if ':' in p)
    flags = [p for p in parts if ':' not in p]
    return named, flags


def _template(inner):
    named, flags = _params(inner)
    shape = named.get('type') or (flags[0] if flags else 'area')
    size = f"{named['distance']}-foot " if named.get('distance') else ''
    return size + shape + (f" ({named['width']} feet wide)" if named.get('width') else '')


def _check(inner):
    """'reflex|dc:20|basic' -> 'DC 20 basic Reflex'"""
    named, flags = _params(inner)
    kind = named.get('type') or next((f for f in flags if f != 'basic'), '')
    if kind == 'flat':
        kind = 'flat check'
    kind = ' or '.join(k if k == 'flat check' else k.strip().replace('-', ' ').capitalize() for k in kind.split(','))
    dc = named.get('dc', '')
    dc = f'DC {dc} ' if dc.isdigit() else (f'DC {_formula(dc)} ' if '@' in dc and 'kingdom' not in dc and 'resolve' not in dc else '')
    return dc + ('basic ' if 'basic' in flags or named.get('basic') == 'true' else '') + kind


def _inline_roll(m):
    """[[/act grapple dc=20]]{label} and [[/r 1d6 #comment]]"""
    if m[3]:
        return m[3]
    if m[1] == 'act':
        words = m[2].split()
        dc = next((w[3:] for w in words if w.startswith('dc=')), '')
        skill = next((w.split('=')[1] for w in words if w.startswith(('skill=', 'statistic='))), '')
        extra = ', '.join(x for x in (skill.replace('-', ' ').title(), f'DC {dc}' if dc.isdigit() else '') if x)
        return words[0].replace('-', ' ').title() + (f' ({extra})' if extra else '')
    return _damage(re.split(r'\s*#', m[2])[0])


def clean_text(html):
    """Plain text from Foundry/FG HTML, with Foundry enrichers (@UUID[..]{label}, @Damage[..]) made readable."""
    s = html or ''
    out = []
    i = 0
    while i < len(s):
        m = re.compile(r'@(\w+)\[').match(s, i)
        if not m:
            out.append(s[i])
            i += 1
            continue
        kind = m.group(1)
        j = m.end()
        depth = 1
        while j < len(s) and depth:
            depth += {'[': 1, ']': -1}.get(s[j], 0)
            j += 1
        inner = s[m.end():j - 1]
        label = None
        if j < len(s) and s[j] == '{':
            k = s.find('}', j)
            if k != -1:
                label, j = s[j + 1:k], k + 1
        if label is None:
            if kind == 'UUID':
                label = inner.split('.')[-1]
            elif kind == 'Damage':
                label = _damage(inner)
            elif kind == 'Template':
                label = _template(inner)
            elif kind == 'Check':
                label = _check(inner)
            else:
                label = inner.split('|')[0].replace('type:', '')
        out.append(label)
        i = j
    s = ''.join(out)
    s = re.sub(r'\[\[/(\w+)\s+((?:[^\[\]]|\[[^\]]*\])*)\]\](?:\{([^}]*)\})?', _inline_roll, s)
    s = s.replace('flat check check', 'flat check')
    s = re.sub(r'\b([Aa]) (?=8\d?-foot|11-foot|18-foot)', r'\1n ', s)
    s = re.sub(r'<(br|/p|/li|/h\d|/tr)\s*/?>', '\n', s, flags=re.I)
    s = re.sub(r'<[^>]+>', ' ', s)
    s = re.sub(r'&nbsp;', ' ', s)
    s = re.sub(r'&amp;', '&', s)
    s = re.sub(r'[ \t]+', ' ', s)
    s = re.sub(r'\n\s*\n+', '\n', s)
    return s.strip()
