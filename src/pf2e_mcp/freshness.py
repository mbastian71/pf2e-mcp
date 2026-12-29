"""Is the local data still current?

  ORC modules  compared with the files Fantasy Grounds has installed now. Offline.
  Foundry      compared with the newest change to the rules data on GitHub, asked at most once a day. The request holds nothing
               about the user; PF2E_MCP_UPDATE_CHECK=0 turns it off.
"""
import hashlib
import http.client
import json
import os
import sqlite3
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

from .common import DB_PATH, FG_MODULE_GLOB, FG_MODULES, FOUNDRY_DIR, HOME

LATEST_URL = 'https://api.github.com/repos/foundryvtt/pf2e/commits?path=packs/pf2e&per_page=1'
CACHE = HOME / 'update-check.json'
CACHE_SECONDS = 24 * 3600
RETRY_SECONDS = 3600
ORC_BOOKS = ('Player Core', 'Player Core 2', 'GM Core', 'Monster Core')
REMIND_DAYS = 14  # Foundry changes almost daily, so get() only speaks up when the local data is this far behind


def _command():
    """pf2e-mcp-index with its folder: it is usually in a .venv and not on the PATH."""
    exe = Path(sys.executable).with_name('pf2e-mcp-index' + ('.exe' if os.name == 'nt' else ''))
    if not exe.is_file():
        return 'pf2e-mcp-index'
    return (f'& "{exe}"' if os.name == 'nt' else f'"{exe}"') if ' ' in str(exe) else str(exe)


INDEX = _command()
UPDATE = f'{INDEX} --update'
_failed_at = None
_told = False


