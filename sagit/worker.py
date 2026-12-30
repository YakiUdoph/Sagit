"""One job in its own process, so a stuck or hostile file can never take the web page down.

Usage: python worker.py WORKSPACE add-version PATH | check | look | repair CHECK_ID | demo
"""
import datetime
import errno
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import engine
from box import BoxStore
from engine import ProjectError
from planner import Gemini
from workspace import Workspace, now

LIMIT = 15 * 60             # seconds for one whole job
KEEP_CHECKS = 30
FULL = "Sagit's disk is full, so it stopped. Your files were not changed."
PREVIEW = (800, 480)         # preview height for upright and wide videos


class Status:
    """What the page shows while a job runs. Only things that really happened are written here."""

    def __init__(self, ws, kind):
        self.ws, self.data = ws, {"kind": kind, "running": True, "started": now(), "step": "starting", "files": [], "tested": []}
        self.save()

    def save(self, **facts):
        self.data.update(facts, updated=now())
        self.ws.write("status.json", self.data)

    def tell(self, what, **facts):
        if what == "fetched":
            self.save(step="fetching", files=[*self.data["files"], facts], facts={})
        elif what == "tested":
            self.save(tested=[*self.data["tested"], facts])
        else:
            if what.startswith("box-"):
                print(json.dumps({"at": now(), what: facts}), flush=True)          # how often Fly.io's Box login is late
            self.save(step=what, facts=facts)


