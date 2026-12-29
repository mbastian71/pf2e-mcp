"""Archives of Nethys lookup through the site's anonymous search backend (Elasticsearch).

AoN publishes no official API; this is the endpoint its own search page uses. "aon" is a rotating alias, so it
is never pinned to a dated index. To avoid repeating requests:
  - queries are cached by (normalized name, category), independent of how many results were asked for;
  - every returned record is also cached by its AoN id, so following legacy <-> Remaster links reuses it;
  - answers are kept 30 days, empty answers and unknown ids 1 day; expired answers are served (marked stale)
    when AoN can't be reached;
  - one fetch lock serializes network requests (re-checking the cache first, so no duplicate requests) and spaces
    them at least 1 s apart; cache reads never wait for a request in flight.
Cache: SQLite at ~/.cache/pf2e-mcp/aon.sqlite.
"""
import http.client
import json
import sqlite3
import threading
import time
import urllib.request

from .common import HOME, norm

ENDPOINT = 'https://elasticsearch.aonprd.com/aon/_search'
SITE = 'https://2e.aonprd.com'
USER_AGENT = 'pf2e-mcp/0.5 (rules lookup; cached)'
TTL = 30 * 24 * 3600
TTL_EMPTY = 24 * 3600
FETCH_SIZE = 10        # always fetch this many, so different limits share one cache entry
MIN_INTERVAL = 1.0
FIELDS = ['id', 'name', 'category', 'level', 'rarity', 'primary_source', 'trait', 'url', 'legacy_id', 'remaster_id', 'text', 'summary']


class AonError(OSError):
    """Archives of Nethys could not be reached or answered with something unusable."""


_db_lock = threading.Lock()      # guards the SQLite connection
_fetch_lock = threading.Lock()   # one network request at a time
_last_fetch = 0.0
_db = None


def _cache():
    global _db
    if _db is None:
        HOME.mkdir(parents=True, exist_ok=True)
        _db = sqlite3.connect(HOME / 'aon.sqlite', check_same_thread=False)
        _db.executescript('''
            CREATE TABLE IF NOT EXISTS queries (key TEXT PRIMARY KEY, fetched REAL, ids TEXT);
            CREATE TABLE IF NOT EXISTS docs (id TEXT PRIMARY KEY, fetched REAL, doc TEXT);
            CREATE TABLE IF NOT EXISTS missing (id TEXT PRIMARY KEY, fetched REAL);
        ''')
    return _db


