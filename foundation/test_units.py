"""Fast checks that need no video, Sprite, Box or AI account. Run: python test_units.py"""
import hashlib
import json
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

import numpy as np

import box
import compare
import planner
import sagit
from project import ProjectError, safe_path

DATA = bytes(range(256)) * 700
TREE = {"5": [("folder", "6", "card1", b""), ("file", "7", "a.kdenlive", b"x")], "6": [("file", "8", "VID.mp4", DATA), ("file", "9", "bad.mp4", b"abc")]}


NEED = {"start_frame": 0, "length_frames": 10}


class FakeBox(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        part = self.path.split("?")[0].split("/")
        if part[1] != "2.0" or part[3] == "403":
            return self.send_error(403)
        if part[2] == "folders":
            rows = [{"type": t, "id": i, "name": n, "size": len(d), "sha1": hashlib.sha1(d).hexdigest() if n != "bad.mp4" else "0" * 40}
                    for t, i, n, d in TREE[part[3]]]
            body, code, head = json.dumps({"entries": rows, "total_count": len(rows)}).encode(), 200, {}
        else:
            data = next(d for v in TREE.values() for t, i, n, d in v if i == part[3])
            a, b = map(int, self.headers["Range"][6:].split("-"))
            body, code = data[a:b + 1], 206
            head = {"Content-Range": f"bytes {a}-{a + len(body) - 1}/{len(data)}"}
        self.send_response(code)
        for k, v in {**head, "Content-Length": len(body)}.items():
            self.send_header(k, str(v))
        self.end_headers()
        self.wfile.write(body)


class Box(unittest.TestCase):
    def setUp(self):
        self.server = HTTPServer(("127.0.0.1", 0), FakeBox)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def test_list_and_download_in_parts(self):
        s = box.BoxStore(self.url, "5")
        self.assertEqual([e["name"] for e in s.list()], ["card1", "a.kdenlive"])
        with mock.patch.object(box, "PART", 50_000):
            s.fetch("card1/VID.mp4", self.tmp / "v")
        self.assertEqual((self.tmp / "v").read_bytes(), DATA)
        self.assertGreaterEqual(s.calls, 5)

    def test_wrong_checksum_is_refused(self):
        with self.assertRaises(ProjectError):
            box.BoxStore(self.url, "5").fetch("card1/bad.mp4", self.tmp / "v")
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_missing_file(self):
        with self.assertRaises(FileNotFoundError):
            box.BoxStore(self.url, "5").fetch("card1/none.mp4", self.tmp / "v")

    def test_access_denied(self):
        with self.assertRaises(ProjectError) as e:
            box.BoxStore(self.url, "403").list()
        self.assertEqual(e.exception.code, "box-access")

    def test_whole_account_is_refused(self):
        with self.assertRaises(ProjectError):
            box.BoxStore(self.url, "0")


class Scripted:
    def __init__(self, *actions):
        self.actions, self.seen = list(actions), []

    def next(self, need, events, private):
        self.seen.append(json.dumps([need, events]))
        a = self.actions.pop(0) if self.actions else {"tool": "stop"}
        if isinstance(a, Exception):
            raise a
        return a


class Search(unittest.TestCase):
    """The planner may suggest anything. Only measurements may accept a clip."""

    def search(self, plan, looks):
        """looks: file -> picture number. The approved shot is picture 1."""
        rng = np.random.default_rng(1)
        pictures = {n: rng.integers(0, 255, (1, 240, 135), dtype=np.uint8).repeat(10, 0) for n in range(9)}
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for f in looks:
            (tmp / "src" / f).parent.mkdir(parents=True, exist_ok=True)
            (tmp / "src" / f).write_text(f)
        job = sagit.Job.__new__(sagit.Job)
        job.store, job.name, job.folder, job.planner = sagit.LocalStore(tmp / "src"), "secret.kdenlive", tmp / "job", plan
        job.log, job.sums, job.seconds, job.scores = (lambda *a: None), {}, {}, [{"ssim": 0.1}]
        job.project = mock.Mock(shots=[{"at": 0, "start": 0, "length": 10, "clip": "1"}], clips={"1": {"path": "card2/ACME.mp4", "proxy": "proxy/p.mkv"}})
        job.approved_path = "approved.mp4"
        job.approved_frames = pictures[1]
        with mock.patch.object(sagit, "probe", lambda p: {"frames": 10 + len(p.parent.name) * 0}), \
                mock.patch.object(sagit, "render_clip", lambda p, *a: pictures[looks[p.relative_to(tmp / "job/files").as_posix()]]):
            return job.search(0)

    LOOKS = {"card1/ACME.mp4": 1, "card1/other.mp4": 3, "card2/ACME.mp4": 2}

    def test_fixed_order(self):
        r = self.search(planner.FixedOrder(), self.LOOKS)
        self.assertEqual(r["match"], "card1/ACME.mp4")

    def test_answer_cannot_decide(self):
        r = self.search(Scripted({"tool": "match", "target": "clip-1"}, {"tool": "stop", "target": "clip-1", "match": "clip-1"}), self.LOOKS)
        self.assertIsNone(r["match"])
        self.assertIsNone(self.search(Scripted({"tool": "list_folder", "target": "../.."}, {"tool": "test_clip", "target": "card1/ACME.mp4"},
                                               {"tool": "run", "target": "rm -rf /"}), self.LOOKS)["match"])

    def test_endless_answers_stop_at_the_limit(self):
        r = self.search(Scripted(*[{"tool": "list_folder", "target": "folder-1"}] * 99), self.LOOKS)
        self.assertEqual((r["match"], r["planner_steps"]), (None, sagit.MAX_CALLS))

    def test_twin_the_planner_never_tried_blocks_the_match(self):
        r = self.search(Scripted({"tool": "test_clip", "target": "clip-1"}),
                        {**self.LOOKS, "card3/copy.mp4": 1})
        self.assertIsNone(r["match"])
        self.assertIn("equally well", r["why"])

    def test_proxies_and_the_approved_video_are_not_candidates(self):
        r = self.search(planner.FixedOrder(), {**self.LOOKS, "proxy/p.mkv": 1, "approved.mp4": 1})
        self.assertEqual(r["match"], "card1/ACME.mp4")
        self.assertNotIn("proxy/p.mkv", r["tested"])

    def test_model_unavailable_uses_fixed_order(self):
        r = self.search(Scripted(planner.PlannerUnavailable("limit")), self.LOOKS)
        self.assertEqual(r["match"], "card1/ACME.mp4")
        self.assertIn("fixed order", r["note"])

    def test_request_limits(self):
        usage = Path(self.enterContext(tempfile.TemporaryDirectory())) / "usage.json"
        g = planner.Gemini(base="http://127.0.0.1:9", usage_file=usage, per_day=20)
        for _ in range(g.PER_SEARCH):
            with self.assertRaisesRegex(planner.PlannerUnavailable, "no usable answer"):
                g.next(NEED, [], [])
        with self.assertRaisesRegex(planner.PlannerUnavailable, "allowance"):
            g.next(NEED, [], [])
        now = time.time()
        for past, words in (([now] * g.PER_MINUTE, "minute"), ([now - 3600] * 20, "today")):
            usage.write_text(json.dumps(past))
            g.start()
            with self.assertRaisesRegex(planner.PlannerUnavailable, words):
                g.next(NEED, [], [])
        usage.write_text(json.dumps([now - 90000] * 20))
        g.start()
        with self.assertRaisesRegex(planner.PlannerUnavailable, "no usable answer"):
            g.next(NEED, [], [])

    def test_no_real_names_reach_the_planner(self):
        plan = Scripted({"tool": "test_clip", "target": "clip-1"})
        self.search(plan, self.LOOKS)
        for name in ("acme", "card1", "secret", "other"):
            self.assertNotIn(name, " ".join(plan.seen).lower())
        need, events = json.loads(plan.seen[-1])
        self.assertIn("SAME NAME", planner.table(need, events))
        with self.assertRaises(planner.PlannerUnavailable):
            planner.check_private('{"x": "Acme.mp4"}', ["card2/ACME.mp4"])


class Frames(unittest.TestCase):
    def test_reading_from_the_middle_with_an_audio_track(self):
        v = Path(self.enterContext(tempfile.TemporaryDirectory())) / "v.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=270x480:r=30:d=4", "-f", "lavfi", "-i", "sine=d=4",
                        "-pix_fmt", "yuv420p", str(v)], check=True)
        every, part = compare.read_frames(v), compare.read_frames(v, 40, 50)
        self.assertEqual((len(every), len(part)), (120, 50))
        self.assertTrue((part == every[40:90]).all())


class Paths(unittest.TestCase):
    def test_paths(self):
        self.assertEqual(safe_path("/home/me/job/card1/a.mp4", "/home/me/job"), "card1/a.mp4")
        self.assertEqual(safe_path("C:\\job\\a.mp4", "C:/job"), "a.mp4")
        for bad in ("../a", "a/../../b", "/etc/passwd", "http://x/a", "concat:a|b", "~/a", "", "a\nb", "C:/x/a.mp4", "-i"):
            with self.assertRaises(ProjectError):
                safe_path(bad, "/home/me/job")


unittest.main()
