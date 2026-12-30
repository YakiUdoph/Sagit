"""One editor's workspace on the Sprite's disk: settings, approved versions, checks and what the worker is doing now."""
import contextlib
import datetime
import json
import os
import re
import shutil
from pathlib import Path

try:
    import fcntl
except ImportError:            # Windows, for development only
    fcntl = None


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Workspace:
    def __init__(self, folder):
        self.folder = Path(folder)
        (self.folder / "checks").mkdir(parents=True, exist_ok=True)
        (self.folder / "versions").mkdir(exist_ok=True)

    def read(self, name, default=None):
        try:
            return json.loads((self.folder / name).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return default

    def write(self, name, data):
        """Replace a file in one step, so a reader never sees half of it."""
        target = self.folder / name
        temp = target.with_name(f"{target.name}.{os.getpid()}.tmp")
        temp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        os.replace(temp, target)

    def job(self):
        """Which project is being watched. Approved versions and checks belong to one project."""
        s = self.read("settings.json")
        return s and f"{s['folder']['id']}/{s['project']}"

    # --- approved versions: added, never changed
    def versions(self):
        return [v for v in self.read("versions.json", []) if v["job"] == self.job()]

    def version_file(self, version):
        return self.folder / "versions" / f"{int(version['id'])}.mp4"

    def add_version(self, source, path, sha256):
        rows = self.read("versions.json", [])
        row = {"id": len(rows) + 1, "n": len(self.versions()) + 1, "job": self.job(), "path": path, "sha256": sha256, "added": now()}
        if self.version_file(row).exists():
            raise FileExistsError(row["id"])
        shutil.move(source, self.version_file(row))
        self.write("versions.json", [*rows, row])
        return row

    def known_videos(self):
        """What Sagit knows for certain about a video, by SHA-256: an approved version of any project, or what the editor said it is."""
        return {**{v["sha256"]: "approved" for v in self.read("versions.json", [])}, **self.read("exports.json", {})}

    # --- what Sagit saw in the folder, and when
    def seen(self):
        """The folder as Sagit last saw it. None if it has not looked at this project yet."""
        return self.this_job("seen.json")

    def look(self):
        """The last scheduled look at this project."""
        return self.this_job("look.json")

    def looks(self):
        """The latest scheduled looks at this project, oldest first, for the page."""
        rows, last, job = self.read("looks.json", []), self.look(), self.job()
        return [r for r in (rows or [last]) if r and r["job"] == job]

    def save_look(self, look):
        self.write("look.json", look)
        self.write("looks.json", [*(r for r in self.read("looks.json", []) if r["at"] != look["at"]), look][-48:])

    def this_job(self, name):
        data = self.read(name)
        return data if data and data.get("job", self.job()) == self.job() else None

    # --- checks
    def check_folder(self, check_id):
        if not re.fullmatch(r"\d{8}-\d{6}", check_id or ""):
            raise FileNotFoundError(check_id)
        return self.folder / "checks" / check_id

    def report(self, check_id):
        return self.read(self.check_folder(check_id).relative_to(self.folder) / "report.json")

    def save_report(self, report):
        self.write(self.check_folder(report["id"]).relative_to(self.folder) / "report.json", report)

    def checks(self):
        return sorted((p.name for p in (self.folder / "checks").iterdir() if (p / "report.json").exists()), reverse=True)

    def reports(self):
        """Checks of this project, newest first."""
        job = self.job()
        return [r for r in map(self.report, self.checks()) if r["job"] == job]

    # --- one job at a time
    @contextlib.contextmanager
    def lock(self):
        """Yields False if another job is running."""
        with open(self.folder / "lock", "w") as f:
            if fcntl:
                try:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    yield False
                    return
            yield True

    def busy(self):
        with self.lock() as free:
            return not free
