"""The rules data for a page in the browser, without an AI: python -m pf2e_mcp.web, or pf2e-mcp-web.

Serves the character viewer (char_explorer.html) on this computer only and answers its questions:
  GET  /api/status              what data there is
  GET  /api/rule?name=&type=    records with this name
  GET  /api/search?q=&type=     full-text search
  POST /api/check               body: a Fantasy Grounds export. Outdated entries and feats that don't fit
Nothing is stored, and this program sends nothing to the internet: no update check, no Archives of Nethys.
"""
import argparse
import html
import json
import os
import re
import sqlite3
import sys
import webbrowser
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

from mcp.server.mcpserver.exceptions import ToolError

from . import editions, feats, freshness, server

MAX_BODY = 32 * 1024 * 1024
BAD_INDEX = 'The index is damaged or was built by an older version. Run: pf2e-mcp-index'


class Problem(Exception):
    def __init__(self, status, text):
        super().__init__(text)
        self.status = status


def status():
    try:
        v = version('pf2e-mcp')
    except PackageNotFoundError:
        v = 'dev'
    with server._db() as db:
        counts = dict(db.execute('SELECT source, COUNT(*) FROM records GROUP BY source').fetchall())
    return {'app': 'pf2e-mcp', 'version': v, 'records': counts, 'warning': freshness.orc_missing()}


def check(body):
    """body: the bytes of an export with one character."""
    if re.search(rb'<!(?:DOCTYPE|ENTITY)', body, re.I):
        raise Problem(400, 'A Fantasy Grounds export has no DOCTYPE.')
    try:
        root = ET.fromstring(body)
    except (ET.ParseError, LookupError, ValueError) as e:  # LookupError: an encoding nobody knows
        raise Problem(400, f'Not readable as XML: {e}') from e
    c = root if root.tag == 'character' else root.find('character')
    if c is None:
        raise Problem(400, 'No character in this file.')
    with server._db() as db:
        return {'outdated': editions.compare(c, db), 'feats': feats.check(c, db), 'warning': freshness.orc_note().strip()}


def rule(name, type_=None):
    r = server.get(name, type_ or None)
    return {'records': [{k: x[k] for k in ('source', 'book', 'type', 'name', 'level', 'rarity', 'traits', 'remaster', 'text')} for x in r['records']],
            'changes': r.get('remaster_changes', [])}


def search(q, type_=None):
    joined = ''.join(q.split())
    with server._db() as db:
        if joined != q.strip() and server._find(db, joined, type_ or None) and not server._find(db, q, type_ or None):
            q = joined  # "fire ball"
    return {'results': server.search(q, type_ or None, limit=30)}


