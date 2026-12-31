"""The public demo. Same worker and page as the private product, but a visitor can only check one fixed sample project.

Usage: python demo.py FOLDER [PORT]      (SAGIT_BOX_FOLDER: the demo folder, SAGIT_SAMPLE: the list of its files and checksums)
No uploads, no file names or folders from visitors, no Box browsing. Every visitor works in a temporary copy.
"""
import collections
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from http.cookies import CookieError, SimpleCookie
from pathlib import Path

import web
from web import Problem
from workspace import Workspace, now

PER_VISITOR, PER_DAY, WAITING = 3, 60, 4            # checks an hour, checks a day for everyone, places in line
KEEP = 60 * 60                                      # a visitor's copy is deleted after an hour
JOB_LIMIT = 17 * 60
SALT = secrets.token_bytes(16)                      # visitors' addresses are only kept as salted hashes


class Limits:
    def __init__(self, file):
        self.file, self.lock = Path(file), threading.Lock()

    def rows(self):
        try:
            return [r for r in json.loads(self.file.read_text()) if time.time() - r[0] < 86400]
        except (OSError, ValueError):
            return []

    def left(self):
        return max(0, PER_DAY - len(self.rows()))

    def take(self, *who):
        with self.lock:
            rows = self.rows()
            if len(rows) >= PER_DAY:
                raise Problem(429, "The demo has reached its limit of live checks for today. You can still look at the last completed run.")
            if any(sum(time.time() - t < 3600 and w in names for t, *names in rows) >= PER_VISITOR for w in who):
                raise Problem(429, f"You have used your {PER_VISITOR} live checks for this hour. You can still look at the last completed run.")
            self.file.write_text(json.dumps([*rows, [time.time(), *who]]))


class Line:
    """One job at a time for everyone, in order."""

    def __init__(self, root):
        self.root, self.jobs, self.now, self.changed = root, collections.deque(), None, threading.Condition()
        threading.Thread(target=self.work, daemon=True).start()

    def place(self, visitor):
        """None: not in line. 0: running. Otherwise the number of jobs ahead."""
        if visitor is None:
            return None
        if self.now == visitor:
            return 0
        return next((i + 1 for i, (v, _) in enumerate(self.jobs) if v == visitor), None)

    def check_room(self, visitor):
        if self.place(visitor) is not None:
            raise Problem(409, "Sagit is already working for you.")
        if len(self.jobs) >= WAITING:
            raise Problem(429, "Several people are using the demo right now. Try again in a few minutes.")

    def add(self, visitor, args):
        with self.changed:
            self.check_room(visitor)
            self.jobs.append((visitor, args))
            self.changed.notify()

    def work(self):
        while True:
            with self.changed:
                while not self.jobs:
                    self.changed.wait()
                self.now, args = self.jobs.popleft()
            folder = self.root / "visitors" / self.now
            try:
                with open(self.root / "worker.log", "ab") as log:
                    subprocess.run([sys.executable, str(web.HERE / "worker.py"), str(folder), *args], stdin=subprocess.DEVNULL, stdout=log, stderr=log, timeout=JOB_LIMIT)
                self.record(folder)
            except (OSError, subprocess.SubprocessError) as e:
                print(now(), "job failed", type(e).__name__, flush=True)
            finally:
                self.now = None

    def record(self, folder):
        """Keep the last completed run, to show when no live check is possible. The page always labels it as recorded."""
        ws = Workspace(folder)
        for i in ws.checks()[:1]:
            report = ws.report(i)
            if report["result"] != "repaired" or report["repaired"]["remaining"]:
                return
            new, old = self.root / "recorded.new", self.root / "recorded"
            shutil.rmtree(new, ignore_errors=True)
            shutil.copytree(ws.check_folder(i), new / "checks" / i, ignore=shutil.ignore_patterns("work"))
            shutil.rmtree(old, ignore_errors=True)
            new.replace(old)


def public(data):
    """What a visitor may see of a stored record: everything except the Box folder's ID, which is in "job" and in the settings."""
    if isinstance(data, list):
        return [public(x) for x in data]
    if isinstance(data, dict):
        return {k: {"name": v["name"]} if k == "folder" and isinstance(v, dict) else public(v) for k, v in data.items() if k != "job"}
    return data


