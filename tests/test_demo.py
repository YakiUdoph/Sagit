"""The public demo: what a visitor can't do, and the limits. Runs without Kdenlive or Box."""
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
import test_web  # noqa: E402
import worker  # noqa: E402
from project import ProjectError  # noqa: E402
from workspace import Workspace  # noqa: E402

SAMPLE = HERE.parent / "demo" / "files.json"


class Visitor(unittest.TestCase):
    ask = test_web.Page.ask

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.dict(os.environ, SAGIT_SAMPLE=str(SAMPLE), SAGIT_BOX_FOLDER="7", SAGIT_BOX_URL="http://127.0.0.1:9"))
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
        self.assertEqual((settings["folder"]["id"], settings["project"]), ("7", "glass-and-notebook.kdenlive"))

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
        ws.save_report({"id": test_web.ID, "job": ws.job(), "started": "", "trigger": "demo", "result": "repair", "project": "p", "version": {"id": 1, "n": 1}, "shots": [test_web.shot(1, "repair")]})
        for path in (f"/api/checks/{test_web.ID}", f"/media/{test_web.ID}/project.mp4"):
            self.assertEqual(self.ask("GET", path, Cookie=a)[0], 200)
            for other in ("", "sagit=" + "0" * 32, "sagit=../" + a.split("=")[1]):
                self.assertEqual(self.ask("GET", path, Cookie=other)[0], 404)
        self.assertEqual(self.post(f"/api/checks/{test_web.ID}/approve", {"shots": [1]})[0], 404)
        self.assertEqual(self.post(f"/api/checks/{test_web.ID}/approve", {"shots": [1]}, a)[0], 202)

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
        ws = mock.Mock(versions=lambda: [{"sha256": "0"}])
        with mock.patch.object(worker, "add_version"), mock.patch.object(worker, "check") as check, self.assertRaises(ProjectError):
            worker.demo(ws, mock.Mock())
        check.assert_not_called()


if __name__ == "__main__":
    unittest.main()