def _post(query):
    """POST a search; raises AonError for any network, HTTP or payload problem."""
    global _last_fetch
    time.sleep(max(0.0, MIN_INTERVAL - (time.time() - _last_fetch)))
    req = urllib.request.Request(ENDPOINT, data=json.dumps(query).encode(),
                                 headers={'Content-Type': 'application/json', 'User-Agent': USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return [h['_source'] for h in json.load(resp)['hits']['hits']]
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError) as e:
        raise AonError(f'{type(e).__name__}: {e}') from e
    finally:
        _last_fetch = time.time()


def _slim(d):
    return {k: d.get(k) for k in FIELDS}


def _other_names(d):
    """Names of the other edition's records, as far as they are cached."""
    ids = (d.get('remaster_id') or []) + (d.get('legacy_id') or [])
    with _db_lock:
        rows = [_cache().execute('SELECT doc FROM docs WHERE id = ?', (i,)).fetchone() for i in ids]
    return list(dict.fromkeys(json.loads(r[0]).get('name') for r in rows if r))


def _shape(d, stale=False):
    out = {
        'aon_id': d.get('id'), 'name': d.get('name'), 'category': d.get('category'), 'level': d.get('level'),
        'rarity': d.get('rarity'), 'source': d.get('primary_source'), 'traits': d.get('trait'),
        'url': SITE + d['url'] if d.get('url') else None,
        'pre_remaster_version': d.get('legacy_id'), 'remaster_version': d.get('remaster_id'),
        'edition': 'legacy' if d.get('remaster_id') else 'Remaster' if d.get('legacy_id') else 'only one version on AoN',
        'text': (d.get('text') or '')[:2500],
    }
    if names := _other_names(d):
        out['other_version_names'] = names
    if stale:
        out['stale'] = True
    return out


def _read_query(key):
    """(fetched, docs) for a cached query, or (None, None) if absent or some of its records are gone."""
    with _db_lock:
        db = _cache()
        hit = db.execute('SELECT fetched, ids FROM queries WHERE key = ?', (key,)).fetchone()
        if not hit:
            return None, None
        rows = [db.execute('SELECT doc FROM docs WHERE id = ?', (i,)).fetchone() for i in json.loads(hit[1])]
    if not all(rows):
        return None, None
    return hit[0], [json.loads(r[0]) for r in rows]


def _order(docs, name):
    """Exact names first, the Remaster version before the legacy one, and each page only once per name (AoN lists
    items again for every grade and bonus)."""
    once = {}
    for d in docs:
        key = (d.get('name'), d.get('url') or d.get('id'))
        if key not in once or len(d.get('id') or '') < len(once[key].get('id') or ''):
            once[key] = d
    want = norm(name)
    return sorted(once.values(), key=lambda d: (0, bool(d.get('remaster_id'))) if norm(d.get('name')) == want else (1, False))


def _fresh(fetched, docs):
    return fetched is not None and time.time() - fetched < (TTL if docs else TTL_EMPTY)


def search(name, category=None, limit=5, refresh=False, fetch=True):
    """Records matching a name (fuzzy), best first. limit <= FETCH_SIZE. Raises ValueError for an empty name.
    fetch=False never contacts the site: None if it would have to."""
    if not norm(name):
        raise ValueError('empty name')
    key = f'{norm(name)}|{(category or "").strip().lower()}'
    fetched, docs = _read_query(key)
    if not refresh and _fresh(fetched, docs):
        return [_shape(d) for d in _order(docs, name)[:limit]]
    if not fetch:
        return None
    query = {'size': FETCH_SIZE, '_source': FIELDS, 'query': {'bool': {
        'must': [{'match': {'name': {'query': name, 'operator': 'and', 'fuzziness': 'AUTO'}}}],
        'should': [{'match_phrase': {'name': {'query': name, 'boost': 5}}}],
        'must_not': [{'term': {'exclude_from_search': True}}],
        **({'filter': [{'term': {'category': category.strip().lower()}}]} if category else {}),
    }}}
    with _fetch_lock:
        if not refresh:  # another thread may have fetched it meanwhile
            fetched, docs = _read_query(key)
            if _fresh(fetched, docs):
                return [_shape(d) for d in _order(docs, name)[:limit]]
        try:
            got = [_slim(d) for d in _post(query)]
        except AonError:
            if docs is not None:
                return [_shape(d, stale=True) for d in _order(docs, name)[:limit]]
            raise
    now = time.time()
    with _db_lock:
        db = _cache()
        for d in got:
            if d.get('id'):
                db.execute('INSERT OR REPLACE INTO docs VALUES (?,?,?)', (d['id'], now, json.dumps(d)))
        db.execute('INSERT OR REPLACE INTO queries VALUES (?,?,?)', (key, now, json.dumps([d['id'] for d in got if d.get('id')])))
        db.commit()
    return [_shape(d) for d in _order(got, name)[:limit]]


def cached_text(aon_id):
    """Full text of a cached record ('' if not cached); search/by_id results are cut at 2500 characters."""
    with _db_lock:
        row = _cache().execute('SELECT doc FROM docs WHERE id = ?', (str(aon_id).lower(),)).fetchone()
    return (json.loads(row[0]).get('text') or '') if row else ''


def by_id(aon_ids, refresh=False, fetch=True):
    """Records by AoN id (e.g. 'spell-119'), as linked in pre_remaster_version / remaster_version.

    Returns one entry per id, in order: the record, or {'aon_id', 'not_found': True}, or
    {'aon_id', 'unavailable': True} when AoN can't be reached and the id isn't cached.
    fetch=False never contacts the site: None if it would have to.
    """
    ids = list(dict.fromkeys(str(i).strip().lower() for i in (aon_ids or []) if str(i).strip()))
    now = time.time()
    found, stale, gone, todo = {}, {}, set(), []
    with _db_lock:
        db = _cache()
        for i in ids:
            row = db.execute('SELECT fetched, doc FROM docs WHERE id = ?', (i,)).fetchone()
            miss = db.execute('SELECT fetched FROM missing WHERE id = ?', (i,)).fetchone()
            if row and not refresh and now - row[0] < TTL:
                found[i] = json.loads(row[1])
            elif miss and not refresh and now - miss[0] < TTL_EMPTY:
                gone.add(i)
            else:
                if row:
                    stale[i] = json.loads(row[1])
                todo.append(i)
    if todo and not fetch:
        return None
    unavailable = set()
    if todo:
        with _fetch_lock:
            try:
                got = {d['id']: _slim(d) for d in _post({'size': len(todo), '_source': FIELDS, 'query': {'terms': {'id': todo}}}) if d.get('id')}
            except AonError:
                got = None
        if got is None:
            unavailable = {i for i in todo if i not in stale}
            if not found and not stale and not gone:
                raise AonError('Archives of Nethys could not be reached and nothing is cached')
        else:
            now = time.time()
            with _db_lock:
                db = _cache()
                for i in todo:
                    if i in got:
                        db.execute('INSERT OR REPLACE INTO docs VALUES (?,?,?)', (i, now, json.dumps(got[i])))
                        db.execute('DELETE FROM missing WHERE id = ?', (i,))
                        found[i] = got[i]
                        stale.pop(i, None)
                    else:
                        db.execute('INSERT OR REPLACE INTO missing VALUES (?,?)', (i, now))
                        gone.add(i)
                        stale.pop(i, None)
                db.commit()
    out = []
    for i in ids:
        if i in found:
            out.append(_shape(found[i]))
        elif i in stale:
            out.append(_shape(stale[i], stale=True))
        elif i in unavailable:
            out.append({'aon_id': i, 'unavailable': True})
        else:
            out.append({'aon_id': i, 'not_found': True})
    return out
