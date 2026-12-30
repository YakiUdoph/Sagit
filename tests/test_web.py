"""The private page: what it answers and, above all, what it refuses. Runs without Kdenlive or Box."""
import http.client
import json
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "sagit"))
import web  # noqa: E402
import worker  # noqa: E402
from project import ProjectError  # noqa: E402
from workspace import Workspace  # noqa: E402

ID, OLD = "20261228-100000", "20261228-090000"
SETTINGS = {"folder": {"id": "5", "name": "Test"}, "project": "a.kdenlive", "watching": False}


def shot(n, state):
    return {"n": n, "at": 30 * n, "start": 0, "length": 30, "clip": f"card/{n}.mp4", "state": state, "score": {"ssim": 0.2}}


class Page(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.ws = web.Handler.ws = Workspace(self.folder)
        self.ws.write("settings.json", SETTINGS)
        self.ws.write("versions.json", [{"id": 1, "n": 1, "job": "5/a.kdenlive", "path": "ok.mp4", "sha256": "x", "added": "2026-12-28T09:00:00Z"}])
        for i, states in ((OLD, ["repair"]), (ID, ["same", "repair", "unresolved"])):
            (self.ws.check_folder(i) / "media").mkdir(parents=True)
            self.ws.save_report({"id": i, "job": "5/a.kdenlive", "started": "2026-12-28T10:00:00Z", "trigger": "asked", "result": "repair", "project": "a.kdenlive",
                                 "version": {"id": 1, "n": 1}, "shots": [shot(n + 1, s) for n, s in enumerate(states)]})
        (self.ws.check_folder(ID) / "media/project.mp4").write_bytes(bytes(range(100)))
        self.started = self.enterContext(mock.patch.object(web.subprocess, "Popen", return_value=mock.Mock(poll=lambda: 0)))
        web.Handler.child = None
        server = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
        self.enterContext(mock.patch.object(web.Handler, "log_message"))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.port = server.server_port

    def ask(self, method, path, body=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request(method, path, body, {k.replace("_", "-"): v for k, v in headers.items()})
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, r.headers, data

    def post(self, path, data, **headers):
        status, _, body = self.ask("POST", path, json.dumps(data), **{"X_Sagit": "1", **headers})
        return status, json.loads(body)

    def test_page_and_safety_headers(self):
        for path, kind in (("/", "text/html"), ("/app.js", "javascript"), ("/style.css", "text/css"), ("/icon.svg", "image/svg"), ("/fonts/gabarito.woff2", "font/woff2"), ("/fonts/figtree.woff2", "font/woff2")):
            status, headers, body = self.ask("GET", path)
            self.assertEqual(status, 200)
            self.assertIn(kind, headers["Content-Type"])
            self.assertTrue(body)
            self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
            self.assertNotIn("unsafe", headers["Content-Security-Policy"])

    def test_only_listed_files_are_served(self):
        for path in ("/web.py", "/../web.py", "/static/app.js", "/settings.json", f"/media/{ID}/report.json", f"/media/{ID}/../report.json", f"/media/{ID}/..%2freport.json",
                     "/media/../settings.json/project.mp4", f"/media/{ID}/work", "/api/checks/..", "/api/checks/20261228-999999", "/api/", "/api/checks/%2e%2e"):
            self.assertEqual(self.ask("GET", path)[0], 404, path)

    def test_video_parts(self):
        path = f"/media/{ID}/project.mp4"
        self.assertEqual(self.ask("GET", path)[2], bytes(range(100)))
        for ask, status, data in (("bytes=10-19", 206, bytes(range(10, 20))), ("bytes=90-", 206, bytes(range(90, 100))), ("bytes=-5", 206, bytes(range(95, 100))),
                                  ("bytes=50-900", 206, bytes(range(50, 100))), ("bytes=200-", 416, b""), ("bytes=x", 200, bytes(range(100)))):
            r = self.ask("GET", path, Range=ask)
            self.assertEqual((r[0], r[2]), (status, data), ask)

    def test_requests_from_other_sites_are_refused(self):
        self.assertEqual(self.ask("POST", "/api/check", "{}")[0], 403)
        self.assertEqual(self.post("/api/check", {}, Sec_Fetch_Site="cross-site")[0], 403)
        self.started.assert_not_called()

    def test_bad_requests_are_refused(self):
        self.assertEqual(self.ask("POST", "/api/check", "x" * 10_001, X_Sagit="1")[0], 413)
        for body in ("[]", "{", "null", "\xff"):
            self.assertEqual(self.ask("POST", "/api/check", body.encode("latin-1"), X_Sagit="1")[0], 400)
        for change in ({"folder": "0"}, {"folder": "../5"}, {"folder": 5}, {"project": "../a.kdenlive"}, {"project": "/etc/a.kdenlive"}, {"project": "a.mp4"},
                       {"approved": "a.kdenlive"}, {"approved": "../../a.mp4"}, {"name": ""}, {"name": "x" * 301}):
            data = {"folder": "5", "name": "Test", "project": "a.kdenlive", "approved": "a.mp4", **change}
            self.assertIn(self.post("/api/setup", data)[0], (400, 409), change)
        self.assertEqual(self.ask("GET", "/api/box?folder=../5")[0], 400)
        self.started.assert_not_called()
        self.assertEqual(self.ws.read("settings.json"), SETTINGS)

    def test_repair_needs_approval_for_a_shot_that_has_a_match(self):
        for shots in ([], [3], [1], [9], ["2"], [True], "2", None):
            self.assertIn(self.post(f"/api/checks/{ID}/approve", {"shots": shots})[0], (400, 409), shots)
        self.assertEqual(self.post(f"/api/checks/{OLD}/approve", {"shots": [1]})[0], 409)          # not the newest check
        self.started.assert_not_called()
        self.assertNotIn("approval", self.ws.report(ID))
        self.assertEqual(self.post(f"/api/checks/{ID}/approve", {"shots": [2]})[0], 202)
        self.assertEqual(self.ws.report(ID)["approval"]["shots"], [2])
        self.assertEqual(self.started.call_args[0][0][-2:], ["repair", ID])

    def test_worker_refuses_a_repair_without_approval(self):
        with self.assertRaisesRegex(ProjectError, "no longer available"):
            worker.repair(self.ws, mock.Mock(), ID)

    def test_keeping_a_change(self):
        self.assertEqual(self.post(f"/api/checks/{ID}/keep", {"shots": [1]})[0], 409)
        self.assertEqual(self.post(f"/api/checks/{ID}/keep", {"shots": [2]})[0], 200)
        self.assertEqual(self.ws.report(ID)["result"], "unresolved")
        self.assertEqual(self.post(f"/api/checks/{ID}/keep", {"shots": [3]})[0], 200)
        self.assertEqual(self.ws.report(ID)["result"], "clean")
        self.assertEqual([k[4] for k in self.ws.read("kept.json")], ["card/2.mp4", "card/3.mp4"])

    def test_another_project_starts_with_its_own_versions_and_checks(self):
        state = json.loads(self.ask("GET", "/api/state")[2])
        self.assertEqual((len(state["versions"]), len(state["checks"])), (1, 2))
        self.assertEqual(self.post("/api/setup", {"folder": "5", "name": "Test", "project": "b.kdenlive", "approved": "b.mp4"})[0], 202)
        state = json.loads(self.ask("GET", "/api/state")[2])
        self.assertEqual((state["versions"], state["checks"]), ([], []))
        self.assertEqual(self.post("/api/setup", {"folder": "5", "name": "Test", "project": "a.kdenlive", "approved": "ok.mp4"})[0], 200)      # going back
        state = json.loads(self.ask("GET", "/api/state")[2])
        self.assertEqual((len(state["versions"]), len(state["checks"])), (1, 2))

    def test_the_editor_says_what_an_export_is(self):
        report = self.ws.report(ID)
        report["shots"][2]["search"] = {"exports": {"nb-approved.mp4": {"why": "its name", "sha256": "abc", "known": None}}}
        self.ws.save_report(report)
        path = f"/api/checks/{ID}/export"
        for data in ({"clip": "other.mp4", "choice": "export"}, {"clip": "nb-approved.mp4", "choice": "x"}, {"clip": "nb-approved.mp4"}, {"choice": "export"}):
            self.assertEqual(self.post(path, {"sha256": "zzz", **data})[0], 400, data)
        self.assertIsNone(self.ws.read("exports.json"))
        for choice in ("export", "footage"):
            self.assertEqual(self.post(path, {"clip": "nb-approved.mp4", "choice": choice})[1]["exports"], {"abc": choice})
        self.assertEqual(self.ws.known_videos(), {"x": "approved", "abc": "footage"})

    def test_watching_shows_only_real_events(self):
        def watch():
            return json.loads(self.ask("GET", "/api/state")[2])["watch"]
        answer = mock.Mock(returncode=0, stdout='{"data":{"enabled":true,"name":"sagit-look","next_run_at":"2026-12-28T11:17:00Z"}}')
        with mock.patch.object(web.shutil, "which", return_value="x"), mock.patch.object(web.subprocess, "run", return_value=answer) as asked:
            self.assertEqual(watch(), {"on": False, "last": None, "look": None, "looks": [], "next": None})
            asked.assert_not_called()
            self.ws.write("seen.json", {"job": "5/other.kdenlive", "at": "2026-12-28T10:00:01Z", "files": {}})
            self.assertIsNone(watch()["last"])                  # another project's look says nothing about this one
            self.ws.write("seen.json", {"job": "5/a.kdenlive", "at": "2026-12-28T10:00:01Z", "files": {}})
            self.ws.write("settings.json", {**SETTINGS, "watching": True})
            web.Handler.plan = 0, None
            self.assertEqual((watch()["last"], watch()["next"]), ("2026-12-28T10:00:01Z", "2026-12-28T11:17:00Z"))
            self.assertEqual(asked.call_count, 1)               # Fly.io is not asked again for every request
            answer.stdout = '{"data":{"enabled":false,"next_run_at":null}}'
            web.Handler.plan = 0, None
            self.assertIsNone(watch()["next"])

    def look(self, files):
        self.ws.write("settings.json", {**SETTINGS, "watching": True})
        with mock.patch.object(worker, "BoxStore"), mock.patch.object(worker, "snapshot", return_value=files), mock.patch.object(worker, "check") as check:
            worker.look(self.ws, mock.Mock())
        return self.ws.look(), check.call_args and check.call_args[1]["because"]

    def test_a_scheduled_look_says_why_it_started_a_check(self):
        files = {"a.kdenlive": "1", "card/2.mp4": "2", "notes.txt": "3"}
        look, because = self.look(files)
        self.assertEqual((look["started_check"], because), (True, []))              # the first look at this project
        self.ws.write("seen.json", {"job": "5/a.kdenlive", "at": "2026-12-28T10:00:01Z", "files": files})
        look, because = self.look({**files, "notes.txt": "4"})
        self.assertEqual((look["started_check"], look["changed"], because), (False, ["notes.txt"], None))
        look, because = self.look({**files, "card/2.mp4": "5", "new.mp4": "6"})
        self.assertEqual((look["started_check"], because), (True, ["card/2.mp4"]))

    def test_the_page_shows_the_looks_that_were_really_made(self):
        def look(hour, files):
            with mock.patch.object(worker, "now", return_value=f"2026-12-28T{hour:02}:17:03Z"):
                self.look(files)
        look(9, {"a.kdenlive": "1"})
        self.ws.write("seen.json", {"job": "5/a.kdenlive", "at": "2026-12-28T09:17:03Z", "files": {"a.kdenlive": "1"}})
        look(10, {"a.kdenlive": "1"})
        look(11, {"a.kdenlive": "2"})
        self.assertEqual([(x["at"][11:13], x["started_check"], x["because"]) for x in self.ws.looks()], [("09", True, []), ("10", False, []), ("11", True, ["a.kdenlive"])])
        for hour in range(12, 24):
            look(hour, {"a.kdenlive": "2"})
        self.assertLessEqual(len(json.loads(self.ask("GET", "/api/state")[2])["watch"]["looks"]), 24)
        self.ws.write("settings.json", {**SETTINGS, "project": "other.kdenlive"})
        self.assertEqual(self.ws.looks(), [])                   # another project's looks say nothing about this one

    def test_a_full_disk_is_explained(self):
        full = OSError(28, "No space left on device")
        with mock.patch.object(Workspace, "write", side_effect=full):
            status, body = self.post(f"/api/checks/{ID}/approve", {"shots": [2]})
        self.assertEqual((status, body["error"][:22]), (507, "Sagit's disk is full, "))
        self.started.assert_not_called()
        with mock.patch.object(worker, "BoxStore"), mock.patch.object(worker, "snapshot", side_effect=full), mock.patch.object(worker.time, "time", return_value=0):
            worker.check(self.ws, mock.Mock(), "asked")
        self.assertEqual(self.ws.report(self.ws.checks()[0])["code"], "disk")

    def test_one_job_at_a_time(self):
        self.assertEqual(self.post("/api/check", {})[0], 202)
        web.Handler.child = mock.Mock(poll=lambda: None)
        self.assertEqual(self.post("/api/check", {})[0], 409)
        self.assertEqual(self.started.call_count, 1)

    def test_an_interrupted_job_is_not_shown_as_running(self):
        worker.Status(self.ws, "check")
        status = json.loads(self.ask("GET", "/api/state")[2])["status"]
        self.assertFalse(status["running"])
        self.assertIn("interrupted", status["problem"])

    def test_download_only_after_a_repair_and_only_unchanged(self):
        self.assertEqual(self.ask("GET", f"/download/{ID}")[0], 410)
        files = self.ws.check_folder(ID) / "work/files"
        files.mkdir(parents=True)
        (files / "a-repaired.kdenlive").write_text("good")
        report = self.ws.report(ID)
        report["repaired"] = {"file": "a-repaired.kdenlive", "sha256": web.engine.sha256(files / "a-repaired.kdenlive"), "media": []}
        self.ws.save_report(report)
        self.assertEqual(self.ask("GET", f"/download/{ID}")[0], 200)
        (files / "a-repaired.kdenlive").write_text("changed")
        self.assertEqual(self.ask("GET", f"/download/{ID}")[0], 410)


if __name__ == "__main__":
    unittest.main()
