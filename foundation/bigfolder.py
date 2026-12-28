"""Can Sagit find the right clip in a folder of 40, how long does it take, and does it ever pick a wrong one?

The pictures are real: 40 different two-second pieces cut from sets A and B. Quick looks and full renders run on the real files.
Names, dates and folders are made up by the rules below, because our footage has none that are useful.

The first version of this test (December 27, 2026, in git history) looked scores up in a table and tested one clip at a time.
The scenarios are unchanged, so seeds 1 to 5 with the pieces from offset 0 are the same 20 searches.

Usage: python bigfolder.py pieces SET_A SET_B FOLDER OFFSET
       python bigfolder.py run FOLDER OUT.json SEED [SEED...]
"""
import json
import random
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

import paths  # noqa: F401
import engine
from compare import read_frames
from planner import Gemini, ranked

PIECE, SHOT = 60, 50
STORIES = {
    "same name": "The right clip has the same name on another card. Two unrelated clips share that name too.",
    "renamed copy": "The right clip was renamed, for example with a suffix, and put in another folder.",
    "new name": "The right clip has a completely different name, but was filmed on the same day as the rest of the edit.",
    "no clue": "Nothing about the right clip's name or date helps.",
}


def pieces(a, b, folder, offset):
    """Cut the pieces: source/ holds full-size copies, approved/ holds the small, compressed "approved video" of each."""
    found = {}
    for f in [*sorted(Path(a).glob("A?.mp4")), *sorted(Path(b).glob("B?.mp4"))]:
        for i in range(int(offset), engine.probe(f)["frames"] - PIECE + 1, PIECE):
            found[f"{f.stem}-{i // PIECE}"] = (f, i)
    for name in random.Random(0).sample(sorted(found), 40):
        f, i = found[name]
        for kind, extra in (("source", ["-crf", "18"]), ("approved", ["-crf", "30", "-s", "540x960"])):
            out = Path(folder) / kind / f"{name}.mp4"
            out.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(f), "-vf", f"trim=start_frame={i}:end_frame={i + PIECE},setpts=PTS-STARTPTS",
                            "-an", "-c:v", "libx264", *extra, "-pix_fmt", "yuv420p", str(out)], check=True)


def scenario(story, seed, pieces):
    """40 files in six folders over four filming days. Returns {path: details}, the wrong path and the right path."""
    r = random.Random(f"{story}-{seed}")
    order = r.sample(pieces, len(pieces))
    folders = ["card1", "card2", "card3", "phone", "selects", "archive"]
    day = {f: r.randint(0, 3) * 7 for f in folders}
    files, number = {}, {f: r.randint(1, 40) for f in folders}

    def add(piece, folder, name, date, frames=None):
        files[f"{folder}/{name}"] = {"piece": piece, "date": date, "length": frames or r.randint(60, 600), "size": r.randint(3, 60) * 10 ** 6}
        return f"{folder}/{name}"

    n, edit_day = r.randint(41, 99), 7 * r.randint(0, 3)
    wrong = add(order[0], "card2", f"VID_{n:04d}.mp4", r.choice([0, 7, 14, 21]))
    where = r.choice(["card1", "card3", "archive"])
    if story == "same name":
        right = add(order[1], where, f"VID_{n:04d}.mp4", edit_day)
        for f in [f for f in ("card1", "card3", "archive", "selects") if f != where][:2]:
            add(order[len(files)], f, f"VID_{n:04d}.mp4", r.choice([0, 7, 14, 21]))
    elif story == "renamed copy":
        right = add(order[1], r.choice(["selects", "archive"]), f"VID_{n:04d}{r.choice([' (1)', '_v2', '-copy', '_client'])}.mp4", edit_day)
    elif story == "new name":
        right = add(order[1], r.choice(["phone", "archive"]), f"2026{r.randint(1001, 1230)}_{r.randint(100000, 235959)}.mp4", edit_day)
    else:
        right = add(order[1], r.choice(folders), f"clip{r.randint(100, 999)}.mp4", (edit_day + 7 * r.randint(1, 3)) % 28)
    others = [add(order[len(files)], "card1", f"VID_{100 + i:04d}.mp4", edit_day) for i in range(3)]      # the edit's other clips
    while len(files) < 40:
        f = r.choice(folders)
        number[f] += 1
        name = f"VID_{200 + number[f]:04d}.mp4" if f.startswith("card") else f"2026{r.randint(1001, 1230)}_{r.randint(100000, 235959)}.mp4"
        if f"{f}/{name}" not in files:
            add(order[len(files)], f, name, day[f])
    return files, wrong, right, others