class Demo(web.Handler):
    root = line = limits = sample = watched = None
    warmed = 0

    def handle_with(self, action):
        self.extra, self.visitor, self.ws = {}, None, None
        try:
            cookie = SimpleCookie(self.headers.get("Cookie", "")).get("sagit")
        except CookieError:
            cookie = None
        if cookie and re.fullmatch(r"[0-9a-f]{32}", cookie.value):
            self.visitor = cookie.value
            if (self.root / "visitors" / self.visitor).is_dir():
                self.ws = Workspace(self.root / "visitors" / self.visitor)
        super().handle_with(action)

    def send_json(self, data, status=200):
        super().send_json(public(data), status)

    def recorded(self):
        return Workspace(self.root / "recorded")

    def busy(self):
        return self.line.place(self.visitor) is not None

    def get(self, url):
        parts = url.path.strip("/").split("/")
        if url.path in web.STATIC:
            if url.path == "/":
                self.tidy()
                self.warm()
            return self.send_file(web.HERE / "static" / web.STATIC[url.path])
        if url.path == "/api/state":
            return self.send_json(self.state())
        if (len(parts) == 3 and parts[:2] == ["api", "checks"]) or (len(parts) == 3 and parts[0] == "media" and web.MEDIA.fullmatch(parts[2])):
            check_id = parts[2] if parts[0] == "api" else parts[1]
            ws = next((w for w in (self.ws, self.recorded(), Workspace(self.root / "watched")) if w and w.check_folder(check_id).is_dir()), None)          # only the visitor's own runs, or the two recorded ones
            if ws and parts[0] == "api":
                return self.send_json(self.found(ws.report(check_id)))
            if ws:
                return self.send_file(ws.check_folder(check_id) / "media" / parts[2])
        if len(parts) == 2 and parts[0] == "download" and self.ws:
            return self.download(parts[1])
        raise FileNotFoundError

    def state(self):
        place, last = self.line.place(self.visitor), self.recorded().checks()[:1]
        state = super().state() if self.ws else {"settings": None, "versions": [], "checks": [], "status": None, "watch": {"on": False}, "exports": {}}
        if place:
            state["status"] = {"kind": "check", "running": True, "step": "queued", "facts": {"ahead": place}, "files": [], "tested": []}
        report = self.recorded().report(last[0]) if last else None
        return {**state, "busy": place is not None, "demo": True, "left": self.limits.left(), "watched": self.watched, "recorded": report and {"id": report["id"], "at": report["repaired"]["finished"]}}

    def download(self, check_id):
        """Only the repaired project file: the sample footage is not handed out."""
        report = self.found(self.ws.report(check_id))
        done = report.get("repaired")
        file = self.ws.check_folder(check_id) / "work" / "files" / (done or {}).get("file", "-")
        if not done or not file.exists() or web.engine.sha256(file) != done["sha256"]:
            raise Problem(410, "This download is no longer available. Run the sample again.")
        self.extra = {"Content-Disposition": f'attachment; filename="{file.name}"'}
        self.send_file(file)

    def post(self, url):
        data, parts = self.body(), url.path.strip("/").split("/")[1:]
        if parts == ["check"]:
            return self.begin()
        if len(parts) == 3 and parts[0] == "checks" and parts[2] in ("approve", "keep") and self.ws:
            return self.decide(parts[1], parts[2], data.get("shots"))
        raise FileNotFoundError

    def begin(self):
        with self.starting:
            visitor = self.visitor or secrets.token_hex(16)
            self.line.check_room(visitor)
            address = self.headers.get("Fly-Client-IP", "")
            self.limits.take(visitor, *([hashlib.sha256(SALT + address.encode()).hexdigest()[:16]] if address else []))
            self.tidy()
            folder = self.root / "visitors" / visitor
            shutil.rmtree(folder, ignore_errors=True)          # every run starts from nothing
            self.visitor, self.ws = visitor, Workspace(folder)
            self.ws.write("settings.json", {"folder": {"id": os.environ["SAGIT_BOX_FOLDER"], "name": "Sample footage"}, "project": self.sample["project"], "watching": False})
            self.extra = {"Set-Cookie": f"sagit={visitor}; Path=/; Max-Age={KEEP}; HttpOnly; Secure; SameSite=Strict"}
            self.job("demo")

    def job(self, *args):
        self.line.check_room(self.visitor)
        web.worker.Status(self.ws, args[0])
        self.line.add(self.visitor, args)
        self.send_json({"started": True}, 202)

    def warm(self):
        """Ask Box for something small when a page opens, so Fly.io renews its hourly Box login before a visitor starts a check."""
        if time.time() - Demo.warmed > 600:
            Demo.warmed = time.time()
            threading.Thread(target=lambda: web.BoxStore().list(), daemon=True).start()

    def tidy(self):
        for folder in (self.root / "visitors").iterdir():
            if self.line.place(folder.name) is None and time.time() - folder.stat().st_mtime > KEEP:
                shutil.rmtree(folder, ignore_errors=True)


def make(root, port):
    root = Path(root)
    (root / "visitors").mkdir(parents=True, exist_ok=True)
    Demo.root, Demo.line, Demo.limits = root, Line(root), Limits(root / "limits.json")
    Demo.sample = json.loads(Path(os.environ["SAGIT_SAMPLE"]).read_text(encoding="utf-8"))
    looks = Path(os.environ["SAGIT_SAMPLE"]).with_name("watching.json")          # real looks, recorded on the maker's own Sagit
    Demo.watched = json.loads(looks.read_text(encoding="utf-8")) if looks.exists() else None
    for look in Demo.watched["looks"] if Demo.watched else []:          # the check a look started can only be opened if its record was put on this Sprite
        if "check" in look and not (root / "watched" / "checks" / look["check"]["id"] / "report.json").exists():
            del look["check"]["id"]
    return web.Server(("127.0.0.1", port), Demo)


if __name__ == "__main__":
    os.umask(0o077)
    server = make(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 8080)
    print("Demo is ready on port", server.server_port, flush=True)
    server.serve_forever()
