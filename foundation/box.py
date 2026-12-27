"""Read one Box folder through a Fly.io connector. The Box credential stays in the connector.

Usage: python box.py list | python box.py fetch PATH TARGET      (SAGIT_BOX_URL, SAGIT_BOX_FOLDER must be set)
"""
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

from project import ProjectError

PART = 32 * 1024 * 1024      # the connector allows at most 64 MiB in one response
MAX_FILE = 2 * 1024 ** 3


class BoxStore:
    """Read-only: this class has no call that writes to Box."""

    def __init__(self, base=None, folder=None):
        self.base = (base or os.environ["SAGIT_BOX_URL"]).rstrip("/")
        self.root = folder or os.environ["SAGIT_BOX_FOLDER"]
        if not re.fullmatch(r"[1-9]\d*", self.root):
            raise ProjectError("box", "Choose one Box folder first. Sagit never watches the whole account.")
        self.ids, self.sha1, self.calls = {"": self.root}, {}, 0

    def _get(self, path, **headers):
        self.calls += 1
        try:
            return urllib.request.urlopen(urllib.request.Request(self.base + path, headers=headers), timeout=120)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 404):
                raise ProjectError("box-access", "Sagit can't open this Box folder. Check that Box is still connected and the "
                                   "folder still exists. Nothing was changed.") from None
            raise ProjectError("box", f"Box could not complete the request ({e.code}). Try again later.") from None
        except OSError:
            raise ProjectError("box", "Sagit could not reach Box. Try again later.") from None

    def list(self, rel=""):
        rel = "" if rel == "." else rel
        if rel not in self.ids:
            self.list(str(Path(rel).parent.as_posix()))
        rows, offset = [], 0
        while True:
            with self._get(f"/2.0/folders/{self.ids[rel]}/items?fields=type,name,size,sha1,file_version&limit=1000&offset={offset}") as r:
                page = json.load(r)
            for e in page["entries"]:
                if e["type"] not in ("file", "folder"):
                    continue
                path = f"{rel}/{e['name']}" if rel else e["name"]
                self.ids[path] = e["id"]
                if e["type"] == "file":
                    self.sha1[path] = e["sha1"]
                rows.append({"name": e["name"], "folder": e["type"] == "folder", "size": e.get("size") or 0})
            offset += len(page["entries"])
            if not page["entries"] or offset >= page["total_count"]:
                return rows

    def fetch(self, rel, target):
        parent = Path(rel).parent.as_posix()
        if rel not in self.ids:
            try:
                self.list("" if parent == "." else parent)
            except KeyError:
                raise FileNotFoundError(rel) from None
        if rel not in self.sha1:
            raise FileNotFoundError(rel)
        target = Path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        part, done, total, h = target.with_name(target.name + ".part"), 0, None, hashlib.sha1()
        with open(part, "wb") as out:
            while total is None or done < total:
                with self._get(f"/2.0/files/{self.ids[rel]}/content", Range=f"bytes={done}-{done + PART - 1}") as r:
                    data = r.read()
                    size = r.headers.get("Content-Range", "").rpartition("/")[2]
                    if r.status == 200:
                        total = len(data) if not done else -1
                    elif size.isdigit():
                        total = int(size)
                if not data or total is None or not 0 < total <= MAX_FILE:
                    raise ProjectError("box", "Box returned an incomplete file. Nothing was changed.")
                out.write(data)
                h.update(data)
                done += len(data)
        if h.hexdigest() != self.sha1[rel]:
            part.unlink()
            raise ProjectError("box", "A file from Box did not match its checksum, so Sagit did not use it.")
        part.replace(target)


if __name__ == "__main__":
    store = BoxStore()
    if sys.argv[1] == "list":
        def walk(rel):
            for e in store.list(rel):
                path = f"{rel}/{e['name']}" if rel else e["name"]
                print("folder" if e["folder"] else store.sha1[path], e["size"], path)
                if e["folder"]:
                    walk(path)
        walk("")
    else:
        store.fetch(sys.argv[2], sys.argv[3])
        print("ok", store.sha1[sys.argv[2]], store.calls, "calls")
