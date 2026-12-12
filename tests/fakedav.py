"""A small stand-in for Nextcloud's WebDAV (PROPFIND depth 1, GET, PUT with If-Match / If-None-Match, MKCOL, basic
auth) on loopback -- the tests never reach a real Nextcloud."""
import base64
import hashlib
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, unquote, urlparse

USER, PASSWORD = "tester", "app-pass-123"
ROOT = f"/remote.php/dav/files/{USER}/"


class DavState:
    def __init__(self):
        self.files = {}          # path below ROOT -> bytes
        self.dirs = set()        # path below ROOT, no trailing slash
        self.requests = []

    def etag(self, p):
        return '"' + hashlib.sha256(self.files[p]).hexdigest()[:16] + '"'


def make_handler(state: DavState):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _rel(self):
            path = unquote(urlparse(self.path).path)
            if not path.startswith(ROOT):
                return None
            return path[len(ROOT):].strip("/")

        def _auth(self):
            want = "Basic " + base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()
            if self.headers.get("Authorization") != want:
                self.send_response(401)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return False
            return True

        def _send(self, code, body=b"", headers=None):
            self.send_response(code)
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            return self.rfile.read(n) if n else b""

        def do_PROPFIND(self):
            self._body()
            state.requests.append(("PROPFIND", self.path))
            if not self._auth():
                return
            rel = self._rel()
            if rel is None or (rel and rel not in state.dirs):
                return self._send(404)
            items = [(rel, True, "")]
            pre = rel + "/" if rel else ""
            for d in state.dirs:
                if d.startswith(pre) and "/" not in d[len(pre):] and d != rel:
                    items.append((d, True, ""))
            for f in state.files:
                if f.startswith(pre) and "/" not in f[len(pre):]:
                    items.append((f, False, state.etag(f)))
            xml = ['<?xml version="1.0"?><d:multistatus xmlns:d="DAV:">']
            for p, is_dir, etag in items:
                href = ROOT + quote(p) + ("/" if is_dir and p else "")
                rt = "<d:collection/>" if is_dir else ""
                xml.append(f"<d:response><d:href>{href}</d:href><d:propstat><d:prop><d:resourcetype>{rt}"
                           f"</d:resourcetype><d:getetag>{etag}</d:getetag></d:prop></d:propstat></d:response>")
            xml.append("</d:multistatus>")
            self._send(207, "".join(xml).encode(), {"Content-Type": "application/xml"})

        def do_GET(self):
            state.requests.append(("GET", self.path))
            if not self._auth():
                return
            rel = self._rel()
            if rel not in state.files:
                return self._send(404)
            self._send(200, state.files[rel], {"ETag": state.etag(rel)})

        def do_PUT(self):
            body = self._body()
            state.requests.append(("PUT", self.path))
            if not self._auth():
                return
            rel = self._rel()
            parent = rel.rsplit("/", 1)[0] if "/" in rel else ""
            if parent and parent not in state.dirs:
                return self._send(409)
            if self.headers.get("If-None-Match") == "*" and rel in state.files:
                return self._send(412)
            m = self.headers.get("If-Match")
            if m is not None and (rel not in state.files or state.etag(rel) != m):
                return self._send(412)
            existed = rel in state.files
            state.files[rel] = body
            self._send(204 if existed else 201, b"", {"ETag": state.etag(rel)})

        def do_MKCOL(self):
            state.requests.append(("MKCOL", self.path))
            if not self._auth():
                return
            rel = self._rel()
            if rel in state.dirs:
                return self._send(405)
            parent = rel.rsplit("/", 1)[0] if "/" in rel else ""
            if parent and parent not in state.dirs:
                return self._send(409)
            state.dirs.add(rel)
            self._send(201)

    return H


class FakeDav:
    def __enter__(self):
        self.state = DavState()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.state))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        return self

    def __exit__(self, *a):
        self.srv.shutdown()
