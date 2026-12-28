"""Sagit's loop: check, search, decide, repair, check again.

Usage: python engine.py CASE_FOLDER PROJECT.kdenlive APPROVED_VIDEO JOB_FOLDER [--approve] [--model NAME:THINKING]
"""
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath

import numpy as np

from compare import H, W, read_frames, score, ssim
from planner import Gemini, PlannerUnavailable, ranked
from project import Project, ProjectError, read_profiles, safe_path  # noqa: F401

RULES = json.loads((Path(__file__).parent / "thresholds.json").read_text())
# Limits for one search. Reaching any of them ends without a match, never with a guess.
MAX_FOLDERS, MAX_QUICK, MAX_MEGABYTES, QUICK_SECONDS, MAX_CLIPS, MAX_SECONDS = 40, 200, 4000, 300, 8, 600
# The quick look only decides what gets a full render: the best few, and every clip that looks at all close.
BEST, QUICK_NEAR = 3, 0.5
VIDEO = (".mp4", ".mov", ".mkv", ".webm")
EXPORT_WORDS = {"approved", "export", "exported", "final", "render", "rendered"}
KDENLIVE = os.environ.get("SAGIT_KDENLIVE", "kdenlive")
MELT = os.environ.get("SAGIT_MELT", "melt")
PROFILES = os.environ.get("SAGIT_PROFILES", "")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(1 << 20):
            h.update(block)
    return h.hexdigest()


def passes(s):
    return s["ssim"] >= RULES["ssim"] and s["low"] >= RULES["low"] and s["bits"] <= RULES["bits"]


def two(x):
    """Two decimals, rounded down, so a score just below a limit never looks as if it reached it."""
    return f"{math.floor(x * 100 + 1e-6) / 100:.2f}"


def export_hint(path, projects):
    """A sign in the name that a video is a finished export and not footage. Only a hint: the editor decides."""
    stem = PurePosixPath(path).stem
    for word in re.findall(r"[A-Z]?[a-z]+|[A-Z]+", stem):
        if word.lower() in EXPORT_WORDS:
            return f'its name contains "{word}"'
    for project in projects:
        name = PurePosixPath(project).stem
        if len(name) > 2 and re.match(re.escape(name) + r"(?![A-Za-z0-9])", stem, re.IGNORECASE):
            return f"it is named after {PurePosixPath(project).name}"
    return None


def check_video(path):
    """Only real MP4, MOV, MKV or WebM files. A text playlist renamed to .mp4 could make FFmpeg open other files or addresses."""
    with open(path, "rb") as f:
        head = f.read(12)
    if head[4:8] not in (b"ftyp", b"moov", b"mdat", b"free", b"wide", b"skip") and head[:4] != b"\x1a\x45\xdf\xa3":
        raise ProjectError("bad-video", f"{Path(path).name} is not a normal video file, so Sagit did not open it.")


def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries",
                        "stream=width,height,r_frame_rate,nb_read_packets", "-of", "json", str(path)],
                       capture_output=True, text=True, timeout=120)
    streams = json.loads(r.stdout or "{}").get("streams") if r.returncode == 0 else None
    if not streams:
        raise ProjectError("bad-video", "One of the videos cannot be read.")
    s = streams[0]
    a, b = s["r_frame_rate"].split("/")
    return {"width": s["width"], "height": s["height"], "fps": round(int(a) / int(b), 3), "frames": int(s["nb_read_packets"])}


