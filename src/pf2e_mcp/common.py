"""Shared paths and helpers."""
import os
import re
import unicodedata
from pathlib import Path

HOME = Path(os.environ.get('PF2E_MCP_HOME', Path.home() / '.cache' / 'pf2e-mcp'))
DB_PATH = HOME / 'pf2e.sqlite'
FOUNDRY_DIR = Path(os.environ.get('PF2E_MCP_FOUNDRY', HOME / 'foundry'))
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
                label = re.sub(r'\[([^\]]*)\]', r' \1', inner).replace('(', '').replace(')', '')
            else:
                label = inner.split('|')[0].replace('type:', '')
        out.append(label)
        i = j
    s = ''.join(out)
    s = re.sub(r'\[\[/\w+\s+([^\]]*)\]\]', r'\1', s)
    s = re.sub(r'<(br|/p|/li|/h\d|/tr)\s*/?>', '\n', s, flags=re.I)
    s = re.sub(r'<[^>]+>', ' ', s)
    s = re.sub(r'&nbsp;', ' ', s)
    s = re.sub(r'&amp;', '&', s)
    s = re.sub(r'[ \t]+', ' ', s)
    s = re.sub(r'\n\s*\n+', '\n', s)
    return s.strip()