def snapshot(store):
    """Every file in the watched folder with Box's own checksum."""
    rows, folders = {}, [""]
    for at, folder in enumerate(folders):
        if at >= engine.MAX_FOLDERS:
            break
        for e in store.list(folder):
            path = f"{folder}/{e['name']}" if folder else e["name"]
            if e["folder"]:
                folders.append(path)
            else:
                rows[path] = store.sha1[path]
    return rows


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", *map(str, args)], check=True, timeout=300, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def previews(job, out, searches):
    """Small videos of the approved video, the project and the suggested repair, all in step, and one frame per shot."""
    out.mkdir(exist_ok=True)
    p = job.project
    h = PREVIEW[p.height <= p.width]
    w = round(h * p.width / p.height / 2) * 2
    fit = f"fps={p.fps},scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:-1:-1,setsar=1"
    small = ["-an", "-map_metadata", "-1", "-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-g", "10", "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
    files = job.folder / "files"
    render = job.folder / f"{Path(job.name).stem}-render.mp4"
    ffmpeg("-i", job.approved, "-vf", fit, *small, out / "approved.mp4")
    ffmpeg("-i", render, "-vf", fit, *small, out / "project.mp4")
    swaps = {s["shot"] - 1: s["match"] for s in searches if s["match"]}
    if swaps:
        inputs, graph = [], ""
        for i, s in enumerate(p.shots):
            source, start = (files / swaps[i], s["start"]) if i in swaps else (render, s["at"])
            inputs += ["-i", source]
            graph += f"[{i}:v:0]fps={p.fps},trim=start_frame={start}:end_frame={start + s['length']},setpts=PTS-STARTPTS,{fit}[v{i}];"
        ffmpeg(*inputs, "-filter_complex", graph + "".join(f"[v{i}]" for i in range(len(p.shots))) + f"concat=n={len(p.shots)}[o]", "-map", "[o]", *small, out / "repair.mp4")
    frames(job, out, "approved")
    frames(job, out, "project")
    if swaps:
        frames(job, out, "repair", swaps)


def frames(job, out, name, only=None):
    for i, s in enumerate(job.project.shots):
        if only is None or i in only:
            ffmpeg("-ss", f"{(s['at'] + s['length'] // 2) / job.project.fps:.3f}", "-i", out / f"{name}.mp4", "-frames:v", "1", "-q:v", "4", out / f"{name}-{i + 1}.jpg")


def kept_key(version, project, shot):
    clip = project.clips[shot["clip"]]
    return [version, shot["at"], shot["start"], shot["length"], clip["path"]]


def check(ws, status, trigger, sample=None, because=None):
    """Render the project, compare it with the newest approved version and look for the right clip for every swapped shot.
    because: the changed files that made Sagit start this check itself.
    sample: the fixed list of demo files. If Box holds anything else, the check stops before opening the project."""
    settings, versions = ws.read("settings.json"), ws.versions()
    if not settings or not versions:
        raise ProjectError("setup", "Choose a footage folder, a project and an approved video first.")
    began, version = time.time(), versions[-1]
    check_id = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
    folder = ws.check_folder(check_id)
    folder.mkdir()
    for old in (ws.folder / "checks").glob("*/work"):          # footage is only kept for the newest check
        shutil.rmtree(old, ignore_errors=True)
    for old in ws.checks()[KEEP_CHECKS:]:
        shutil.rmtree(ws.check_folder(old), ignore_errors=True)
    engine.MAX_MEGABYTES = min(engine.MAX_MEGABYTES, shutil.disk_usage(ws.folder).free * 0.6 / 1e6)
    report = {"id": check_id, "job": ws.job(), "trigger": trigger, "because": because, "started": now(), "project": settings["project"], "folder": settings["folder"]["name"],
              "version": version, "rules": engine.RULES, "shots": [], "result": "problem"}
    status.save(check=check_id)
    job = None
    try:
        store = BoxStore(folder=settings["folder"]["id"], tell=status.tell)
        before = snapshot(store)
        ws.write("seen.json", {"job": ws.job(), "at": now(), "files": before})
        if sample and before != {name: f["sha1"] for name, f in sample.items()}:
            raise ProjectError("sample-changed", "The sample files have changed, so this check was stopped.")
        if settings["project"] not in before:
            raise ProjectError("missing-project", f"{settings['project']} is no longer in your footage folder.")
        planner = Gemini() if settings.get("guide", True) else None
        job = engine.Job(store, settings["project"], ws.version_file(version), folder / "work", planner, status.tell, version["path"], ws.known_videos())
        job.check()
        p, kept = job.project, ws.read("kept.json", [])
        is_kept = [kept_key(version["id"], p, s) + [before.get(p.clips[s["clip"]]["path"])] in kept for s in p.shots]
        report.update(fps=p.fps, width=p.width, height=p.height, frames=p.length, stale=job.stale, outdated_proxies=job.outdated_proxies)
        searches = [job.search(i) for i in job.changed if not is_kept[i]]
        found = {s["shot"]: s for s in searches}
        for i, s in enumerate(p.shots):
            state = "same" if i not in job.changed else "kept" if is_kept[i] else "repair" if found[i + 1]["match"] else "unresolved"
            report["shots"].append({"n": i + 1, "at": s["at"], "start": s["start"], "length": s["length"], "clip": p.clips[s["clip"]]["path"],
                                    "score": job.scores[i], "state": state, "search": found.get(i + 1)})
        status.tell("previews")
        previews(job, folder / "media", searches)
        after = snapshot(BoxStore(folder=settings["folder"]["id"], tell=status.tell))
        used = [f for f in job.sums if not f.startswith("(")]
        if sample and any(job.sums[f] != sample[f]["sha256"] for f in used):
            raise ProjectError("sample-changed", "The sample files have changed, so this check was stopped.")
        if any(before.get(f) != after.get(f) for f in used):
            raise ProjectError("changed", "Your files changed while Sagit was checking, so this result was discarded. Run the check again.")
        report.update(originals=[{"name": f, "size": (job.folder / "files" / f).stat().st_size, "sha256": job.sums[f], "box_sha1": before.get(f)} for f in used],
                      originals_unchanged=job.originals_unchanged())
        states = {s["state"] for s in report["shots"]}
        report["result"] = "repair" if "repair" in states else "unresolved" if "unresolved" in states else "clean"
        job.save(searches)
    except ProjectError as e:
        report.update(problem=str(e), code=e.code)
    except OSError as e:
        if e.errno != errno.ENOSPC:
            raise
        report.update(problem=FULL, code="disk")             # its copies of the footage are removed below, which makes room again
    report.update(finished=now(), seconds=round(time.time() - began, 1), parts=job.seconds if job else {})
    if report["result"] not in ("repair",):
        shutil.rmtree(folder / "work", ignore_errors=True)
    ws.save_report(report)


def repair(ws, status, check_id):
    """Save a separate repaired copy of the project. Only runs for shots the editor approved."""
    report = ws.report(check_id)
    folder = ws.check_folder(check_id)
    approval = report and report.get("approval")
    if not approval or not (folder / "work" / "job.json").exists():
        raise ProjectError("approval", "This repair is no longer available. Run a new check.")
    began = time.time()
    try:
        job, searches = engine.Job.load(folder / "work", status.tell)
        chosen = [s for s in searches if s["shot"] in approval["shots"]]
        if not chosen:
            raise ProjectError("approval", "No approved shot has a matching clip.")
        target, scores = job.repair(chosen)
        fixed = engine.Project(target, engine.read_profiles_all())
        status.tell("previews")
        job.project = fixed
        shutil.copyfile(folder / "work" / f"{target.stem}-render.mp4", folder / "work" / "repaired-full.mp4")
        repaired_preview(job, folder / "work" / "repaired-full.mp4", folder / "media")
        media = sorted({c["path"] for c in fixed.clips.values()})
        report["repaired"] = {"file": target.name, "sha256": engine.sha256(target), "shots": [s["shot"] for s in chosen], "after": scores, "media": media,
                              "originals_unchanged": job.originals_unchanged(), "finished": now(), "seconds": round(time.time() - began, 1),
                              "remaining": sum(not engine.passes(s) for s in scores)}
        report["result"] = "repaired"
        report.pop("repair_problem", None)
    except ProjectError as e:
        report["repair_problem"] = str(e)
        report.pop("approval")
    ws.save_report(report)


def repaired_preview(job, full, out):
    p = job.project
    h = PREVIEW[p.height <= p.width]
    ffmpeg("-i", full, "-vf", f"scale=-2:{h}", "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-g", "10", "-pix_fmt", "yuv420p",
           "-movflags", "+faststart", out / "repaired.mp4")
    frames(job, out, "repaired")


def look(ws, status):
    """The scheduled look: a check starts only if the project, or footage it uses, changed since the last one."""
    settings = ws.read("settings.json")
    if not settings or not settings.get("watching"):
        return
    last = {"job": ws.job(), "at": now()}
    try:
        files, seen = snapshot(BoxStore(folder=settings["folder"]["id"], tell=status.tell)), ws.seen()
        used = {settings["project"], *(s["clip"] for r in ws.reports()[:1] for s in r["shots"])}
        before = seen["files"] if seen else {}
        changed = sorted(f for f in files.keys() | before.keys() if files.get(f) != before.get(f)) if seen else []
        because = [f for f in changed if f in used]
        last.update(files=len(files), changed=changed[:20], because=because[:20], started_check=bool(because) or not seen)
        ws.write("look.json", last)
        if last["started_check"]:
            check(ws, status, "schedule", because=because[:20])
        else:
            ws.write("seen.json", {"job": last["job"], "at": last["at"], "files": files})
    except ProjectError as e:
        ws.write("look.json", {**last, "problem": str(e)})


def add_version(ws, status, path):
    """Copy an approved video from Box into the workspace. Earlier versions are kept."""
    settings = ws.read("settings.json")
    store, temp = BoxStore(folder=settings["folder"]["id"], tell=status.tell), ws.folder / "incoming.mp4"
    status.tell("fetching", name=path)
    began = time.time()
    try:
        store.fetch(path, temp)
        status.tell("fetched", name=path, size=temp.stat().st_size, seconds=round(time.time() - began, 1))
        engine.check_video(temp)
        engine.probe(temp)
        ws.add_version(temp, path, engine.sha256(temp))
    except FileNotFoundError:
        raise ProjectError("missing", f"{path} is no longer in your footage folder.") from None
    finally:
        temp.unlink(missing_ok=True)


def demo(ws, status):
    """One visitor's run: fetch everything from the demo Box account again, compare it with the fixed list and do a normal check."""
    sample = json.loads(Path(os.environ["SAGIT_SAMPLE"]).read_text(encoding="utf-8"))
    listed = snapshot(BoxStore(folder=ws.read("settings.json")["folder"]["id"], tell=status.tell))
    if listed != {name: f["sha1"] for name, f in sample["files"].items()}:          # before anything is downloaded
        raise ProjectError("sample-changed", "The sample files have changed, so this check was stopped.")
    add_version(ws, status, sample["approved"])
    if ws.versions()[-1]["sha256"] != sample["files"][sample["approved"]]["sha256"]:
        raise ProjectError("sample-changed", "The sample files have changed, so this check was stopped.")
    check(ws, status, "demo", sample["files"])


def keep_awake(*args):
    """A Sprite sleeps 30 seconds after the last request. A job may take longer, so it holds the Sprite awake and lets go after."""
    if shutil.which("sprite-env"):
        subprocess.run(["sprite-env", "keep-awake", *args], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)


def main(folder, kind, *args):
    ws = Workspace(folder)
    with ws.lock() as free:
        if not free:
            print("busy")
            return 3
        if hasattr(signal, "SIGALRM"):
            def stop(*_):
                raise ProjectError("time", "This check took too long, so Sagit stopped it. Nothing was changed.")
            signal.signal(signal.SIGALRM, stop)
            signal.alarm(LIMIT)
        keep_awake("--for", "16m")
        status = Status(ws, kind)
        try:
            {"check": lambda: check(ws, status, "asked"), "look": lambda: look(ws, status), "repair": lambda: repair(ws, status, *args),
             "add-version": lambda: add_version(ws, status, *args), "demo": lambda: demo(ws, status)}[kind]()
            status.save(running=False, step="done")
        except ProjectError as e:
            status.save(running=False, step="problem", problem=str(e))
        except Exception as e:                      # never show internals on the page, but keep them for us
            print(json.dumps({"at": now(), "kind": kind, "error": repr(e)}), file=sys.stderr)
            full = isinstance(e, OSError) and e.errno == errno.ENOSPC
            status.save(running=False, step="problem", problem=FULL if full else "Something went wrong, so Sagit stopped. Your files were not changed.")
            raise
        finally:
            keep_awake("--release")


if __name__ == "__main__":
    os.umask(0o077)
    sys.exit(main(*sys.argv[1:]))