def _digest(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def _day(timestamp):
    return datetime.fromtimestamp(timestamp).strftime('%Y-%m-%d')


def _when(iso):
    return datetime.fromisoformat(iso.replace('Z', '+00:00'))


# ── Written by pf2e-mcp-index ──

def foundry_version(folder):
    """(commit, date) of the Foundry data, or ('', '') if it isn't a git copy."""
    if not (folder / '.git').exists():
        return '', ''
    try:
        out = subprocess.run(['git', '-C', str(folder), 'log', '-1', '--format=%H %cI'], capture_output=True, text=True, check=True).stdout.split()
    except (OSError, subprocess.CalledProcessError):
        return '', ''
    return tuple(out) if len(out) == 2 else ('', '')


def store(db, foundry_dir=FOUNDRY_DIR, modules=()):
    """Remember in the index what it was built from."""
    db.execute('DROP TABLE IF EXISTS sources')
    db.execute('CREATE TABLE sources (source TEXT, name TEXT, version TEXT, date TEXT, size INTEGER, mtime INTEGER)')
    db.execute("INSERT INTO sources VALUES ('foundry', 'pf2e', ?, ?, NULL, NULL)", foundry_version(foundry_dir))
    for m in modules:
        s = m.stat()
        db.execute("INSERT INTO sources VALUES ('fg-orc', ?, ?, ?, ?, ?)", (m.name, _digest(m), _day(s.st_mtime), s.st_size, s.st_mtime_ns))


# ── Asked by the server ──

def _latest():
    """(newest rules commit and its date, or None; reason if None)."""
    global _failed_at
    if os.environ.get('PF2E_MCP_UPDATE_CHECK') == '0':
        return None, 'the check is turned off (PF2E_MCP_UPDATE_CHECK=0)'
    try:
        c = json.loads(CACHE.read_text(encoding='utf-8'))
        if 0 <= time.time() - c['checked'] < CACHE_SECONDS and _when(c['date']):
            return c, ''
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    if _failed_at is not None and time.monotonic() - _failed_at < RETRY_SECONDS:
        return None, 'GitHub could not be reached'
    try:
        req = urllib.request.Request(LATEST_URL, headers={'User-Agent': 'pf2e-mcp', 'Accept': 'application/vnd.github+json'})
        with urllib.request.urlopen(req, timeout=5) as resp:
            newest = json.load(resp)[0]
        c = {'commit': newest['sha'], 'date': newest['commit']['committer']['date'], 'checked': time.time()}
        _when(c['date'])
    except (OSError, http.client.HTTPException, ValueError, KeyError, IndexError, TypeError, AttributeError):
        _failed_at = time.monotonic()
        return None, 'GitHub could not be reached'
    try:
        CACHE.write_text(json.dumps(c), encoding='utf-8')
    except OSError:
        pass
    return c, ''


def _foundry(row):
    commit, date = row['version'], row['date']
    if not commit:
        return {'status': 'unknown', 'detail': 'The Foundry data is not a git copy, so its version is unknown.'}
    out = {'local': date[:10]}
    if foundry_version(FOUNDRY_DIR)[0] not in ('', commit):
        return {**out, 'status': 'outdated', 'detail': 'Newer Foundry data was downloaded, but the index was not rebuilt.', 'fix': INDEX, 'behind_days': REMIND_DAYS}
    newest, why = _latest()
    if not newest:
        return {**out, 'status': 'unknown', 'detail': f'Not compared with GitHub: {why}.'}
    out['newest'] = newest['date'][:10]
    # The local commit can be newer: most commits don't touch the rules data.
    if commit == newest['commit'] or _when(date) >= _when(newest['date']):
        return {**out, 'status': 'current'}
    days = (_when(newest['date']) - _when(date)).days
    return {**out, 'status': 'outdated', 'behind_days': days, 'fix': UPDATE,
            'detail': f"Foundry's rules data was changed on {newest['date'][:10]}; the local copy is from {date[:10]}."}


def _orc(rows):
    known = {r['name']: r for r in rows}
    try:
        files = {m.name: m for m in FG_MODULES.glob(FG_MODULE_GLOB)}
        changed = [n for n, m in files.items() if n in known and (m.stat().st_size != known[n]['size']
                   or m.stat().st_mtime_ns != known[n]['mtime'] and _digest(m) != known[n]['version'])]
    except OSError as e:
        return {'status': 'unknown', 'detail': f'Could not read the modules: {e}'}
    if not files:
        if known:
            return {'status': 'unknown', 'detail': f'The index has ORC modules, but there are none in {FG_MODULES} (PF2E_MCP_FG_MODULES) to compare with.'}
        return {'status': 'missing', 'detail': missing(known, files)}

    def short(names):
        return ', '.join(sorted(n.removeprefix('PF2-ORC-').removesuffix('.mod') for n in names))
    parts = [f'{what}: {short(names)}' for what, names in (('changed since the index was built', changed), ('not in the index', files.keys() - known.keys()),
                                                         ('no longer installed', known.keys() - files.keys())) if names]
    out = {'modules': {short([n]): r['date'] for n, r in sorted(known.items())},
           'note': 'Compared with the modules installed on this computer. Whether SmiteWorks has newer ones, only the Fantasy Grounds updater knows.'}
    if gone := missing(known, files):
        out['missing'] = gone
    if parts:
        return {**out, 'status': 'outdated', 'detail': 'ORC modules ' + '; '.join(parts) + '.', 'fix': INDEX}
    return {**out, 'status': 'current'}


def _rows():
    """What the index was built from, or None for an index of an older version."""
    db = sqlite3.connect(f'file:{DB_PATH}?mode=ro', uri=True)
    db.row_factory = sqlite3.Row
    try:
        return db.execute('SELECT * FROM sources').fetchall()
    except sqlite3.OperationalError:
        return None
    finally:
        db.close()


def status():
    rows = _rows()
    if rows is None:
        old = {'status': 'outdated', 'detail': 'The index was built by an older version and does not say what it was built from.', 'fix': UPDATE}
        return {'foundry': old, 'fg_orc': old}
    return {'foundry': next((_foundry(r) for r in rows if r['source'] == 'foundry'), {'status': 'unknown', 'detail': 'No Foundry data.'}),
            'fg_orc': _orc([r for r in rows if r['source'] == 'fg-orc'])}


def _warning(states):
    details = list(dict.fromkeys(s['detail'] for s in states))
    fix = UPDATE if any(s['fix'] == UPDATE for s in states) else INDEX
    return f"Outdated local data. {' '.join(details)} To update, run: {fix}"


def missing(indexed, installed):
    """What to tell the user if free modules are not in the index ('' if all four are). Both: file names."""
    gone = [b for b in ORC_BOOKS if f'PF2-ORC-{b}.mod' not in indexed]
    if not gone:
        return ''
    what = 'The free Fantasy Grounds ORC modules are' if len(gone) == len(ORC_BOOKS) else f"The free Fantasy Grounds ORC modules {', '.join(gone)} are"
    if all(f'PF2-ORC-{b}.mod' in installed for b in gone):
        return f'{what} not in the index, although they are installed. Run: {INDEX}'
    return (f'{what} missing: not found in {FG_MODULES}. They come with Fantasy Grounds: run its updater, or set PF2E_MCP_FG_MODULES to the '
            f'folder with the PF2-ORC-*.mod files. Then run: {INDEX}')


def orc_missing():
    """The same for the present index. '' as well if the index can't tell."""
    try:
        rows = _rows()
        return '' if rows is None else missing({r['name'] for r in rows if r['source'] == 'fg-orc'}, {m.name for m in FG_MODULES.glob(FG_MODULE_GLOB)})
    except (sqlite3.Error, OSError):
        return ''


def orc_note():
    """Heading for a comparison with the modules, or ''."""
    if gone := orc_missing():
        return f'WARNING: {gone} Until then "none" below can also mean "not compared".\n\n'
    rows = _rows()
    s = status()['fg_orc'] if rows is None else _orc([r for r in rows if r['source'] == 'fg-orc'])
    return f'WARNING: {_warning([s])} Then compare again.\n\n' if s['status'] == 'outdated' else ''


def reminder():
    """Once per server start: what the user should know about outdated data, else None."""
    global _told
    if _told:
        return None
    _told = True
    try:
        states = status().values()
    except (sqlite3.Error, OSError):
        return None  # a reminder must never stop a lookup
    bad = [s for s in states if s['status'] == 'outdated' and s.get('behind_days', REMIND_DAYS) >= REMIND_DAYS]
    return _warning(bad) if bad else None
