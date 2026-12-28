"""One scheduled look at the Box folder: record what changed since the last look, then exit so the Sprite can sleep."""
import datetime
import json
from pathlib import Path

import paths  # noqa: F401
from box import BoxStore
from project import ProjectError

STATE, LOG = Path.home() / "watch-state.json", Path.home() / "watch.log"
store, now = BoxStore(), {}


def walk(rel=""):
    for e in store.list(rel):
        path = f"{rel}/{e['name']}" if rel else e["name"]
        if e["folder"]:
            walk(path)
        else:
            now[path] = store.sha1[path]


try:
    walk()
    old = json.loads(STATE.read_text()) if STATE.exists() else now
    changed = sorted(k for k in old.keys() | now.keys() if old.get(k) != now.get(k))
    STATE.write_text(json.dumps(now))
    line = f"{len(now)} files, changed: {changed or 'nothing'}"
except ProjectError as e:
    line = str(e)
with LOG.open("a") as f:
    f.write(f"{datetime.datetime.now(datetime.timezone.utc):%F %T} UTC {line}\n")