class Handler(BaseHTTPRequestHandler):
    page = exports = None  # Paths, set by serve()
    timeout = 30  # seconds without a byte

    def log_message(self, *args):
        pass

    def send(self, status, body, kind='application/json'):
        data = body if isinstance(body, bytes) else (body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)).encode()
        self.send_response(status)
        self.send_header('Content-Type', f'{kind}; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        self.wfile.write(data)

    def own_page(self):
        """Only this computer's own page may ask: other websites, and names that merely point here, are refused."""
        port = self.server.server_port
        hosts = {f'127.0.0.1:{port}', f'localhost:{port}'}
        origin = self.headers.get('Origin')
        return (self.headers.get('Host') in hosts and (origin is None or origin in {f'http://{h}' for h in hosts})
                and self.headers.get('Sec-Fetch-Site', 'same-origin') in ('same-origin', 'none'))

    def answer(self, fn):
        if not self.own_page():
            return self.send(403, {'error': 'Only for the page served from here.'})
        try:
            self.send(200, fn())
        except Problem as e:
            self.send(e.status, {'error': str(e)})
        except ToolError as e:
            self.send(404, {'error': re.split(r' Try (?:the search tool|fewer words)', str(e))[0]})  # the rest is meant for an AI
        except ConnectionError:
            raise
        except sqlite3.DatabaseError:
            self.send(500, {'error': BAD_INDEX})
        except Exception as e:
            self.send(500, {'error': f'This file or question could not be handled ({type(e).__name__}: {e}).'})

    def do_GET(self):
        url = urlsplit(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        path = unquote(url.path)
        if path == '/api/status':
            return self.answer(status)
        if path == '/api/rule':
            return self.answer(lambda: rule(q.get('name', ''), q.get('type')))
        if path == '/api/search':
            return self.answer(lambda: search(q.get('q', ''), q.get('type')))
        if not self.own_page():
            return self.send(403, 'Only for this computer.', 'text/plain')
        if path in ('/', '/' + self.page.name):
            return self.send(200, self.page.read_bytes(), 'text/html')
        if path.startswith('/exports/') and self.exports and self.exports.is_dir():
            return self.export(path[len('/exports/'):])
        self.send(404, 'Not found.', 'text/plain')

    def export(self, name):
        """The list of exports, or one of the listed files. Nothing else in the folder can be read."""
        files = {p.name: p for p in self.exports.iterdir() if p.is_file() and (p.suffix.lower() == '.xml' or p.name == 'spell_library.json')
                 and p.resolve().is_relative_to(self.exports.resolve())}
        if not name:
            links = ''.join(f'<a href="{quote(n)}">{html.escape(n)}</a>\n' for n in sorted(files, key=str.casefold))
            return self.send(200, links, 'text/html')
        if name not in files:
            return self.send(404, 'Not found.', 'text/plain')
        self.send(200, files[name].read_bytes(), 'application/json' if name.endswith('.json') else 'text/xml')

    def do_POST(self):
        try:
            size = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            size = -1
        if urlsplit(self.path).path != '/api/check' or not 0 < size <= MAX_BODY:
            self.close_connection = True
            return self.send(400, {'error': 'Expected an export of at most 32 MB at /api/check.'})
        if not self.own_page():
            self.rfile.read(min(size, 65536))
            return self.send(403, {'error': 'Only for the page served from here.'})
        body = self.rfile.read(size)
        self.answer(lambda: check(body))


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != 'nt'  # on Windows this would let two programs share the port

    def handle_error(self, request, client_address):
        if not isinstance(sys.exception(), ConnectionError):  # a closed tab
            super().handle_error(request, client_address)


def serve(page, exports=None, port=8765):
    """A server ready to run; port 0 takes any free one."""
    handler = type('PageHandler', (Handler,), {'page': page, 'exports': exports})
    return Server(('127.0.0.1', port), handler)


def main():
    ap = argparse.ArgumentParser(prog='pf2e-mcp-web', description='Open the character viewer with the rules data behind it. Only this computer can reach it.')
    ap.add_argument('page', type=Path, help='path to char_explorer.html')
    ap.add_argument('--exports', type=Path, default=server.EXPORTS, help='folder with character exports (default: PF2E_MCP_EXPORTS, else exports/ next to the page)')
    ap.add_argument('--port', type=int, default=8765)
    ap.add_argument('--no-browser', action='store_true', help="don't open the browser")
    args = ap.parse_args()
    os.environ['PF2E_MCP_UPDATE_CHECK'] = '0'  # no question to GitHub from here
    if not 0 <= args.port <= 65535:
        sys.exit('--port needs a number up to 65535.')
    page = args.page.expanduser().resolve()
    if page.is_dir():
        page /= 'char_explorer.html'
    if not page.is_file():
        sys.exit(f'No page at {page}')
    try:
        s = status()
    except ToolError as e:
        sys.exit(str(e))
    except sqlite3.DatabaseError:
        sys.exit(BAD_INDEX)
    if s['warning']:
        print(s['warning'])
    try:
        web = serve(page, (args.exports or page.parent / 'exports').expanduser(), args.port)
    except OSError as e:
        sys.exit(f'Port {args.port}: {e.strerror}. Choose another one with --port.')
    url = f'http://127.0.0.1:{web.server_port}/'
    print(f'{url}  (stop with Ctrl+C)')
    if not args.no_browser:
        webbrowser.open(url)
    try:
        web.serve_forever()
    except KeyboardInterrupt:
        print()


if __name__ == '__main__':
    main()
