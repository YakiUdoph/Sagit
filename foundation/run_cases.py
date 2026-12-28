"""Run every test case and compare with the expected result, written down before the run.

Usage: python run_cases.py TEST_FOLDER RESULTS_FOLDER [case ...]
"""
import json
import shutil
import sys
from pathlib import Path

import paths  # noqa: F401
import engine

NONE, REPAIRED = "No swapped shots found.", "Repaired copy saved and checked again."
OPEN = "Difference found. We couldn't find a reliable match."
# case -> (project, approved video, changed shots, result, matched clip)
EXPECT = {
    "unchanged": ("garden", "garden-approved", [], NONE, None),
    "unchanged:rough": ("garden", "garden-approved-rough", [], NONE, None),
    "garden-swapped": ("garden-swapped", "garden-approved", [2], REPAIRED, "card1/VID_0002.mp4"),
    "garden-swapped:rough": ("garden-swapped", "garden-approved-rough", [2], REPAIRED, "card1/VID_0002.mp4"),
    "garden-lookalike": ("garden-lookalike", "garden-approved", [4], REPAIRED, "card1/VID_0006.mp4"),
    "garden-retake": ("garden-retake", "garden-approved", [1], REPAIRED, "card1/VID_0001.mp4"),
    "notebook-swapped": ("notebook-swapped", "notebook-approved", [2], REPAIRED, "card2/VID_0002.mp4"),
    "garden-swapped-original-missing": ("garden-swapped", "garden-approved", [2], OPEN, None),
    "garden-lookalike-original-missing": ("garden-lookalike", "garden-approved", [4], OPEN, None),
    "garden-retake-original-missing": ("garden-retake", "garden-approved", [1], OPEN, None),
    "notebook-swapped-original-missing": ("notebook-swapped", "notebook-approved", [2], OPEN, None),
    "true-tie": ("garden-swapped", "garden-approved", [2], OPEN, None),
    "source-replaced": ("garden-proxy", "garden-approved", [2], REPAIRED, "backup/VID_0002.mp4"),
}
P = '"kdenlive:docproperties.profile">'
# damage -> (edit to a good project file, expected code)
DAMAGE = {
    "cut-short": (lambda t: t[: len(t) // 2], "damaged"),
    "empty-file": (lambda t: "", "damaged"),
    "not-a-project": (lambda t: "<html></html>", "damaged"),
    "profile-name-empty": (lambda t: t.replace(P + "vertical_hd_30", P), "profile"),
    "profile-name-unknown": (lambda t: t.replace(P + "vertical_hd_30", P + "no_such_profile"), "profile"),
    "profile-records-disagree": (lambda t: t.replace(P + "vertical_hd_30", P + "atsc_1080p_25"), "profile"),
    "profile-section-missing": (lambda t: t.replace("<profile ", "<ignored ", 1), "profile"),
    "profile-width-broken": (lambda t: t.replace('width="1080"', 'width="abc"', 1), "profile"),
    "path-traversal": (lambda t: t.replace(">card1/VID_0002.mp4<", ">../../secret.mp4<"), "unsafe-path"),
    "path-absolute": (lambda t: t.replace(">card1/VID_0002.mp4<", ">/etc/passwd<"), "unsafe-path"),
    "path-network": (lambda t: t.replace(">card1/VID_0002.mp4<", ">http://example.com/a.mp4<"), "unsafe-path"),
    "xml-entity": (lambda t: t.replace("<mlt ", '<!DOCTYPE m [<!ENTITY x SYSTEM "file:///etc/passwd">]><mlt ', 1), "unsafe-xml"),
    "output-instruction": (lambda t: t.replace("<profile ", '<consumer mlt_service="avformat" target="x.mp4"/><profile ', 1), "unsafe-xml"),
    "source-missing": (lambda t: t.replace(">card1/VID_0002.mp4<", ">card1/VID_0777.mp4<"), "missing-media"),
}


def main():
    root, results = Path(sys.argv[1]), Path(sys.argv[2])
    only, rows = set(sys.argv[3:]), []
    results.mkdir(parents=True, exist_ok=True)

    def record(name, ok, report):
        rows.append((name, ok))
        (results / (name.replace(":", "-") + ".json")).write_text(json.dumps(report, indent=1), encoding="utf-8")
        if ok:                  # the report stays, the copies of the footage don't
            shutil.rmtree(results / "jobs" / name.replace(":", "-"), ignore_errors=True)
        print(("PASS " if ok else "FAIL ") + name, "|", report["result"], "|", report.get("seconds"), flush=True)

    def job(name):
        folder = results / "jobs" / name.replace(":", "-")
        shutil.rmtree(folder, ignore_errors=True)
        return folder

    for name, (project, approved, changed, result, match) in EXPECT.items():
        if only and name not in only:
            continue
        store = engine.LocalStore(root / "cases" / name.split(":")[0])
        r = engine.run(store, project + ".kdenlive", root / f"approved/{approved}.mp4", job(name), approve=True)
        found = [s["match"] for s in r.get("searches", [])]
        ok = (r.get("changed") == changed and r["result"] == result and found == ([match] if changed else [])
              and r["originals_unchanged"])
        if name == "source-replaced":
            ok = ok and r["outdated_proxies"] == ["card1/VID_0002.mp4"]
        record(name, ok, r)
    if not only or "damage" in only:
        good = (root / "cases/unchanged/garden.kdenlive").read_text("utf-8")
        for name, (edit, code) in DAMAGE.items():
            folder = root / "cases/damage" / name
            shutil.rmtree(folder, ignore_errors=True)
            shutil.copytree(root / "cases/unchanged/card1", folder / "card1", copy_function=__import__("os").link)
            (folder / "garden.kdenlive").write_text(edit(good), "utf-8")
            assert edit(good) != good, name
            r = engine.run(engine.LocalStore(folder), "garden.kdenlive", root / "approved/garden-approved.mp4", job("damage-" + name))
            record("damage-" + name, r.get("code") == code and "shots" not in r, r)
    print(f"\n{sum(ok for _, ok in rows)} of {len(rows)} as expected")
    sys.exit(not all(ok for _, ok in rows))


main()
