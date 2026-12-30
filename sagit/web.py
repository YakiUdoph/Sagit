"""Sagit's private page. Python's own web server, no framework. Fly.io checks who may open the private address.

Usage: python web.py WORKSPACE [PORT]
"""
import errno
import json
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import engine
import worker
from box import BoxStore
from engine import ProjectError
from workspace import Workspace, now

HERE = Path(__file__).resolve().parent
STATIC = {"/": "index.html", "/app.js": "app.js", "/style.css": "style.css", "/icon.svg": "icon.svg", "/fonts/gabarito.woff2": "fonts/gabarito.woff2", "/fonts/figtree.woff2": "fonts/figtree.woff2"}
mimetypes.add_type("font/woff2", ".woff2")
MEDIA = re.compile(r"(approved|project|repair|repaired)(-\d{1,4})?\.(mp4|jpg)")
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; media-src 'self'; font-src 'self'; connect-src 'self'; "
                               "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin", "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


class Problem(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class Server(ThreadingHTTPServer):
    """One thread per connection, up to a limit."""
    daemon_threads, request_queue_size = True, 64
    slots = threading.BoundedSemaphore(96)

    def process_request(self, request, address):
        if self.slots.acquire(blocking=False):
            super().process_request(request, address)
        else:
            self.shutdown_request(request)

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.slots.release()


class Handler(BaseHTTPRequestHandler):
    server_version, sys_version, protocol_version = "Sagit", "", "HTTP/1.1"
    timeout = 30
    ws, child, starting, extra = None, None, threading.Lock(), {}
    plan = (0, None)                 # when Fly.io was last asked about the schedule, and its answer

    def log_message(self, form, *args):
        print(now(), self.command, urlsplit(self.path).path, args[1] if len(args) > 1 else "", flush=True)      # no names, no queries

    def do_GET(self):
        self.handle_with(self.get)

    def do_HEAD(self):
        self.handle_with(self.get)

    def do_POST(self):
        self.handle_with(self.post)

    def handle_with(self, action):
        try:
            action(urlsplit(self.path))
        except Problem as e:
            self.send_json({"error": str(e)}, e.status)
        except ProjectError as e:
            self.send_json({"error": str(e)}, 409)
        except FileNotFoundError:
            self.send_json({"error": "Not found."}, 404)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            self.close_connection = True
        except OSError as e:
            if e.errno != errno.ENOSPC:
                raise
            self.send_json({"error": "Sagit's disk is full, so this was not saved. Your files were not changed."}, 507)

    # --- answers
    def start(self, status, kind, length=None, **more):
        self.send_response(status)
        for k, v in {**HEADERS, **self.extra, "Content-Type": kind, "Cache-Control": "no-store", **{k.replace("_", "-"): v for k, v in more.items()}}.items():
            self.send_header(k, v)
        self.send_header("Connection", "close")             # no idle connections: a reused one could close just as it is needed
        self.close_connection = True
        if length is not None:
            self.send_header("Content-Length", str(length))
        self.end_headers()

    def send_json(self, data, status=200):
        body = json.dumps(data).encode()
        self.start(status, "application/json", len(body))
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_file(self, path):
        """Send a file, or the part of it a video player asks for."""
        size, kind = path.stat().st_size, mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        a, b, status, more = 0, size - 1, 200, {"Accept_Ranges": "bytes"}
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
        if m and any(m.groups()) and size:
            a = int(m[1]) if m[1] else max(0, size - int(m[2]))
            b = min(size - 1, int(m[2])) if m[1] and m[2] else size - 1
            if a > b:
                return self.start(416, kind, 0, Content_Range=f"bytes */{size}")
            status, more["Content_Range"] = 206, f"bytes {a}-{b}/{size}"
        self.start(status, kind + ("; charset=utf-8" if kind.startswith("text/") or "javascript" in kind else ""), b - a + 1, **more)
        if self.command == "HEAD":
            return
        with open(path, "rb") as f:
            f.seek(a)
            left = b - a + 1
            while left > 0 and (data := f.read(min(left, 1 << 18))):
                self.wfile.write(data)
                left -= len(data)

    # --- pages
    def get(self, url):
        ws, parts = self.ws, url.path.strip("/").split("/")
        if url.path in STATIC:
            return self.send_file(HERE / "static" / STATIC[url.path])
        if url.path == "/api/state":
            return self.send_json(self.state())
        if url.path == "/api/box":
            return self.send_json(self.browse(parse_qs(url.query).get("folder", ["0"])[0]))
        if len(parts) == 3 and parts[:2] == ["api", "checks"]:
            return self.send_json(self.found(ws.report(parts[2])))
        if len(parts) == 3 and parts[0] == "media" and MEDIA.fullmatch(parts[2]):
            return self.send_file(ws.check_folder(parts[1]) / "media" / parts[2])
        if len(parts) == 2 and parts[0] == "download":
            return self.download(parts[1])
        raise FileNotFoundError

    @staticmethod
    def found(thing):
        if thing is None:
            raise FileNotFoundError
        return thing

    def busy(self):
        return bool(Handler.child and Handler.child.poll() is None) or self.ws.busy()

    def state(self):
        ws = self.ws
        busy, status, rows = self.busy(), ws.read("status.json"), []
        for r in ws.reports()[:12]:
            rows.append({k: r.get(k) for k in ("id", "started", "trigger", "result", "problem", "project")} | {
                "version": r["version"]["n"], "swapped": [s["n"] for s in r["shots"] if s["state"] in ("repair", "unresolved")]})
        if status and status["running"] and not busy:
            status = {**status, "running": False, "step": "problem", "problem": "The last job was interrupted. Your files were not changed. Run it again."}
        return {"settings": ws.read("settings.json"), "versions": ws.versions(), "checks": rows, "status": status, "busy": busy, "watch": self.watch(), "exports": ws.read("exports.json", {})}

    def watch(self):
        """Watching, from real events only: when Sagit last read the folder's list, what that look found, and when Fly.io will wake it next."""
        ws, settings = self.ws, self.ws.read("settings.json")
        on, look, seen = bool(settings and settings.get("watching")), ws.look(), ws.seen()
        last = max(filter(None, (look and look["at"], seen and seen["at"])), default=None)
        return {"on": on, "last": last, "look": look, "looks": ws.looks()[-24:], "next": self.next_look() if on else None}

    @staticmethod
    def next_look():
        """The next run Fly.io has planned for the hourly look, or None if it has not planned any."""
        asked, plan = Handler.plan
        if time.time() - asked > 30:
            plan = None
            if shutil.which("sprite-env"):
                try:
                    r = subprocess.run(["sprite-env", "automation", "get", "sagit-look"], timeout=20, capture_output=True, text=True)
                    plan = json.loads(r.stdout)["data"] if r.returncode == 0 else None
                except (ValueError, KeyError, TypeError, subprocess.TimeoutExpired):
                    pass
            Handler.plan = time.time(), plan
        return plan.get("next_run_at") if isinstance(plan, dict) and plan.get("enabled") else None

    def browse(self, folder):
        """Names in one Box folder, for choosing. Listing the top level only shows names: Sagit never watches the whole account."""
        if not re.fullmatch(r"\d{1,20}", folder):
            raise Problem(400, "That isn't a Box folder.")
        page = json.loads(BoxStore(folder="1", retry=(1, 3, 8))._get(f"/2.0/folders/{folder}/items?fields=type,name,size&limit=1000")[2])
        return {"folders": [{"id": e["id"], "name": e["name"]} for e in page["entries"] if e["type"] == "folder"],
                "files": [{"name": e["name"], "size": e.get("size", 0)} for e in page["entries"] if e["type"] == "file"]}

    def download(self, check_id):
        """The repaired project with the footage it uses, as one zip. Built while it is sent, so it needs no disk space."""
        report = self.found(self.ws.report(check_id))
        done, files = report.get("repaired"), self.ws.check_folder(check_id) / "work" / "files"
        if not done or not (files / done["file"]).exists():
            raise Problem(410, "This download is no longer available. Run a new check and approve the repair again.")
        if engine.sha256(files / done["file"]) != done["sha256"]:
            raise Problem(410, "The repaired copy no longer matches its checksum, so Sagit will not hand it over.")
        self.start(200, "application/zip", Content_Disposition=f'attachment; filename="{re.sub(r"[^A-Za-z0-9._-]", "-", Path(done["file"]).stem)}.zip"')
        if self.command == "HEAD":
            return
        with zipfile.ZipFile(self.wfile, "w", zipfile.ZIP_STORED) as z:
            for name in [done["file"], *done["media"]]:
                z.write(files / name, name)

    # --- actions
    def body(self):
        """The small JSON body of a request that came from Sagit's own page."""
        if self.headers.get("X-Sagit") != "1" or self.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin":
            raise Problem(403, "This request did not come from Sagit's own page.")
        length = self.headers.get("Content-Length", "0")
        if not length.isdigit() or int(length) > 10_000:
            raise Problem(413, "That request is too large.")
        try:
            data = json.loads(self.rfile.read(int(length)) or b"{}")
            assert isinstance(data, dict)
        except (ValueError, AssertionError):
            raise Problem(400, "Sagit could not read that request.") from None
        return data

    def post(self, url):
        data = self.body()
        ws, parts = self.ws, url.path.strip("/").split("/")[1:]
        if parts == ["setup"]:
            return self.choose(data)
        if parts == ["versions"]:
            return self.job("add-version", self.text(data, "path"))
        if parts == ["check"]:
            return self.job("check")
        if parts == ["watch"]:
            settings = self.found(ws.read("settings.json"))
            settings["watching"] = data.get("on") is True
            ws.write("settings.json", settings)
            if shutil.which("sprite-env"):         # a paused schedule doesn't wake the Sprite at all
                subprocess.run(["sprite-env", "automation", "resume" if settings["watching"] else "pause", "sagit-look"], timeout=20, capture_output=True)
            Handler.plan = 0, None
            return self.send_json(self.state())
        if len(parts) == 3 and parts[0] == "checks" and parts[2] in ("approve", "keep"):
            return self.decide(parts[1], parts[2], data.get("shots"))
        if len(parts) == 3 and parts[0] == "checks" and parts[2] == "export":
            return self.sort(parts[1], self.text(data, "clip"), data.get("choice"))
        raise FileNotFoundError

    @staticmethod
    def text(data, key):
        v = data.get(key)
        if not isinstance(v, str) or not 0 < len(v) <= 300:
            raise Problem(400, "Something is missing from that request.")
        return v

    def choose(self, data):
        folder, name, project, approved = (self.text(data, k) for k in ("folder", "name", "project", "approved"))
        if not re.fullmatch(r"[1-9]\d{0,19}", folder):
            raise Problem(400, "Choose a folder inside your Box account. Sagit never watches the whole account.")
        if not project.endswith(".kdenlive") or not approved.lower().endswith(engine.VIDEO):
            raise Problem(400, "Choose a Kdenlive project and a video.")
        if self.busy():
            raise Problem(409, "Sagit is working. Wait until it has finished.")
        self.ws.write("settings.json", {"folder": {"id": folder, "name": name}, "project": engine.safe_path(project, None), "watching": False})
        if [v["path"] for v in self.ws.versions()[-1:]] == [approved]:          # back to a project Sagit already knows
            return self.send_json({"started": False})
        self.job("add-version", engine.safe_path(approved, None))

    def decide(self, check_id, choice, shots):
        ws = self.ws
        report = self.found(ws.report(check_id))
        if check_id != ws.checks()[0]:
            raise Problem(409, "There is a newer check. Use its result instead.")
        states = {s["n"]: s for s in report["shots"]}
        if not isinstance(shots, list) or not shots or any(type(n) is not int or n not in states for n in shots):
            raise Problem(400, "Choose a shot first.")
        if self.busy():
            raise Problem(409, "Sagit is working. Wait until it has finished.")
        if choice == "approve" and report.get("tries", 0) >= 3:
            raise Problem(409, "This repair has already been tried three times. Run a new check.")
        if choice == "approve":
            if report["result"] != "repair" or any(states[n]["state"] != "repair" for n in shots):
                raise Problem(409, "This shot can't be repaired.")
            report["tries"] = report.get("tries", 0) + 1
            report["approval"] = {"shots": sorted(set(shots)), "at": now()}        # the worker refuses to write anything without this record
            ws.save_report(report)
            return self.job("repair", check_id)
        kept, seen = ws.read("kept.json", []), (ws.seen() or {"files": {}})["files"]
        for n in set(shots):
            s = states[n]
            if s["state"] not in ("repair", "unresolved"):
                raise Problem(409, "This shot has no difference to keep.")
            s["state"] = "kept"
            kept.append([report["version"]["id"], s["at"], s["start"], s["length"], s["clip"], seen.get(s["clip"])])
        left = {s["state"] for s in report["shots"]}
        if report["result"] in ("repair", "unresolved"):
            report["result"] = "repair" if "repair" in left else "unresolved" if "unresolved" in left else "clean"
        ws.write("kept.json", kept)
        ws.save_report(report)
        self.send_json(self.state())

    def sort(self, check_id, clip, choice):
        """The editor says whether a video is a finished export or footage. Remembered for that exact file and used from the next check on."""
        rows = [s["search"]["exports"][clip] for s in self.found(self.ws.report(check_id))["shots"] if clip in ((s.get("search") or {}).get("exports") or {})]
        if not rows or choice not in ("export", "footage"):
            raise Problem(400, "Choose a clip from this check, and say whether it is an export or footage.")
        self.ws.write("exports.json", {**self.ws.read("exports.json", {}), rows[0]["sha256"]: choice})
        self.send_json(self.state())

    def job(self, *args):
        with Handler.starting:
            if self.busy():
                raise Problem(409, "Sagit is already working. Wait until it has finished.")
            worker.Status(self.ws, args[0])
            with open(self.ws.folder / "worker.log", "ab") as log:
                Handler.child = subprocess.Popen([sys.executable, str(HERE / "worker.py"), str(self.ws.folder), *args], stdin=subprocess.DEVNULL,
                                                 stdout=log, stderr=log, start_new_session=True)
        self.send_json({"started": True}, 202)


def main():
    os.umask(0o077)
    Handler.ws = Workspace(sys.argv[1])
    server = Server(("127.0.0.1", int(sys.argv[2]) if len(sys.argv) > 2 else 8080), Handler)
    print("Sagit is ready on port", server.server_port, flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
