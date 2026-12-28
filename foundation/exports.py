"""Exports with real footage: the right clip exists only under a name that looks like a finished export.

Usage: python exports.py TEST_FOLDER WORK_FOLDER
"""
import os
import shutil
import sys
from pathlib import Path

import paths  # noqa: F401
import engine

root, work = Path(sys.argv[1]), Path(sys.argv[2])
good, case, approved = root / "cases/garden-swapped", work / "case", root / "approved/garden-approved.mp4"
RIGHT = "garden-final.mp4"
work.mkdir()
for f in good.rglob("*"):
    rel = f.relative_to(good).as_posix()
    if f.is_file():
        target = case / (RIGHT if rel == "card1/VID_0002.mp4" else rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        os.link(f, target)
shutil.copyfile(root / "approved/notebook-approved.mp4", case / "notebook.mp4")
right, other, ok = engine.sha256(case / RIGHT), engine.sha256(case / "notebook.mp4"), True
# what Sagit knows -> (matched clip, clips it asks about)
for name, known, match, ask in (("nothing known", {}, None, [RIGHT]), ("editor: footage", {right: "footage"}, RIGHT, []),
                                ("editor: export", {right: "export"}, None, []), ("another project's approved video", {other: "approved"}, None, [RIGHT])):
    job = engine.Job(engine.LocalStore(case), "garden-swapped.kdenlive", approved, work / "job", known=known)
    r = job.search(job.check()[0])
    fine = (r["match"], r["ask"]) == (match, ask) and ("notebook.mp4" in r["unusable"]) == (other in known)
    ok = ok and fine
    print("PASS" if fine else "FAIL", "|", name, "|", r["match"], "|", r["why"], "|", r["unusable"], flush=True)
    shutil.rmtree(work / "job")
sys.exit(not ok)
