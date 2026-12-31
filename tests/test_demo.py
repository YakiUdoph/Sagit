"""The public demo: what a visitor can't do, and the limits. Runs without Kdenlive or Box."""
import hashlib
import importlib.util
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "sagit"), str(HERE)]
import demo  # noqa: E402
import stand_in_box  # noqa: E402
import test_web  # noqa: E402
import worker  # noqa: E402
from project import ProjectError  # noqa: E402
from workspace import Workspace  # noqa: E402

SAMPLE = HERE.parent / "demo" / "files.json"


class Visitor(unittest.TestCase):
    ask = test_web.Page.ask

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.dict(os.environ, SAGIT_SAMPLE=str(SAMPLE), SAGIT_BOX_FOLDER="4526", SAGIT_BOX_URL="http://127.0.0.1:9"))
        self.enterContext(mock.patch.object(demo.Demo, "log_message"))
        self.enterContext(mock.patch.object(demo.Demo, "warm"))
        self.go, self.jobs = threading.Event(), []

        def run(argv, **more):
            self.jobs.append(argv[2:])
            self.go.wait(10)
        self.enterContext(mock.patch.object(demo.subprocess, "run", run))
        self.server = demo.make(self.root, 0)
        self.port = self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.go.set)

    def post(self, path, data=None, cookie=None, **headers):
        status, head, body = self.ask("POST", path, json.dumps(data or {}), X_Sagit="1", **({"Cookie": cookie} if cookie else {}), **headers)
        return status, json.loads(body), (head["Set-Cookie"] or "").split(";")[0]

    def state(self, cookie=""):
        return json.loads(self.ask("GET", "/api/state", Cookie=cookie)[2])

    def idle(self):
        for _ in range(100):
            if self.server.RequestHandlerClass.line.now is None and not self.server.RequestHandlerClass.line.jobs:
                return
            time.sleep(0.02)
        self.fail("still busy")

    def test_a_visitor_cannot_browse_box_or_choose_files(self):
        self.go.set()
        cookie = self.post("/api/check")[2]
        self.idle()
        for path in ("/api/box", "/api/box?folder=0", "/api/box?folder=7"):
            self.assertEqual(self.ask("GET", path, Cookie=cookie)[0], 404)
        for path in ("/api/setup", "/api/versions", "/api/watch", "/api/checks/20261228-100000/export"):
            self.assertEqual(self.post(path, {"folder": "1", "name": "x", "project": "a.kdenlive", "approved": "a.mp4", "path": "a.mp4", "on": True}, cookie)[0], 404)
        self.assertEqual(self.jobs, [[str(self.root / "visitors" / cookie.split("=")[1]), "demo"]])

    def test_what_a_visitor_sends_with_a_check_is_ignored(self):
        cookie = self.post("/api/check", {"folder": "0", "project": "../x.kdenlive"})[2]
        settings = Workspace(self.root / "visitors" / cookie.split("=")[1]).read("settings.json")
        self.assertEqual((settings["folder"]["id"], settings["project"]), ("4526", "glass-and-notebook.kdenlive"))

    def test_first_visit(self):
        state = self.state()
        self.assertEqual((state["busy"], state["demo"], state["checks"], state["recorded"], state["left"]), (False, True, [], None, demo.PER_DAY))

    def test_visitors_cannot_see_each_other(self):
        self.go.set()
        a = self.post("/api/check")[2]
        self.idle()
        ws = Workspace(self.root / "visitors" / a.split("=")[1])
        (ws.check_folder(test_web.ID) / "media").mkdir(parents=True)
        (ws.check_folder(test_web.ID) / "media/project.mp4").write_bytes(b"x")
        ws.save_report({"id": test_web.ID, "job": ws.job(), "started": "", "trigger": "demo", "result": "repair", "project": "p", "version": {"id": 1, "n": 1, "job": ws.job()}, "shots": [test_web.shot(1, "repair")]})
        ws.write("versions.json", [{"id": 1, "n": 1, "job": ws.job(), "path": "a.mp4", "sha256": "", "added": ""}])
        for path in (f"/api/checks/{test_web.ID}", f"/media/{test_web.ID}/project.mp4"):
            self.assertEqual(self.ask("GET", path, Cookie=a)[0], 200)
            for other in ("", "sagit=" + "0" * 32, "sagit=../" + a.split("=")[1]):
                self.assertEqual(self.ask("GET", path, Cookie=other)[0], 404)
        for path in (f"/api/checks/{test_web.ID}", "/api/state"):          # the Box folder's ID is nowhere in the answers
            self.assertNotIn(b"4526", self.ask("GET", path, Cookie=a)[2])
        self.assertEqual(self.state(a)["settings"]["folder"], {"name": "Sample footage"})
        self.assertEqual(self.post(f"/api/checks/{test_web.ID}/approve", {"shots": [1]})[0], 404)
        self.assertEqual(self.post(f"/api/checks/{test_web.ID}/approve", {"shots": [1]}, a)[0], 202)

    def test_the_recorded_event_can_be_opened_but_not_changed(self):
        i = "20261230-231710"
        self.assertNotIn("id", self.state()["watched"]["looks"][1]["check"])          # its record is not on this server, so there is no link to it
        self.assertEqual(self.ask("GET", f"/api/checks/{i}")[0], 404)
        ws = Workspace(self.root / "watched")
        (ws.check_folder(i) / "media").mkdir(parents=True)
        (ws.check_folder(i) / "media" / "project-3.jpg").write_bytes(b"picture")
        ws.save_report({"id": i, "job": "4526/glass-and-notebook.kdenlive", "trigger": "schedule", "result": "repair", "shots": []})
        again = demo.make(self.root, 0)
        self.addCleanup(again.server_close)
        self.port = again.server_port
        threading.Thread(target=again.serve_forever, daemon=True).start()
        self.addCleanup(again.shutdown)
        self.go.set()
        cookie = self.post("/api/check")[2]
        self.idle()
        self.assertEqual(self.state()["watched"]["looks"][1]["check"]["id"], i)
        status, _, body = self.ask("GET", f"/api/checks/{i}")
        self.assertEqual((status, json.loads(body)["trigger"]), (200, "schedule"))
        self.assertNotIn(b"4526", body)
        self.assertEqual(self.ask("GET", f"/media/{i}/project-3.jpg")[2], b"picture")
        for path in (f"/api/checks/{i}/approve", f"/api/checks/{i}/keep"):
            self.assertEqual(self.post(path, {"shots": [2]}, cookie)[0], 404)
        self.assertEqual(self.ask("GET", f"/download/{i}", Cookie=cookie)[0], 404)

    def test_line_and_limits(self):
        cookies = [self.post("/api/check", Fly_Client_IP=f"10.0.0.{i}")[2] for i in range(5)]
        self.assertEqual(self.post("/api/check", cookie=cookies[0])[0], 409)             # already running
        self.assertEqual(self.post("/api/check", Fly_Client_IP="10.0.0.9")[0], 429)      # the line is full
        self.assertEqual(self.state(cookies[4])["status"]["facts"]["ahead"], 4)
        self.assertEqual(self.state(cookies[0])["left"], demo.PER_DAY - 5)
        self.go.set()
        self.idle()
        self.assertEqual(len(self.jobs), 5)

    def test_three_checks_an_hour_even_without_the_cookie(self):
        self.go.set()
        for expected in (202, 202, 202, 429):
            self.assertEqual(self.post("/api/check", Fly_Client_IP="10.0.0.1")[0], expected)
            self.idle()
        self.assertEqual(self.post("/api/check", Fly_Client_IP="10.0.0.2")[0], 202)

    def test_daily_limit(self):
        (self.root / "limits.json").write_text(json.dumps([[time.time() - 7200, "x"]] * demo.PER_DAY))
        status, body, _ = self.post("/api/check")
        self.assertEqual(status, 429)
        self.assertIn("last completed run", body["error"])
        self.assertEqual(self.jobs, [])

    def test_changed_sample_files_stop_the_check(self):
        ws = Workspace(self.root / "w")
        ws.write("settings.json", {"folder": {"id": "7", "name": "s"}, "project": "glass-and-notebook.kdenlive", "watching": False})
        ws.write("versions.json", [{"id": 1, "n": 1, "job": ws.job(), "path": "a.mp4", "sha256": "", "added": ""}])
        good = {name: f["sha1"] for name, f in json.loads(SAMPLE.read_text())["files"].items()}
        extra, less = {**good, "more.mp4": "1" * 40}, dict(list(good.items())[1:])
        for files in (extra, less, {**good, next(iter(good)): "2" * 40}):
            time.sleep(1.1)
            with mock.patch.object(worker, "snapshot", return_value=files), mock.patch.object(worker.engine, "Job") as job:
                worker.check(ws, mock.Mock(), "demo", json.loads(SAMPLE.read_text())["files"])
            job.assert_not_called()
            self.assertEqual(ws.report(ws.checks()[0])["code"], "sample-changed")

    def test_a_wrong_approved_video_stops_the_run(self):
        ws = mock.Mock(versions=lambda: [{"sha256": "0"}], read=lambda _: {"folder": {"id": "7"}})
        good = {name: f["sha1"] for name, f in json.loads(SAMPLE.read_text())["files"].items()}
        for files in ({}, dict(list(good.items())[1:])):          # nothing is downloaded if the list already differs
            with mock.patch.object(worker, "snapshot", return_value=files), mock.patch.object(worker, "add_version") as add, self.assertRaises(ProjectError):
                worker.demo(ws, mock.Mock())
            add.assert_not_called()
        with mock.patch.object(worker, "snapshot", return_value=good), mock.patch.object(worker, "add_version"), mock.patch.object(worker, "check") as check, self.assertRaises(ProjectError):
            worker.demo(ws, mock.Mock())
        check.assert_not_called()