class Store:
    def __init__(self, files, folder):
        self.files, self.folder = files, folder

    def list(self, rel=""):
        if not rel:
            return [{"name": f, "folder": True, "size": 0} for f in sorted({p.split("/")[0] for p in self.files})]
        return [{"name": p.split("/")[1], "folder": False, "size": d["size"], "date": d["date"]}
                for p, d in sorted(self.files.items()) if p.startswith(rel + "/")]

    def fetch(self, rel, target):
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self.folder / "source" / f"{self.files[rel]['piece']}.mp4", target)


def search(files, wrong, others, planner, folder, piece):
    with tempfile.TemporaryDirectory(dir=Path.home()) as tmp:
        job = engine.Job.__new__(engine.Job)
        job.store, job.name, job.folder, job.planner, job.approved_path = Store(files, folder), "garden-final.kdenlive", Path(tmp), planner, None
        job.tell, job.sums, job.seconds, job.known = (lambda what, **facts: None), {}, {}, {}
        clips = {str(i): {"path": p, "proxy": None} for i, p in enumerate([wrong, *others])}
        job.project = mock.Mock(shots=[{"at": 0, "start": 5, "length": SHOT, "clip": "0"}], clips=clips, profile="vertical_hd_30",
                                width=1080, height=1920, fps=30.0)
        job.approved_frames = read_frames(folder / "approved" / f"{piece}.mp4")[5:5 + SHOT]
        rows, paths, *_ = job.candidates(wrong)
        return job.search(0), job.seconds, [paths[c] for c in ranked(rows)[:3]]


def run(folder, out, *seeds):
    folder, rows = Path(folder), json.loads(Path(out).read_text()) if Path(out).exists() else []      # carry on after an interruption
    done = {(x["story"], x["seed"], x["kind"]) for x in rows}
    names = sorted(p.stem for p in (folder / "source").glob("*.mp4"))
    assert len(names) == 40
    for story in STORIES:
        for seed in seeds:
            files, wrong, right, others = scenario(story, seed, names)
            piece = files[right]["piece"]
            for kind in ("ranking", "model", "right clip removed"):
                if (story, seed, kind) in done:
                    continue
                planner = Gemini() if kind == "model" else None
                here = {k: v for k, v in files.items() if kind != "right clip removed" or k != right}
                r, seconds, first = search(here, wrong, others, planner, folder, piece)
                scores = [s["ssim"] for p, s in r["tested"].items() if p != right]
                rows.append({"story": story, "seed": seed, "kind": kind, "found": r["match"] == right, "wrong_match": r["match"] not in (None, right),
                             "right_quick": r["quick"].get(right), "right_full": (r["tested"].get(right) or {}).get("ssim"), "best_wrong_full": max(scores),
                             "best_wrong_quick": max(v for p, v in r["quick"].items() if p != right), "quick_checks": len(r["quick"]),
                             "renders": len(r["tested"]), "not_checked": r["not_checked"], "seconds": r["seconds"], "parts": seconds,
                             "right_in_first_3": right in first, "right_in_model_3": right in r["suggested"] if planner else None,
                             "requests": planner.requests if planner else 0, "note": r["note"], "why": r["why"]})
                x = rows[-1]
                print(f"{story:13} seed {seed:2} {kind:18} match {'right' if x['found'] else 'WRONG' if x['wrong_match'] else 'none':5} | quick checks {x['quick_checks']}, "
                      f"right clip {x['right_quick']}, best wrong {x['best_wrong_quick']} | renders {x['renders']}, right {x['right_full']}, best wrong {x['best_wrong_full']} | "
                      f"{x['seconds']} s | requests {x['requests']}{' | ' + r['note'][:60] if r['note'] else ''}", flush=True)
                Path(out).write_text(json.dumps(rows, indent=1))
    print()
    for kind in ("ranking", "model", "right clip removed"):
        s = [x for x in rows if x["kind"] == kind]
        print(f"{kind:18} right clip found {sum(x['found'] for x in s)}/{len(s)} | wrong matches {sum(x['wrong_match'] for x in s)} | "
              f"renders {sum(x['renders'] for x in s) / len(s):.1f} | seconds {sum(x['seconds'] for x in s) / len(s):.1f} (longest {max(x['seconds'] for x in s)}) | "
              f"requests {sum(x['requests'] for x in s)} | right clip among the first 3: ranking {sum(x['right_in_first_3'] for x in s)}, "
              f"model {sum(bool(x['right_in_model_3']) for x in s)}")


if __name__ == "__main__":
    {"pieces": pieces, "run": run}[sys.argv[1]](*sys.argv[2:])
