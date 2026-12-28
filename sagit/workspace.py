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

    # --- approved versions: added, never changed
    def versions(self):
        return self.read("versions.json", [])

    def version_file(self, n):
        return self.folder / "versions" / f"{int(n)}.mp4"

    def add_version(self, source, path, sha256):
        rows = self.versions()
        n = len(rows) + 1
        if self.version_file(n).exists():
            raise FileExistsError(n)
        shutil.move(source, self.version_file(n))
        rows.append({"n": n, "path": path, "sha256": sha256, "added": now()})
        self.write("versions.json", rows)
        return rows[-1]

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
