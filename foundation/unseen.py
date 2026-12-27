"""The unseen test on Set B. Written before looking at the clips; run once.

Rule, the same for every clip: clip i is the approved shot, clip i+1 is the wrong clip with its name, clips i+2 and
i+3 are the other shots, and clip i+4 is unused. Every shot starts at frame 30 and lasts 90 frames.

Usage: python unseen.py make SET_FOLDER TEST_FOLDER | approve TEST_FOLDER | run TEST_FOLDER RESULTS
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import sagit
from make_projects import frame_count, make_project
from planner import FixedOrder, Gemini

N, START, LENGTH = 5, 30, 90
GOOD, BAD = "card1/VID_0001.mp4", "card2/VID_0001.mp4"
QUALITY = {"normal": ("540:960", "medium", "30"), "rough": ("360:640", "veryfast", "36")}


def make(source, root):
    for i in range(N):
        folder = root / f"set{i + 1}"
        paths = [GOOD, BAD, "card1/VID_0002.mp4", "card1/VID_0003.mp4", "card2/VID_0009.mp4"]
        frames = {}
        for k, rel in enumerate(paths):
            (folder / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / f"B{(i + k) % N + 1}.mp4", folder / rel)
            frames[rel] = frame_count(folder / rel)
        for name, middle in (("right", GOOD), ("swapped", BAD)):
            make_project(folder, name, [[paths[2], START, LENGTH], [middle, START, LENGTH], [paths[3], START, LENGTH]], frames)


def approve(root):
    """The client's copy: the right project rendered by Kdenlive, then compressed."""
    for i in range(N):
        folder, full = root / f"set{i + 1}", root / f"set{i + 1}-render.mp4"
        subprocess.run([*sagit.KDENLIVE.split("|"), "--render", str(folder / "right.kdenlive"), str(full)], check=True, timeout=300,
                       env={**__import__("os").environ, "QT_QPA_PLATFORM": "offscreen"}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        assert frame_count(full) == 3 * LENGTH
        for q, (size, preset, crf) in QUALITY.items():
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-nostdin", "-i", str(full), "-an", "-vf", f"scale={size}", "-c:v", "libx264",
                            "-preset", preset, "-crf", crf, "-pix_fmt", "yuv420p", str(root / f"set{i + 1}-{q}.mp4")], check=True)


def run(root, results):
    results.mkdir(parents=True)        # refuses to run twice into the same place
    rows = []
    for i in range(N):
        for q in QUALITY:
            for case in ("right", "swapped", "swapped-original-missing"):
                if case == "swapped-original-missing" and q == "rough":
                    continue
                folder = root / f"set{i + 1}"
                if case == "swapped-original-missing":
                    folder = shutil.copytree(folder, results / "missing")
                    (folder / GOOD).unlink()
                name = f"B{i + 1}-{case}-{q}"
                r = sagit.run(sagit.LocalStore(folder), ("right" if case == "right" else "swapped") + ".kdenlive", root / f"set{i + 1}-{q}.mp4",
                              results / "job", Gemini() if q == "normal" and case != "right" else FixedOrder(), True, lambda *a: None)
                shutil.rmtree(results / "job")
                shutil.rmtree(results / "missing", ignore_errors=True)
                found = [s["match"] for s in r.get("searches", [])]
                expect = {"right": ([], [], "No visible differences found."),
                          "swapped": ([2], [GOOD], "Repaired copy saved and checked again."),
                          "swapped-original-missing": ([2], [None], "Difference found. We couldn't find a reliable match.")}[case]
                ok = (r.get("changed"), found, r["result"]) == expect and r["originals_unchanged"]
                wrong = any(m not in (None, GOOD) for m in found) or case == "swapped-original-missing" and any(found)
                rows.append({"case": name, "pass": ok, "accepted_a_wrong_clip": wrong})
                (results / f"{name}.json").write_text(json.dumps(r, indent=1))
                tested = {k: v["ssim"] for s in r.get("searches", []) for k, v in s["tested"].items()}
                print("PASS" if ok else "FAIL", name, "|", r["result"], "| shots", [s["ssim"] for s in r.get("shots", [])], "| tested", tested,
                      "|", [(s["planner_steps"], s["note"]) for s in r.get("searches", [])], flush=True)
    (results / "summary.json").write_text(json.dumps(rows, indent=1))
    print(f"\n{sum(r['pass'] for r in rows)} of {len(rows)} as expected; wrong clip accepted in {sum(r['accepted_a_wrong_clip'] for r in rows)}")


if __name__ == "__main__":
    {"make": make, "approve": approve, "run": run}[sys.argv[1]](*map(Path, sys.argv[2:]))