def render(project_file, out, project, timeout=600):
    """Render with Kdenlive itself, hidden. A message box would block it, so there is always a time limit."""
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    try:
        r = subprocess.run([*KDENLIVE.split("|"), "--render", str(project_file), str(out)], env=env, timeout=timeout,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise ProjectError("render-timeout", "Kdenlive did not finish rendering this project in time.") from None
    if r.returncode or not Path(out).is_file():
        raise ProjectError("render-failed", "Kdenlive could not render this project.")
    got = probe(out)
    if (got["width"], got["height"], got["fps"], got["frames"]) != (project.width, project.height, round(project.fps, 3), project.length):
        raise ProjectError("render-mismatch", f"The render came out {got['width']}x{got['height']} at {got['fps']} fps with "
                           f"{got['frames']} frames, not what the project says. Sagit discarded it.")


def render_clip(path, start, length, project, out):
    """Render one clip range with the project's profile, using Kdenlive's engine."""
    r = subprocess.run([*MELT.split("|"), "-profile", project.profile, str(path), f"in={start}", f"out={start + length - 1}",
                        "-consumer", f"avformat:{out}", "vcodec=libx264", "preset=ultrafast", "crf=16", "an=1", "real_time=-4"],
                       timeout=300, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
    if r.returncode or not Path(out).is_file():
        raise ProjectError("render-failed", "A clip could not be rendered.")
    frames = read_frames(out, 0, length, project.fps)
    Path(out).unlink()
    return frames


def quick_look(path, shot, project):
    """Three small grey frames, at the shot's first, middle and last frame in this clip. None if it has no such frames."""
    cmd, graph = ["ffmpeg", "-v", "error", "-nostdin"], ""
    for i, at in enumerate((0, shot["length"] // 2, shot["length"] - 1)):
        cmd += ["-ss", f"{max(0, (shot['start'] + at - 0.5) / project.fps):.4f}", "-i", str(path)]
        graph += (f"[{i}:v:0]trim=end_frame=1,setpts=PTS-STARTPTS,scale={project.width}:{project.height}:force_original_aspect_ratio=decrease,"
                  f"pad={project.width}:{project.height}:-1:-1,setsar=1,scale={W}:{H}:flags=area,format=gray[v{i}];")
    r = subprocess.run([*cmd, "-filter_complex", graph + "[v0][v1][v2]concat=n=3[o]", "-map", "[o]", "-fps_mode", "passthrough",
                        "-f", "rawvideo", "-"], capture_output=True, timeout=120)
    return np.frombuffer(r.stdout, np.uint8).reshape(-1, H, W) if len(r.stdout) == 3 * H * W else None


def why_no_frames(path, shot, project):
    """The quick look got no pictures: does this clip end before the shot does, or can't it be read?"""
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=duration:format=duration", "-of", "json", str(path)],
                       capture_output=True, text=True, timeout=120)
    got = json.loads(r.stdout or "{}") if r.returncode == 0 else {}
    try:
        seconds = float(got["streams"][0].get("duration") or got["format"]["duration"])
    except (KeyError, IndexError, ValueError):
        return "couldn't be read"
    need = (shot["start"] + shot["length"]) / project.fps
    return f"too short for this shot (it ends at {seconds:.1f} s, the shot needs it up to {need:.1f} s)" if seconds < need - 0.5 / project.fps else "couldn't be read"


class LocalStore:
    """Stands in for Box while testing on the PC: same calls, read-only."""

    def __init__(self, folder):
        self.folder = Path(folder)

    def list(self, rel=""):
        return [{"name": p.name, "folder": p.is_dir(), "size": p.stat().st_size} for p in sorted((self.folder / rel).iterdir())]

    def fetch(self, rel, target):
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self.folder / rel, target)


class Job:
    def __init__(self, store, project_name, approved, folder, planner=None, tell=lambda what, **facts: None, approved_path=None, known=None):
        self.approved_path = approved_path       # where the approved video sits in the watched folder, if it is there
        self.known = known or {}                 # SHA-256 of a video -> "approved" (a registered approved version), "export" or "footage" (the editor said so)
        self.store, self.name, self.folder, self.tell = store, project_name, Path(folder), tell
        self.planner = planner
        self.folder.mkdir(parents=True)
        self.sums, self.seconds = {}, {}
        self.fetch(project_name)
        self.approved = self.folder / "approved.mp4"
        shutil.copyfile(approved, self.approved)
        self.sums["(approved video)"] = sha256(self.approved)

    def fetch(self, rel):
        target = self.folder / "files" / rel
        if not target.exists():
            began = time.time()
            self.store.fetch(rel, target)
            if target.suffix.lower() in VIDEO:
                try:
                    check_video(target)
                except ProjectError:
                    target.unlink()
                    raise
            self.sums[rel] = sha256(target)
            self.tell("fetched", name=rel, size=target.stat().st_size, seconds=round(time.time() - began, 1), sha256=self.sums[rel])
        return target

    def timed(self, what, f, *a):
        t = time.time()
        try:
            return f(*a)
        finally:
            self.seconds[what] = round(self.seconds.get(what, 0) + time.time() - t, 1)

    def compare(self, project_file, project):
        """Score every shot of the project's render against the approved video."""
        out = self.folder / (Path(project_file).stem + "-render.mp4")
        out.unlink(missing_ok=True)
        source = project_file
        if any(c["proxy"] for c in project.clips.values()):      # a missing proxy stops Kdenlive, an outdated one hides the problem
            source = Path(project_file).with_name(Path(project_file).stem + "-sagit-render.kdenlive")
            source.unlink(missing_ok=True)
            project.use_sources()
            project.write(source)
        self.tell("rendering", name=Path(project_file).name)
        try:
            self.timed("render", render, source, out, project)
        finally:
            if source != project_file:
                source.unlink(missing_ok=True)
        a = self.timed("compare", read_frames, self.approved, 0, None, project.fps)
        b = self.timed("compare", read_frames, out, 0, None, project.fps)
        if len(a) != len(b):
            raise ProjectError("length", f"Your project runs {len(b) / project.fps:.1f} seconds ({len(b)} frames) and the approved video runs "
                               f"{len(a) / project.fps:.1f} seconds ({len(a)} frames). Sagit can only compare them when they have the same length.")
        self.approved_frames = a
        self.tell("comparing", shots=len(project.shots))
        return [self.timed("compare", score, a[s["at"]:s["at"] + s["length"]], b[s["at"]:s["at"] + s["length"]]) for s in project.shots]

    def check(self):
        self.project = Project(self.folder / "files" / self.name, read_profiles_all())
        missing = []
        for c in self.project.clips.values():
            try:
                self.fetch(c["path"])
            except FileNotFoundError:
                missing.append(c["path"])
        if missing:
            raise ProjectError("missing-media", f"Your project uses footage that is missing from the folder: {', '.join(missing[:3])}"
                               f"{f' and {len(missing) - 3} more' if len(missing) > 3 else ''}. Put it back, then check again.")
        files = self.folder / "files"
        self.stale = [self.project.clips[i]["path"] for i in self.project.stale(files)]
        self.outdated_proxies = [self.project.clips[i]["path"] for i in self.project.stale(files) if self.project.clips[i]["proxy"]]
        self.scores = self.compare(files / self.name, self.project)
        self.changed = [i for i, s in enumerate(self.scores) if not passes(s)]
        return self.changed

    def candidates(self, want):
        """Every video in the watched folder as a table row with hints, and the possible exports. Labels stand in for real names."""
        # The project's own proxies and the approved video are not source footage, so they are never candidates.
        excluded = {self.approved_path, *(c["proxy"] for c in self.project.clips.values())}
        used = {c["path"] for c in self.project.clips.values()} - {want}
        wanted, folders, rows, paths, projects = PurePosixPath(want), [""], [], {}, []
        for at, folder in enumerate(folders):               # grows while folders are found
            if at >= MAX_FOLDERS:
                break
            for e in self.store.list(folder):
                rel = PurePosixPath(folder, e["name"])
                if e["folder"]:
                    folders.append(str(rel))
                elif e["name"].endswith(".kdenlive"):
                    projects.append(str(rel))
                elif e["name"].lower().endswith(VIDEO) and str(rel) not in excluded:
                    label = f"clip-{len(rows) + 1}"
                    paths[label] = str(rel)
                    rows.append({"clip": label, "folder": f"folder-{at + 1}", "megabytes": round(e["size"] / 1e6, 1),
                                 "is_current_clip": str(rel) == want, "same_name": rel.name == wanted.name,
                                 "same_folder": rel.parent == wanted.parent, "name_contains": wanted.stem.lower() in rel.stem.lower(),
                                 "used_elsewhere": str(rel) in used, "date": e.get("date")})
        days = [r["date"] for r in rows if r["used_elsewhere"] and r["date"] is not None]
        for r in rows:
            date = r.pop("date")
            r["days_from_edit"] = min(abs(date - d) for d in days) if days and date is not None else None
        # A clip the project itself uses is footage for this project, whatever its name is.
        hints = {r["clip"]: hint for r in rows if not (r["used_elsewhere"] or r["is_current_clip"]) and (hint := export_hint(paths[r["clip"]], projects))}
        return rows, paths, folders, hints

    def is_export(self, path, in_use):
        """Certain, not a guess: the same file as an approved version, or the editor said so."""
        known = self.known.get(self.sums[path])
        return known == "export" or known == "approved" and not in_use

    def as_long_as_project(self, path):
        if len(self.project.shots) < 2:             # an edit of one whole clip is as long as its footage
            return False
        try:
            got = probe(self.folder / "files" / path)
        except (ProjectError, subprocess.TimeoutExpired):
            return False
        return (got["frames"], got["fps"]) == (self.project.length, round(self.project.fps, 3))

    def search(self, shot_index):
        """Find a clip for one changed shot: a quick look at every clip, then a full render of the best few.
        The planner only suggests where to look first. The full render and the fixed rules decide."""
        shot = self.project.shots[shot_index]
        want, began = self.project.clips[shot["clip"]]["path"], time.time()
        part = self.approved_frames[shot["at"]:shot["at"] + shot["length"]]
        rows, paths, folders, hints = self.timed("list", self.candidates, want)
        footage, in_use = [r for r in rows if r["clip"] not in hints], {r["clip"] for r in rows if r["used_elsewhere"]}
        order, note, suggested = ranked(footage), None, []
        if self.planner and order:
            need = {"start_frame": shot["start"], "length_frames": shot["length"]}
            try:
                answer = self.timed("planner", self.planner.suggest, need, footage, [*folders, *paths.values(), self.name])
                suggested = [c for c in dict.fromkeys(map(str, answer)) if c in order]
            except PlannerUnavailable as e:
                note = f"Guided search is unavailable ({e}). Sagit used its own order instead. You can try a guided search again later."
        order = suggested + [c for c in order if c not in suggested] + [c for c in ranked(rows) if c in hints]

        size, room, chosen = {r["clip"]: r["megabytes"] for r in rows}, MAX_MEGABYTES, []
        for c in order:
            if len(chosen) < MAX_QUICK and size[c] <= room:
                chosen.append(c)
                room -= size[c]
        frames = part[[0, len(part) // 2, -1]]

        def look(label):
            if time.time() - began > QUICK_SECONDS:
                return "not checked"
            try:
                file = self.fetch(paths[label])
                if self.is_export(paths[label], label in in_use):
                    return "finished export, so it is not offered as footage"
                got = quick_look(file, shot, self.project)
                if got is None:
                    return why_no_frames(file, shot, self.project)
            except FileNotFoundError:
                return "no longer in the folder"
            except ProjectError as e:
                if e.code != "bad-video":
                    raise
                return "not a normal video file"
            except subprocess.TimeoutExpired:
                return "too slow to read"
            return round(float(ssim(frames, got).mean()), 4)

        def look_at_all():
            with ThreadPoolExecutor(4) as pool:
                return dict(zip(chosen, pool.map(look, chosen)))

        self.tell("looking", shot=shot_index + 1, clips=len(chosen), suggested=[paths[c] for c in suggested], note=note)
        looks = self.timed("quick checks", look_at_all)
        quick = dict(sorted(((c, v) for c, v in looks.items() if isinstance(v, float)), key=lambda cv: -cv[1]))
        unusable = {c: v for c, v in looks.items() if isinstance(v, str) and v != "not checked"}
        unchecked = [c for c in order if c not in quick and c not in unusable]

        # The best few, and every other clip that looks close, so a second copy or a similar take is never overlooked.
        # A possible export is only tested when it looks close. It is never chosen: the editor says what it is.
        best, places = [], BEST
        for c, v in quick.items():
            if v < QUICK_NEAR and not places:
                break
            if self.known.get(self.sums[paths[c]]) == "footage":
                hints.pop(c, None)
            elif c not in hints and c not in in_use and self.as_long_as_project(paths[c]):
                hints[c] = "it is exactly as long as your project"
            if v >= QUICK_NEAR or c not in hints:
                best.append(c)
                places -= c not in hints and places > 0
        exports = {paths[c]: {"why": hints.get(c), "sha256": self.sums[paths[c]], "known": self.known.get(self.sums[paths[c]])}
                   for c in looks if paths[c] in self.sums and (c in hints or self.is_export(paths[c], c in in_use) or self.known.get(self.sums[paths[c]]) == "footage")}
        tested = {}
        self.tell("testing", shot=shot_index + 1, clips=[paths[c] for c in best[:MAX_CLIPS]], quick={paths[c]: v for c, v in quick.items()})
        for c in best[:MAX_CLIPS]:
            if time.time() - began > MAX_SECONDS:
                break
            try:
                got = self.timed("render clips", render_clip, self.fetch(paths[c]), shot["start"], shot["length"], self.project,
                                 self.folder / "clip.mp4")
            except ProjectError:
                unusable[c] = "could not be rendered"
                continue
            tested[c] = self.timed("compare", score, part, got)
            self.tell("tested", name=paths[c], quick=quick[c], **tested[c])
        waiting = [c for c in best if c not in tested and c not in unusable]

        ranking = sorted(tested.items(), key=lambda cv: -cv[1]["ssim"])
        result = {"shot": shot_index + 1, "current": want, "suggested": [paths[c] for c in suggested], "note": note,
                  "quick": {paths[c]: v for c, v in quick.items()}, "tested": {paths[c]: v for c, v in ranking},
                  "unusable": {paths[c]: v for c, v in unusable.items()}, "not_checked": len(unchecked),
                  "folders_not_opened": max(0, len(folders) - MAX_FOLDERS), "seconds": round(time.time() - began, 1), "match": None,
                  "exports": exports, "ask": []}
        none = "We couldn't find a reliable match. "
        if not ranking or not passes(ranking[0][1]):
            result["why"] = none + "No tested clip reached the match threshold."
        elif unchecked or waiting or result["folders_not_opened"]:
            result["why"] = none + "Some clips could not be checked within the limits, so a better one may exist."
        else:
            result["lead"] = lead = round(ranking[0][1]["ssim"] - (ranking[1][1]["ssim"] if len(ranking) > 1 else 0), 4)
            close = [c for c, v in ranking if ranking[0][1]["ssim"] - v["ssim"] < RULES["margin"]]
            result["ask"] = [paths[c] for c in close if c in hints]
            if result["ask"]:
                name, more = result["ask"][0], len(close) > 1
                result["why"] = none + (f"{name} matches too, but it may be a finished export." if more else f"Only {name} matches, and it may be a finished export.") + " Say what it is, then check again."
            elif lead < RULES["margin"]:
                result["why"] = none + "Two clips match almost equally well, so Sagit will not choose."
            else:
                result["match"] = paths[ranking[0][0]]
                result["why"] = f"Score {two(ranking[0][1]['ssim'])} is above {two(RULES['ssim'])}, and " + (
                    f"{two(lead)} ahead of the next-best clip." if len(ranking) > 1 else "no other clip came close enough to test.")
        return result

    def repair(self, results):
        """After approval: write a separate copy, reopen it, render it and compare it again.
        results: the approved shots only. Any other changed shot stays as it is."""
        files = self.folder / "files"
        swaps, chosen = {}, {r["shot"] - 1 for r in results}
        for r in results:
            clip = self.project.shots[r["shot"] - 1]["clip"]
            if not r["match"] or swaps.setdefault(clip, r["match"]) != r["match"]:
                raise ProjectError("not-repairable", "Found, not repairable: this shot does not have one reliable match.")
        for i, s in enumerate(self.project.shots):
            if s["clip"] in swaps and i not in chosen:
                raise ProjectError("not-repairable", "Found, not repairable: the same clip is also used in another shot, which would change too.")
        fixed = Project(files / self.name, read_profiles_all())
        for clip, path in swaps.items():
            fixed.relink(clip, path, files)
        target = files / (Path(self.name).stem + "-repaired.kdenlive")
        fixed.write(target)
        try:
            scores = self.compare(target, Project(target, read_profiles_all()))
            if any(not passes(new) and (i in chosen or passes(old) or new != old) for i, (new, old) in enumerate(zip(scores, self.scores))):
                raise ProjectError("recheck-failed", "The repaired copy still differs from the approved video, so Sagit discarded it.")
        except ProjectError:
            target.unlink()
            raise
        return target, scores

    def save(self, searches):
        """Everything a repair needs later, in another process."""
        state = {"name": self.name, "approved_path": self.approved_path, "scores": self.scores, "changed": self.changed, "sums": self.sums, "searches": searches}
        (self.folder / "job.json").write_text(json.dumps(state), encoding="utf-8")

    @classmethod
    def load(cls, folder, tell=lambda what, **facts: None):
        """Pick a finished check up again. Refuses if any of its files changed in the meantime."""
        self = cls.__new__(cls)
        self.folder, self.tell, self.store, self.planner, self.seconds = Path(folder), tell, None, None, {}
        state = json.loads((self.folder / "job.json").read_text(encoding="utf-8"))
        self.name, self.approved_path, self.scores, self.changed, self.sums = (state[k] for k in ("name", "approved_path", "scores", "changed", "sums"))
        self.approved = self.folder / "approved.mp4"
        if not self.originals_unchanged():
            raise ProjectError("changed", "The files of this check have changed, so it can't be repaired. Run a new check.")
        self.project = Project(self.folder / "files" / self.name, read_profiles_all())
        return self, state["searches"]

    def originals_unchanged(self):
        now = {r: sha256(self.approved if r.startswith("(") else self.folder / "files" / r) for r in self.sums}
        return now == self.sums


def read_profiles_all():
    out = {}
    for f in PROFILES.split("|"):
        out.update(read_profiles(f))
    return out


def run(store, project, approved, folder, planner=None, approve=False, tell=lambda what, **facts: None, approved_path=None):
    report = {"project": project, "rules": RULES}
    job = None
    try:
        job = Job(store, project, approved, folder, planner, tell, approved_path)
        job.check()
        report.update(shots=job.scores, changed=[i + 1 for i in job.changed], source_changed_since_saved=job.stale,
                      outdated_proxies=job.outdated_proxies)
        report["searches"] = [job.search(i) for i in job.changed]
        if not job.changed:
            report["result"] = "No swapped shots found."
        elif all(r["match"] for r in report["searches"]):
            report["result"] = "Repair ready for approval."
            if approve:
                target, scores = job.repair(report["searches"])
                report.update(result="Repaired copy saved and checked again.", repaired=target.name, repaired_sha256=sha256(target), after=scores)
        else:
            report["result"] = "Difference found. We couldn't find a reliable match."
    except ProjectError as e:
        report["result"], report["code"] = str(e), e.code
    if job:
        report.update(originals_unchanged=job.originals_unchanged(), sha256=job.sums, seconds=job.seconds)
        (Path(folder) / "report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    return report


if __name__ == "__main__":
    a = [x for x in sys.argv[1:] if not x.startswith("--")]
    model = next((sys.argv[i + 1] for i, x in enumerate(sys.argv) if x == "--model"), None)
    if model:
        a.remove(model)
    print(json.dumps(run(LocalStore(a[0]), a[1], a[2], a[3], Gemini(*model.split(":")) if model else None, "--approve" in sys.argv), indent=1))
