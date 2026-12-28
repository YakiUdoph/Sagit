"""Prepare the public demo's Box folder from the four approved clips (A2 to A5) and nothing else.

Usage: python make_demo.py projects SET_A WORK      write the approved and the swapped project (Kdenlive then opens and saves both)
       python make_demo.py folder WORK UPLOAD       render the approved video, fill the upload folder and write demo/files.json
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "foundation"))
from make_projects import frame_count, make_project  # noqa: E402

NAME = "glass-and-notebook"
# file in the folder -> (approved clip, first frame to keep; None keeps the whole file)
CLIPS = {
    "day1/VID_0002.mp4": ("A2", None), "day1/VID_0003.mp4": ("A3", None), "day2/VID_0002.mp4": ("A4", None), "day2/VID_0004.mp4": ("A5", None),
    "day1/VID_0005.mp4": ("A2", 180), "day1/VID_0006.mp4": ("A3", 100), "day2/VID_0007.mp4": ("A4", 40), "day2/VID_0008.mp4": ("A5", 40),
}
RIGHT, WRONG = "day1/VID_0002.mp4", "day2/VID_0002.mp4"
EDIT = [["day1/VID_0003.mp4", 30, 90], [RIGHT, 60, 120], ["day2/VID_0004.mp4", 45, 90]]


def projects(set_a, work):
    work = Path(work)
    for rel, (clip, cut) in CLIPS.items():
        out = work / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        source = Path(set_a) / f"{clip}.mp4"
        if cut is None:
            shutil.copyfile(source, out)
        else:
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(source), "-vf", f"trim=start_frame={cut},setpts=PTS-STARTPTS", "-an",
                            "-map_metadata", "-1", "-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p", str(out)], check=True)
    frames = {rel: frame_count(work / rel) for rel in CLIPS}
    make_project(work, NAME + "-approved", EDIT, frames)
    make_project(work, NAME, [[WRONG if c == RIGHT else c, a, n] for c, a, n in EDIT], frames)


def folder(work, upload):
    work, upload = Path(work), Path(upload)
    full = work / "approved-full.mp4"
    subprocess.run([*os.environ["SAGIT_KDENLIVE"].split("|"), "--render", str(work / f"{NAME}-approved.kdenlive"), str(full)], check=True, timeout=300)
    assert frame_count(full) == sum(s[2] for s in EDIT)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(full), "-an", "-map_metadata", "-1", "-c:v", "libx264", "-crf", "26", "-s", "720x1280",
                    "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(work / f"{NAME}-approved.mp4")], check=True)
    rows = {}
    for rel in [*CLIPS, f"{NAME}.kdenlive", f"{NAME}-approved.mp4"]:
        data = (work / rel).read_bytes()
        (upload / rel).parent.mkdir(parents=True, exist_ok=True)
        (upload / rel).write_bytes(data)
        rows[rel] = {"size": len(data), "sha1": hashlib.sha1(data).hexdigest(), "sha256": hashlib.sha256(data).hexdigest()}
    found = {p.relative_to(upload).as_posix() for p in upload.rglob("*") if p.is_file()}
    assert found == set(rows), found ^ set(rows)
    (HERE / "files.json").write_text(json.dumps({"project": f"{NAME}.kdenlive", "approved": f"{NAME}-approved.mp4", "files": rows}, indent=1) + "\n")


if __name__ == "__main__":
    {"projects": projects, "folder": folder}[sys.argv[1]](*sys.argv[2:])
