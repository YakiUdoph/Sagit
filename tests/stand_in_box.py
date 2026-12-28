"""A stand-in for Box, for tests only: serves one folder from disk with the few read calls Sagit uses. Usage: stand_in_box.py FOLDER PORT"""
import hashlib
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(sys.argv[1]).resolve()
ids = {str(i + 1): p for i, p in enumerate([ROOT, *sorted(ROOT.rglob("*"))])}
number = {p: i for i, p in ids.items()}


class Box(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        _, version, kind, item, what = urlsplit(self.path).path.split("/")
        path = ids.get(item)
        if path is None:
            return self.send_error(404)
        if kind == "folders" and what == "items":
            rows = [{"type": "folder" if p.is_dir() else "file", "id": number[p], "name": p.name, "size": p.stat().st_size, "content_created_at": None,
                     "sha1": None if p.is_dir() else hashlib.sha1(p.read_bytes()).hexdigest()} for p in sorted(path.iterdir())]
            body, status = json.dumps({"entries": rows, "total_count": len(rows)}).encode(), 200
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


ThreadingHTTPServer(("127.0.0.1", int(sys.argv[2])), Box).serve_forever()
