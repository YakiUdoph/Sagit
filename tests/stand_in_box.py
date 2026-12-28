"""A stand-in for Box, for tests only: serves one folder from disk with the few read calls Sagit uses.

Usage: stand_in_box.py FOLDER PORT [TRASH_FOLDER]
Like a real account it has a top level, folder 0, which shows FOLDER. TRASH_FOLDER: what the account's Trash shows.
"""
import hashlib
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit


def make(root, port, trash=None, extra=()):
    """extra: more files or folders on the account's top level."""
    root = Path(root).resolve()
    tops = [root, *(Path(p).resolve() for p in extra)]
    ids = {str(i + 1): p for i, p in enumerate(q for top in tops for q in (top, *(sorted(top.rglob("*")) if top.is_dir() else ())))}
    number = {p: i for i, p in ids.items()}

    class Box(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            _, version, kind, item, what = urlsplit(self.path).path.split("/")
            path = ids.get(item)
            if kind == "folders" and what == "items" and (item in ("0", "trash") or path and path.is_dir()):
                inside = tops if item == "0" else sorted(Path(trash).iterdir()) if item == "trash" and trash else [] if item == "trash" else sorted(path.iterdir())
                rows = [{"type": "folder" if p.is_dir() else "file", "id": number.get(p, "999"), "name": p.name, "size": p.stat().st_size, "content_created_at": None,
                         "sha1": None if p.is_dir() else hashlib.sha1(p.read_bytes()).hexdigest()} for p in inside]
                body, status = json.dumps({"entries": rows, "total_count": len(rows)}).encode(), 200
            elif path is None or path.is_dir():
                return self.send_error(404)
            elif what == "versions":
                body, status = b'{"entries": [], "total_count": 0}', 200
            else:
                data = path.read_bytes()
                a, b = (int(x) for x in self.headers["Range"].removeprefix("bytes=").split("-"))
                body, status = data[a:b + 1], 206
            self.send_response(status)
            if status == 206:
                self.send_header("Content-Range", f"bytes {a}-{a + len(body) - 1}/{len(data)}")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return ThreadingHTTPServer(("127.0.0.1", int(port)), Box)


if __name__ == "__main__":
    make(*sys.argv[1:4]).serve_forever()
