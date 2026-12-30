"""Run the demo several times in a row, the way a visitor does: check the sample, approve the repair, wait for the second check.

Usage: python runs.py COUNT OUTPUT.json      (on the demo Sprite; each run counts toward the demo's daily limit)
A run passes only if every sample file was fetched with the right checksum, shot 2 was the only swapped shot, its original was
found, the repaired copy has no difference left and the originals are unchanged. Every run is recorded, passed or not.
"""
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

URL = "http://127.0.0.1:8080"
SAMPLE = json.loads(Path(__file__).with_name("files.json").read_text(encoding="utf-8"))
RIGHT = {"n": 2, "clip": "day2/VID_0002.mp4", "match": "day1/VID_0002.mp4"}


def ask(path, data=None, cookie=""):
    request = urllib.request.Request(URL + path, None if data is None else json.dumps(data).encode(), {"X-Sagit": "1", "Cookie": cookie, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=30) as r:
            return json.loads(r.read()), (r.headers["Set-Cookie"] or "").split(";")[0]
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{path}: {e.code} {json.loads(e.read())}") from None


def wait(cookie, limit=600):
    start, steps = time.time(), {}
    while time.time() - start < limit:
        state = ask("/api/state", cookie=cookie)[0]
        steps.setdefault(state["status"]["step"], round(time.time() - start, 1))
        if not state["busy"]:
            if state["status"].get("problem"):
                raise RuntimeError(state["status"]["problem"])
            return state, round(time.time() - start, 1), steps
        time.sleep(0.5)
    raise RuntimeError(f"not finished after {limit} seconds")


def problems(report, fetched):
    """Everything that is not exactly right, in words."""
    found = []
    for shot in report["shots"]:
        want = "repair" if shot["n"] == RIGHT["n"] else "same"
        if shot["state"] not in (want, "repaired" if want == "repair" else want):
            found.append(f"shot {shot['n']} is {shot['state']}, not {want}")
    swapped = next(s for s in report["shots"] if s["n"] == RIGHT["n"])
    match = (swapped.get("search") or {}).get("match")
    if (swapped["clip"], match) != (RIGHT["clip"], RIGHT["match"]):
        found.append(f"shot 2: {swapped['clip']} was matched to {match}")
    for f in report["originals"]:
        want = SAMPLE["files"].get(f["name"])
        if not want or (f["size"], f["sha256"]) != (want["size"], want["sha256"]):
            found.append(f"wrong checksum: {f['name']}")
    if missing := sorted(set(SAMPLE["files"]) - set(fetched)):
        found.append("not fetched in this run: " + ", ".join(missing))
    done = report.get("repaired")
    if not done or done["remaining"] or not done["originals_unchanged"] or not report["originals_unchanged"]:
        found.append("the repaired copy did not pass its second check")
    return found


def run(n):
    row = {"run": n, "started": datetime.now(timezone.utc).isoformat()[:19] + "Z", "passed": False}
    try:
        cookie = ask("/api/check", {})[1]
        state, row["check_seconds"], row["steps"] = wait(cookie)
        fetched = {f["name"]: f.get("seconds") for f in state["status"].get("files", [])}
        check = state["checks"][0]["id"]
        ask(f"/api/checks/{check}/approve", {"shots": [RIGHT["n"]]}, cookie)
        _, row["repair_seconds"], _ = wait(cookie)
        report = ask(f"/api/checks/{check}", cookie=cookie)[0]
        row["fetched"], row["problems"] = fetched, problems(report, fetched)
        row["passed"] = not row["problems"]
        row["score"], row["guide"] = report["repaired"]["after"], next(s for s in report["shots"] if s["n"] == RIGHT["n"])["search"].get("note")
    except (RuntimeError, OSError, KeyError, IndexError, StopIteration, TypeError) as e:
        row["problems"] = [*row.get("problems", []), f"{type(e).__name__}: {e}"]
    row["finished"] = datetime.now(timezone.utc).isoformat()[:19] + "Z"
    return row


if __name__ == "__main__":
    rows, out = [], Path(sys.argv[2])
    for n in range(1, int(sys.argv[1]) + 1):
        rows.append(run(n))
        out.write_text(json.dumps(rows, indent=1))
        r = rows[-1]
        print(f"run {n:2} {'passed' if r['passed'] else 'FAILED'} | check {r.get('check_seconds')} s | repair {r.get('repair_seconds')} s | {len(r.get('fetched', {}))} files | {r['problems']}", flush=True)
        time.sleep(5)
    print(sum(r["passed"] for r in rows), "of", len(rows), "passed")
