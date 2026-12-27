"""Does the AI model find the right clip in fewer renders than a fixed order, in a folder of 40 clips?

The pictures and scores are real: 40 different pieces cut from sets A and B, scored by the fixed comparer against a
compressed copy. Names, dates, folders and lengths are made up by the rules below, because our footage has none.
A score is measured once and looked up afterwards, so "renders" means clips the search asked to test.

Usage: python bigfolder.py scores SET_A SET_B OUT.json    |    python bigfolder.py run SCORES.json OUT.json SEED [SEED...]
"""
import json
import random
import subprocess
import sys
import tempfile
import time
from pathlib import Path, PurePosixPath
from unittest import mock

import sagit
from planner import FixedOrder, Gemini, RankedOrder

PIECE, SHOT = 60, 50
STORIES = {
    "same name": "The right clip has the same name on another card. Two unrelated clips share that name too.",
    "renamed copy": "The right clip was renamed, for example with a suffix, and put in another folder.",
    "new name": "The right clip has a completely different name, but was filmed on the same day as the rest of the edit.",
    "no clue": "Nothing about the right clip's name or date helps.",
}


def scores(a, b, out):
    from compare import read_frames, score
    pieces = {}
    for f in [*sorted(Path(a).glob("A?.mp4")), *sorted(Path(b).glob("B?.mp4"))]:
        v = read_frames(f)
        for i in range(0, len(v) - PIECE + 1, PIECE):
            pieces[f"{f.stem}-{i // PIECE}"] = (f, i, v[i:i + PIECE])
    keep = random.Random(0).sample(sorted(pieces), 40)
    table = {}
    with tempfile.TemporaryDirectory() as tmp:
        for t in keep:
            f, i, v = pieces[t]
            c = Path(tmp) / "c.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(f), "-vf", f"trim=start_frame={i}:end_frame={i + PIECE},setpts=PTS-STARTPTS,"
                            "scale=540:960", "-an", "-c:v", "libx264", "-crf", "30", "-pix_fmt", "yuv420p", str(c)], check=True)
            approved = read_frames(c)[5:5 + SHOT]
            table[t] = {k: score(approved, pieces[k][2][5:5 + SHOT]) for k in keep}
    Path(out).write_text(json.dumps(table))
    right = [table[k][k]["ssim"] for k in keep]
    wrong = [table[a][b]["ssim"] for a in keep for b in keep if a != b]
    print(len(keep), "pieces; right clip lowest", min(right), "; wrong clip highest", max(wrong))


def scenario(story, seed, pieces):
    """40 files in six folders over four filming days. Returns {path: details}, the wrong path and the right path."""
    r = random.Random(f"{story}-{seed}")
    order = r.sample(pieces, len(pieces))
    folders = ["card1", "card2", "card3", "phone", "selects", "archive"]
    day = {f: r.randint(0, 3) * 7 for f in folders}
    files, number = {}, {f: r.randint(1, 40) for f in folders}

    def add(piece, folder, name, date, frames=None):
        files[f"{folder}/{name}"] = {"piece": piece, "date": date, "frames": frames or r.randint(60, 600), "size": r.randint(3, 60) * 10 ** 6}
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
    def __init__(self, files):
        self.files = files

    def list(self, rel=""):
        rel = "" if rel == "." else rel
        if not rel:
            return [{"name": f, "folder": True, "size": 0} for f in sorted({p.split("/")[0] for p in self.files})]
        return [{"name": p.split("/")[1], "folder": False, "size": d["size"], "date": d["date"], "frames": d["frames"]}
                for p, d in sorted(self.files.items()) if p.startswith(rel + "/")]

    def fetch(self, rel, target):
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(rel)


def search(files, wrong, others, planner, table, target):
    order = []
    with tempfile.TemporaryDirectory() as tmp:
        job = sagit.Job.__new__(sagit.Job)
        job.store, job.name, job.folder, job.planner, job.approved_path = Store(files), "garden-final.kdenlive", Path(tmp), planner, None
        job.log, job.sums, job.seconds, job.scores = (lambda *a: None), {}, {}, [table[target][files[wrong]["piece"]]]
        clips = {str(i): {"path": p, "proxy": None} for i, p in enumerate([wrong, *others])}
        job.project = mock.Mock(shots=[{"at": 0, "start": 5, "length": SHOT, "clip": "0"}], clips=clips)
        job.approved_frames = [None] * SHOT

        def path(p):
            return PurePosixPath(*Path(p).relative_to(Path(tmp) / "files").parts).as_posix()

        def render_clip(p, *a):
            order.append(path(p))
            return files[path(p)]["piece"]
        with mock.patch.object(sagit, "probe", lambda p: {"frames": files[path(p)]["frames"]}), \
                mock.patch.object(sagit, "render_clip", render_clip), mock.patch.object(sagit, "score", lambda a, piece: table[target][piece]):
            return job.search(0), order


def run(table_file, out, *seeds):
    table, rows = json.loads(Path(table_file).read_text()), []
    for story in STORIES:
        for seed in seeds:
            files, wrong, right, others = scenario(story, seed, sorted(table))
            for name, planner in (("fixed", FixedOrder()), ("ranked", RankedOrder()), ("model", Gemini())):
                if name == "model":
                    time.sleep(12)       # stay far below the per-minute limit
                r, order = search(files, wrong, others, planner, table, files[right]["piece"])
                rows.append({"story": story, "seed": seed, "search": name, "found": r["match"] == right, "wrong_match": r["match"] not in (None, right),
                             "renders_to_right_clip": order.index(right) + 1 if right in order else None, "renders": len(order),
                             "requests": getattr(planner, "requests", 0), "note": r["note"], "why": r["why"]})
                x = rows[-1]
                print(f"{story:13} seed {seed} {name:7} found {str(x['found']):5} right clip at render {x['renders_to_right_clip']} of {x['renders']}, "
                      f"requests {x['requests']}{' | ' + r['note'][:75] if r['note'] else ''}", flush=True)
    Path(out).write_text(json.dumps(rows, indent=1))
    print()
    for story in [*STORIES, "all"]:
        for name in ("fixed", "ranked", "model"):
            s = [x for x in rows if x["search"] == name and story in (x["story"], "all")]
            print(f"{story:13} {name:7} found {sum(x['found'] for x in s)}/{len(s)}  average renders {sum(x['renders'] for x in s) / len(s):.1f}  "
                  f"wrong matches {sum(x['wrong_match'] for x in s)}  requests {sum(x['requests'] for x in s)}")


if __name__ == "__main__":
    {"scores": scores, "run": run}[sys.argv[1]](*sys.argv[2:])
