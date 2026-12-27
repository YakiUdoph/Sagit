"""Make the test cases from the approved projects.

Usage: python make_cases.py raw TEST_FOLDER     write the swapped projects (then re-save them in Kdenlive)
       python make_cases.py cases TEST_FOLDER   build one folder per case from the re-saved projects
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

from make_projects import make_project

SWAPS = {  # project -> (edit, correct clip, wrong clip with the same name)
    "garden-swapped": ("garden", "card1/VID_0002.mp4", "card2/VID_0002.mp4"),
    "garden-lookalike": ("garden", "card1/VID_0006.mp4", "card2/VID_0006.mp4"),
    "garden-retake": ("garden", "card1/VID_0001.mp4", "card2/VID_0001.mp4"),
    "notebook-swapped": ("notebook", "card2/VID_0002.mp4", "card1/VID_0002.mp4"),
}


def encode(src, dst, *extra):
    dst.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-nostdin", "-i", str(src), "-an", "-c:v", "libx264", *extra,
                    "-pix_fmt", "yuv420p", str(dst)], check=True)


def raw(root):
    full = root / "full"
    shutil.copytree(root / "approved-state", full)
    layout = json.loads((full / "layout.json").read_text())
    for name, (edit, good, bad) in SWAPS.items():
        shots = [[bad if c == good else c, a, n] for c, a, n in layout["edits"][edit]]
        make_project(full, name, shots, layout["frames"])
    proxy = "proxy/VID_0002.mkv"
    encode(full / "card1/VID_0002.mp4", full / proxy, "-vf", "scale=360:-2", "-crf", "28")
    make_project(full, "garden-proxy", layout["edits"]["garden"], layout["frames"], {"card1/VID_0002.mp4": proxy})


def cases(root):
    full, out = root / "full", root / "cases"

    def case(name, project, remove=()):
        shutil.copytree(full, out / name, ignore=lambda d, names: [n for n in names if n.endswith(".kdenlive") and n != project + ".kdenlive"
                                                                  or n in ("layout.json", "proxy") and project != "garden-proxy"])
        for r in remove:
            (out / name / r).unlink()
        return out / name

    case("unchanged", "garden")
    for name in SWAPS:
        case(name, name)
        case(name + "-original-missing", name, [SWAPS[name][1]])
    tie = case("true-tie", "garden-swapped", ["card1/VID_0002.mp4"])
    encode(full / "card1/VID_0002.mp4", tie / "card3/VID_0101.mp4", "-crf", "20", "-preset", "fast")
    encode(full / "card1/VID_0002.mp4", tie / "card3/VID_0102.mp4", "-crf", "24", "-preset", "medium")
    replaced = case("source-replaced", "garden-proxy")
    (replaced / "backup").mkdir()
    shutil.move(replaced / "card1/VID_0002.mp4", replaced / "backup/VID_0002.mp4")
    shutil.copyfile(full / "card2/VID_0002.mp4", replaced / "card1/VID_0002.mp4")


{"raw": raw, "cases": cases}[sys.argv[1]](Path(sys.argv[2]))
