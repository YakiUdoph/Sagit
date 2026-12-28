"""The whole loop on real Box files, read through the connector. Usage: python run_box.py OUT PROJECT APPROVED [fixed]"""
import json
import shutil
import sys
import tempfile
from pathlib import Path

import paths  # noqa: F401
import engine
from box import BoxStore
from planner import Gemini

out, project, approved, fixed = Path(sys.argv[1]), sys.argv[2], sys.argv[3], "fixed" in sys.argv


def snapshot(store, rel=""):
    rows = {}
    for e in store.list(rel):
        path = f"{rel}/{e['name']}" if rel else e["name"]
        rows.update(snapshot(store, path) if e["folder"] else {path: store.sha1[path]})
    return rows


try:
    before = snapshot(BoxStore())
except engine.ProjectError as e:
    sys.exit(f"{e.code}: {e}")
with tempfile.TemporaryDirectory(dir=Path.home()) as tmp:
    video = Path(tmp) / "approved.mp4"
    BoxStore().fetch(approved, video)
    for approve in (False, True):       # first without approval: nothing may be written
        p, store = None if fixed else Gemini(), BoxStore()
        r = engine.run(store, project, video, Path(tmp) / f"job{approve}", p, approve, approved_path=approved)
        written = [f.name for f in (Path(tmp) / f"job{approve}/files").glob("*-repaired*")]
        print(f"{project} | approved by editor: {approve} | {r['result']} | changed {r.get('changed')} | "
              f"{[(s['match'], s['why'], s['note']) for s in r.get('searches', [])]} | requests {p.requests if p else 0} | "
              f"Box calls {store.calls} | repaired copy: {written or 'none'} | originals unchanged: {r.get('originals_unchanged')} | {r.get('seconds')}")
        if not r.get("changed"):
            break
    out.mkdir(parents=True, exist_ok=True)
    (out / f"box-{Path(project).stem}.json").write_text(json.dumps(r, indent=1))
print("Box files unchanged:", snapshot(BoxStore()) == before)