class Inventory(unittest.TestCase):
    """Before the demo is connected to Box, and after any change there: nothing except the approved files may be visible."""

    def setUp(self):
        spec = importlib.util.spec_from_file_location("inventory", SAMPLE.with_name("inventory.py"))
        self.tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.tool)
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.files = {"day1/a.mp4": b"one", "day2/b.mp4": b"two", "p.kdenlive": b"three"}
        self.approved = {f: {"size": len(d), "sha1": hashlib.sha1(d).hexdigest()} for f, d in self.files.items()}
        for f, d in self.files.items():
            self.put(f"Sagit demo/{f}", d)
        (self.tmp / "trash").mkdir()

    def put(self, name, data=b"private"):
        (self.tmp / name).parent.mkdir(parents=True, exist_ok=True)
        (self.tmp / name).write_bytes(data)

    def look(self, folder="Sagit demo", extra=()):
        server = stand_in_box.make(self.tmp / folder, 0, self.tmp / "trash", [self.tmp / e for e in extra])
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return self.tool.inventory(self.tool.BoxStore(f"http://127.0.0.1:{server.server_port}", "1", retry=()), self.approved)

    def test_only_the_approved_files(self):
        lines, wrong, rules = self.look()
        self.assertEqual(wrong, [])
        self.assertEqual(len(rules), 1 + 3 + 3)           # the top level, three folders, three files
        self.assertFalse([r for r in rules if "*" in r or "trash" in r])

    def test_anything_else_stops_it(self):
        self.put("Sagit demo/day1/extra.mp4")
        self.assertEqual(self.look()[1], ["file that is not part of the demo: Sagit demo/day1/extra.mp4"])
        (self.tmp / "Sagit demo/day1/extra.mp4").unlink()
        self.put("Sagit Test Footage/job/VID_1.mp4")
        self.put("Get Started.pdf")
        self.assertEqual(len(self.look(extra=["Sagit Test Footage", "Get Started.pdf"])[1]), 4)
        self.put("trash/VID_9.mp4")
        self.assertEqual(self.look()[1], ["file in the Trash: VID_9.mp4"])

    def test_a_changed_or_missing_file_stops_it(self):
        self.put("Sagit demo/day1/a.mp4", b"ONE")
        (self.tmp / "Sagit demo/p.kdenlive").unlink()
        self.assertEqual(self.look()[1], ["file that differs from the approved one: Sagit demo/day1/a.mp4", "approved file that is missing: p.kdenlive"])

    def test_a_refused_list_is_not_called_empty(self):
        get = self.tool.BoxStore._get

        def refuse(box, path, *more, **options):
            if "trash" in path or "versions" in path:
                raise ProjectError("box-access", "refused")
            return get(box, path, *more, **options)
        with mock.patch.object(self.tool.BoxStore, "_get", refuse):
            lines, wrong, _ = self.look()
        self.assertEqual(wrong, [])
        self.assertIn("Trash: refused", lines)
        self.assertFalse([x for x in lines if "0 items" in x])

    def test_a_failure_is_not_an_empty_account(self):
        with self.assertRaises(ProjectError):
            self.tool.inventory(self.tool.BoxStore("http://127.0.0.1:9", "1", retry=()), self.approved)


if __name__ == "__main__":
    unittest.main()
