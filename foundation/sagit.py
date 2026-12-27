"""Foundation test of Sagit's loop: check, search, decide, repair, check again.

Usage: python sagit.py CASE_FOLDER PROJECT.kdenlive APPROVED_VIDEO JOB_FOLDER [--approve] [--model NAME:THINKING]
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from difflib import SequenceMatcher
from pathlib import Path, PurePosixPath

from compare import read_frames, score
from planner import FixedOrder, Gemini, PlannerUnavailable
from project import Project, ProjectError, kdenlive_hash, read_profiles

RULES = json.loads((Path(__file__).parent / "thresholds.json").read_text())
MAX_CALLS, MAX_CLIPS, MAX_SECONDS, MAX_LISTED = 15, 8, 600, 12
VIDEO = (".mp4", ".mov", ".mkv", ".webm")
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


def folders_in_order(folders, limit):
    """Folder labels, including ones found while listing, up to a limit."""
    i = 0
    while i < min(len(folders), limit):
        yield list(folders)[i]
        i += 1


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
    def __init__(self, store, project_name, approved, folder, planner=None, log=print, approved_path=None):
        self.approved_path = approved_path       # where the approved video sits in the watched folder, if it is there
        self.store, self.name, self.folder, self.log = store, project_name, Path(folder), log
        self.planner = planner or FixedOrder()
        self.folder.mkdir(parents=True)
        self.sums, self.seconds = {}, {}
        self.fetch(project_name)
        self.approved = self.folder / "approved.mp4"
        shutil.copyfile(approved, self.approved)
        self.sums["(approved video)"] = sha256(self.approved)

    def fetch(self, rel):
        target = self.folder / "files" / rel
        if not target.exists():
            self.store.fetch(rel, target)
            self.sums[rel] = sha256(target)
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
        try:
            self.timed("render", render, source, out, project)
        finally:
            if source != project_file:
                source.unlink(missing_ok=True)
        a = self.timed("compare", read_frames, self.approved, 0, None, project.fps)
        b = self.timed("compare", read_frames, out, 0, None, project.fps)
        if len(a) != len(b):
            raise ProjectError("length", f"The project is {len(b)} frames long and the approved video is {len(a)}. "
                               "Difference found, not repairable: Sagit cannot line them up yet.")
        self.approved_frames = a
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
            raise ProjectError("missing-media", f"{len(missing)} source file(s) this project uses are missing. Difference found, not repairable.")
        files = self.folder / "files"
        self.stale = [self.project.clips[i]["path"] for i in self.project.stale(files)]
        self.outdated_proxies = [self.project.clips[i]["path"] for i in self.project.stale(files) if self.project.clips[i]["proxy"]]
        self.scores = self.compare(files / self.name, self.project)
        self.changed = [i for i, s in enumerate(self.scores) if not passes(s)]
        return self.changed

    def search(self, shot_index):
        """Find a clip for one changed shot. The planner picks what to try; only the measurements decide."""
        shot = self.project.shots[shot_index]
        want = self.project.clips[shot["clip"]]["path"]
        part = self.approved_frames[shot["at"]:shot["at"] + shot["length"]]
        began, tested, failed, info = time.time(), {}, {}, {}
        folders, clips = {"folder-1": ""}, {}          # label -> real path; stays on this machine
        listed = set()
        # The project's own proxies and the approved video are not source footage, so they are never candidates.
        excluded = {self.approved_path, *(c["proxy"] for c in self.project.clips.values())}

        def label(table, path, kind):
            for k, v in table.items():
                if v == path:
                    return k
            table[f"{kind}-{len(table) + 1}"] = path
            return f"{kind}-{len(table)}"

        def do_list(name):
            rows = []
            for e in self.store.list(folders[name]):
                known = {k: e[k] for k in ("frames", "date") if k in e}       # only when the store already knows them
                rel = str(PurePosixPath(folders[name], e["name"]))
                if e["folder"]:
                    rows.append({"folder": label(folders, rel, "folder")})
                elif e["name"].lower().endswith(VIDEO) and rel not in excluded:
                    rows.append({"clip": label(clips, rel, "clip"), "in": name, "megabytes": round(e["size"] / 1e6, 1),
                                 "same_name_as_expected": PurePosixPath(rel).name == PurePosixPath(want).name,
                                 "is_current_clip": rel == want,
                                 "same_folder_as_current_clip": PurePosixPath(rel).parent == PurePosixPath(want).parent,
                                 "name_contains": PurePosixPath(want).stem.lower() in PurePosixPath(rel).stem.lower(),
                                 "used_elsewhere": any(c["path"] == rel != want for c in self.project.clips.values()),
                                 "name_similarity": round(100 * SequenceMatcher(None, PurePosixPath(rel).stem.lower(),
                                                                                 PurePosixPath(want).stem.lower()).ratio()), **known})
            listed.add(name)
            return rows

        def do_inspect(name):
            if name not in info:
                info[name] = self.timed("fetch and inspect", lambda: probe(self.fetch(clips[name])))
            return info[name]

        def do_test(name):
            if name in tested or name in failed:
                return tested.get(name) or {"not_testable": failed[name]}
            if do_inspect(name)["frames"] < shot["start"] + shot["length"]:
                failed[name] = "too short for this shot"
                return {"not_testable": failed[name]}
            frames = self.timed("render clips", render_clip, self.fetch(clips[name]), shot["start"], shot["length"], self.project,
                                self.folder / "clip.mp4")
            tested[name] = self.timed("compare", score, part, frames)
            self.log(f"    tested {name} = {clips[name]}: {tested[name]}")
            return {**tested[name], "passes_threshold": passes(tested[name])}

        tools = {"list_folder": (folders, do_list), "inspect_clip": (clips, do_inspect), "test_clip": (clips, do_test)}
        need = {"start_frame": shot["start"], "length_frames": shot["length"], "current_clip_score": self.scores[shot_index]}
        planner, note, calls, reason = self.planner, None, 0, "limit reached"
        events = []
        for f in folders_in_order(folders, MAX_LISTED):       # listing is cheap, so the model is not asked about it
            events.append({"tool": "list_folder", "target": f, "result": do_list(f)})
        rows = {clips[r["clip"]]: r for e in events for r in e["result"] if "clip" in r}
        days = sorted(rows[c["path"]]["date"] for c in self.project.clips.values() if "date" in rows.get(c["path"], {}) and c["path"] != want)
        for r in rows.values():
            if "date" in r:
                date = r.pop("date")
                if days:
                    r["days_from_edit"] = min(abs(date - d) for d in days)
        getattr(planner, "start", lambda: None)()
        private = lambda: [*folders.values(), *clips.values(), want, self.name]
        while calls < MAX_CALLS and len(tested) < MAX_CLIPS and time.time() - began < MAX_SECONDS:
            if all(f in listed for f in folders) and all(c in tested or c in failed or clips[c] == want for c in clips):
                reason = "every clip was tested or is too short"
                break
            try:
                action = self.timed("planner", planner.next, need, events, private())
            except PlannerUnavailable as e:
                note = f"Guided search is unavailable ({e}). Sagit {'finished' if calls else 'searched'} in its fixed order instead. You can try a guided search again later."
                planner = FixedOrder()
                continue
            calls += 1
            tool, target = action.get("tool"), action.get("target")
            if tool == "stop":
                reason = "the search was stopped: nothing left worth testing"
                break
            if tool not in tools or target not in tools[tool][0]:
                events.append({"tool": str(tool)[:20], "target": str(target)[:20], "result": {"error": "unknown tool or label"}})
                continue
            result = tools[tool][1](target)
            events.append({"tool": tool, "target": target, "result": result})
            if tool == "test_clip" and result.get("passes_threshold"):
                reason = "a clip passed the threshold"
                break
        # Look for twins: every clip with the winner's length or name must be tested before it can be accepted.
        skipped = []
        if any(passes(s) for s in tested.values()):
            for f in list(folders):
                if f not in listed:
                    do_list(f)
            best = max(tested, key=lambda k: tested[k]["ssim"])
            for c in list(clips):
                if c in tested or c in failed:
                    continue
                twin = (abs(do_inspect(c)["frames"] - info[best]["frames"]) <= 2
                        or PurePosixPath(clips[c]).name == PurePosixPath(clips[best]).name)
                if twin and len(tested) < MAX_CLIPS:
                    do_test(c)
                elif twin:
                    skipped.append(c)
        ranked = sorted(tested.items(), key=lambda kv: -kv[1]["ssim"])
        result = {"shot": shot_index + 1, "current": want, "planner": type(planner).__name__, "note": note, "planner_steps": calls,
                  "tested": {clips[k]: v for k, v in ranked}, "too_short": [clips[k] for k in failed],
                  "not_tested": [clips[c] for c in clips if c not in tested and c not in failed], "search_ended": reason, "match": None}
        if not ranked or not passes(ranked[0][1]):
            result["why"] = "We couldn't find a reliable match. No tested clip reached the match threshold."
        else:
            lead = round(ranked[0][1]["ssim"] - (ranked[1][1]["ssim"] if len(ranked) > 1 else 0), 4)
            result["lead"] = lead
            if skipped:
                result["why"] = "We couldn't find a reliable match. Some possible copies could not be tested within the limits."
            elif lead < RULES["margin"]:
                result["why"] = "We couldn't find a reliable match. Two clips match almost equally well, so Sagit will not choose."
            else:
                result["match"] = clips[ranked[0][0]]
                result["why"] = f"Score {ranked[0][1]['ssim']} is above {RULES['ssim']}, and {lead} ahead of the next-best clip."
        return result

    def repair(self, results):
        """After approval: write a separate copy, reopen it, render it and compare it again."""
        files = self.folder / "files"
        swaps = {}
        for r in results:
            clip = self.project.shots[r["shot"] - 1]["clip"]
            if not r["match"] or swaps.setdefault(clip, r["match"]) != r["match"]:
                raise ProjectError("not-repairable", "Difference found, not repairable: not every changed shot has one reliable match.")
        for i, s in enumerate(self.project.shots):
            if s["clip"] in swaps and i not in self.changed:
                raise ProjectError("not-repairable", "Difference found, not repairable: the same clip is also used in a shot that is correct.")
        fixed = Project(files / self.name, read_profiles_all())
        for clip, path in swaps.items():
            fixed.relink(clip, path, files)
        target = files / (Path(self.name).stem + "-repaired.kdenlive")
        fixed.write(target)
        try:
            scores = self.compare(target, Project(target, read_profiles_all()))
            if not all(passes(s) for s in scores):
                raise ProjectError("recheck-failed", "The repaired copy still differs from the approved video, so Sagit discarded it.")
        except ProjectError:
            target.unlink()
            raise
        return target, scores

    def originals_unchanged(self):
        now = {r: sha256(self.approved if r.startswith("(") else self.folder / "files" / r) for r in self.sums}
        return now == self.sums


def read_profiles_all():
    out = {}
    for f in PROFILES.split("|"):
        out.update(read_profiles(f))
    return out


def run(store, project, approved, folder, planner=None, approve=False, log=print, approved_path=None):
    report = {"project": project, "rules": RULES}
    job = None
    try:
        job = Job(store, project, approved, folder, planner, log, approved_path)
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
