"""Fast checks that need no video, Sprite, Box or AI account. Run: python tests/test_engine.py"""
import hashlib
import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "sagit"))
import box
import compare
import engine
import planner
from project import ProjectError, safe_path

DATA = bytes(range(256)) * 700
TREE = {"5": [("folder", "6", "card1", b""), ("file", "7", "a.kdenlive", b"x")], "6": [("file", "8", "VID.mp4", DATA), ("file", "9", "bad.mp4", b"abc")]}


NEED = {"start_frame": 0, "length_frames": 10}


class FakeBox(BaseHTTPRequestHandler):
    fail = 0

    def log_message(self, *a):
        pass

    def do_GET(self):
        part = self.path.split("?")[0].split("/")
        if part[1] != "2.0" or part[3] == "403":
            return self.send_error(403)
        if FakeBox.fail:
            FakeBox.fail -= 1
            return self.send_error(500)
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

    def test_brief_failures_are_retried(self):
        with mock.patch.object(box, "RETRY", (0, 0, 0)):
            FakeBox.fail = 3
            self.assertEqual(len(box.BoxStore(self.url, "5").list()), 2)
            FakeBox.fail = 4
            with self.assertRaisesRegex(ProjectError, "Try again in a few minutes"):
                box.BoxStore(self.url, "5").list()
        self.assertEqual(FakeBox.fail, 0)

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
    def __init__(self, answer):
        self.answer, self.seen = answer, []

    def suggest(self, need, rows, private):
        self.seen.append(planner.table(need, rows))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


class Search(unittest.TestCase):
    """The planner may suggest anything. Only full measurements may accept a clip."""

    def search(self, plan, looks, quick=None, known=None, shots=1, frames=None):
        """looks: file -> picture number. The approved shot is picture 1. quick: file -> what the quick look shows instead.
        known: file -> what Sagit knows about it. frames: file -> its length."""
        rng = np.random.default_rng(1)
        pictures = {n: rng.integers(0, 255, (1, 240, 135), dtype=np.uint8).repeat(10, 0) for n in range(9)}
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for f in looks:
            (tmp / "src" / f).parent.mkdir(parents=True, exist_ok=True)
            (tmp / "src" / f).write_text(f if f.endswith(".kdenlive") else f"video {f}")
        job = engine.Job.__new__(engine.Job)
        job.store, job.name, job.folder, job.planner = engine.LocalStore(tmp / "src"), "secret.kdenlive", tmp / "job", plan
        job.tell, job.sums, job.seconds, job.scores = (lambda what, **facts: None), {}, {}, [{"ssim": 0.1}]
        job.project = mock.Mock(shots=[{"at": 0, "start": 0, "length": 10, "clip": "1"}], clips={"1": {"path": "card2/ACME.mp4", "proxy": "proxy/p.mkv"}, **{f"u{i}": {"path": f, "proxy": None} for i, f in enumerate(self.used)}},
                                length=300, fps=30.0)
        job.project.shots += [{}] * (shots - 1)
        job.approved_path = "approved.mp4"
        job.known = {hashlib.sha256(f"video {f}".encode()).hexdigest(): what for f, what in (known or {}).items()}
        job.approved_frames = pictures[1]
        self.rendered = []

        def show(table):
            def f(p, *a):
                name = p.relative_to(tmp / "job/files").as_posix()
                if table is looks:
                    self.rendered.append(name)
                return pictures[table[name]] if table[name] is not None else None
            return f
        with mock.patch.object(engine, "check_video", lambda p: None), mock.patch.object(engine, "quick_look", lambda *a: None if (v := show({**looks, **(quick or {})})(*a)) is None else v[:3]), \
                mock.patch.object(engine, "render_clip", show(looks)), \
                mock.patch.object(engine, "probe", lambda p: {"frames": (frames or {}).get(p.relative_to(tmp / "job/files").as_posix(), 90), "fps": 30.0}):
            return job.search(0)

    used = ()
    LOOKS = {"card1/ACME.mp4": 1, "card1/other.mp4": 3, "card2/ACME.mp4": 2}

    def test_without_a_model(self):
        r = self.search(None, self.LOOKS)
        self.assertEqual((r["match"], r["note"]), ("card1/ACME.mp4", None))

    def test_the_right_clip_is_found_last_among_many(self):
        r = self.search(None, {**{f"a/{i:03}.mp4": 3 + i % 6 for i in range(150)}, "card2/ACME.mp4": 2, "z/9.mp4": 1})
        self.assertEqual((r["match"], len(self.rendered), len(r["quick"])), ("z/9.mp4", engine.BEST, 151))

    def test_answer_cannot_decide(self):
        for answer in (["clip-2"], ["match", "../../etc/passwd", 7, None, {"match": "clip-2"}], ["clip-3"]):
            r = self.search(Scripted(answer), self.LOOKS)
            self.assertEqual(r["match"], "card1/ACME.mp4")
            r = self.search(Scripted(answer), {k: v for k, v in self.LOOKS.items() if v != 1})
            self.assertIsNone(r["match"])

    def test_a_good_quick_look_is_not_enough(self):
        r = self.search(None, {"card1/ACME.mp4": 4, "card2/ACME.mp4": 2}, quick={"card1/ACME.mp4": 1})
        self.assertEqual(r["quick"], {"card1/ACME.mp4": 1.0})
        self.assertIsNone(r["match"])

    def test_a_second_copy_blocks_the_match(self):
        r = self.search(Scripted(["clip-1"]), {**self.LOOKS, "card3/copy.mp4": 1})
        self.assertIsNone(r["match"])
        self.assertIn("equally well", r["why"])

    def test_more_close_clips_than_can_be_rendered(self):
        r = self.search(None, {**{f"a/{i}.mp4": 3 for i in range(9)}, "card2/ACME.mp4": 2, "z.mp4": 1}, quick={f"a/{i}.mp4": 1 for i in range(9)})
        self.assertIsNone(r["match"])

    def test_limits_never_end_in_a_guess(self):
        for limit, value in (("MAX_QUICK", 1), ("QUICK_SECONDS", -1), ("MAX_SECONDS", -1), ("MAX_FOLDERS", 2)):
            with mock.patch.object(engine, limit, value):
                self.assertIsNone(self.search(None, self.LOOKS)["match"], limit)

    def test_unreadable_clips_are_reported(self):
        r = self.search(None, {**self.LOOKS, "bad.mp4": None})
        self.assertEqual((r["match"], r["unusable"]), ("card1/ACME.mp4", {"bad.mp4": "couldn't be read"}))

    def test_an_approved_version_is_never_offered(self):
        r = self.search(None, {"card1/other.mp4": 3, "card2/ACME.mp4": 2, "take.mp4": 1}, known={"take.mp4": "approved"})
        self.assertIsNone(r["match"])
        self.assertIn("finished export", r["unusable"]["take.mp4"])
        self.assertEqual((r["exports"]["take.mp4"]["known"], r["ask"], self.rendered), ("approved", [], ["card1/other.mp4"]))

    def test_a_possible_export_is_never_chosen_but_the_editor_is_asked(self):
        files = {"card1/other.mp4": 3, "card2/ACME.mp4": 2, "notebook-approved.mp4": 1}
        r = self.search(None, files)
        self.assertEqual((r["match"], r["ask"]), (None, ["notebook-approved.mp4"]))
        self.assertIn("may be a finished export", r["why"])
        self.assertEqual(r["exports"]["notebook-approved.mp4"]["why"], 'its name contains "approved"')
        r = self.search(None, files, known={"notebook-approved.mp4": "footage"})          # the editor decided
        self.assertEqual((r["match"], r["exports"]["notebook-approved.mp4"]["known"]), ("notebook-approved.mp4", "footage"))
        r = self.search(None, files, known={"notebook-approved.mp4": "export"})
        self.assertEqual((r["match"], r["ask"]), (None, []))

    def test_a_possible_export_that_ties_with_footage(self):
        files = {**self.LOOKS, "ACME-final.mp4": 1}
        r = self.search(None, files)
        self.assertEqual((r["match"], r["ask"]), (None, ["ACME-final.mp4"]))
        self.assertEqual(self.search(None, files, known={"ACME-final.mp4": "export"})["match"], "card1/ACME.mp4")
        self.assertIn("equally well", self.search(None, files, known={"ACME-final.mp4": "footage"})["why"])

    def test_a_possible_export_that_looks_different_takes_no_place(self):
        r = self.search(None, {**self.LOOKS, "a.mp4": 4, "b.mp4": 5, "final.mp4": 6, "secret.mp4": 7, "secret.kdenlive": None})
        self.assertEqual((r["match"], len(self.rendered)), ("card1/ACME.mp4", 3))
        self.assertFalse({"final.mp4", "secret.mp4"} & set(self.rendered))
        self.assertEqual(r["exports"]["secret.mp4"]["why"], "it is named after secret.kdenlive")

    def test_a_video_as_long_as_the_project_may_be_an_export(self):
        r = self.search(None, self.LOOKS, shots=5, frames={"card1/ACME.mp4": 300})
        self.assertEqual((r["match"], r["exports"]["card1/ACME.mp4"]["why"]), (None, "it is exactly as long as your project"))
        self.assertEqual(self.search(None, self.LOOKS, shots=1, frames={"card1/ACME.mp4": 300})["match"], "card1/ACME.mp4")

    def test_a_clip_the_project_uses_is_footage_whatever_its_name(self):
        self.used = ("final.mp4",)
        files = {"card1/other.mp4": 3, "card2/ACME.mp4": 2, "final.mp4": 1}
        self.assertEqual(self.search(None, files)["match"], "final.mp4")
        self.assertEqual(self.search(None, files, known={"final.mp4": "approved"})["match"], "final.mp4")
        self.assertIsNone(self.search(None, files, known={"final.mp4": "export"})["match"])

    def test_possible_exports_are_not_sent_to_the_model(self):
        plan = Scripted(["clip-1"])
        self.search(plan, {**self.LOOKS, "zz-final.mp4": 4})
        self.assertNotIn("clip-4", plan.seen[0])

    def test_names_that_do_and_do_not_look_like_exports(self):
        for name in ("notebook-approved.mp4", "Client Final v2.mov", "TripFinal.mp4", "out/EXPORT_01.mp4", "garden.mp4", "garden_v3.mp4"):
            self.assertIsNotNone(engine.export_hint(name, ["cuts/garden.kdenlive"]), name)
        for name in ("VID_0002.mp4", "finale.mp4", "gardening.mp4", "approved/VID_1.mp4", "unapprovedish.mp4", "IMG 0012.MOV"):
            self.assertIsNone(engine.export_hint(name, ["cuts/garden.kdenlive"]), name)

    def test_scores_are_never_rounded_up(self):
        self.assertEqual([engine.two(x) for x in (0.7496, 0.75, 0.29, 0.9999, 1, 0)], ["0.74", "0.75", "0.29", "0.99", "1.00", "0.00"])
        why = self.search(None, self.LOOKS)["why"]
        self.assertRegex(why, r"^Score \d\.\d\d is above 0\.75, and \d\.\d\d ahead of the next-best clip\.$")

    def test_proxies_and_the_approved_video_are_not_candidates(self):
        r = self.search(None, {**self.LOOKS, "proxy/p.mkv": 1, "approved.mp4": 1})
        self.assertEqual(r["match"], "card1/ACME.mp4")
        self.assertNotIn("proxy/p.mkv", r["quick"])

    def test_model_unavailable(self):
        r = self.search(Scripted(planner.PlannerUnavailable("limit")), self.LOOKS)
        self.assertEqual(r["match"], "card1/ACME.mp4")
        self.assertIn("its own order", r["note"])

    def test_request_limits(self):
        usage = Path(self.enterContext(tempfile.TemporaryDirectory())) / "usage.json"
        g, now = planner.Gemini(base="http://127.0.0.1:9", usage_file=usage, per_day=20), time.time()
        for past, words in (([], "no usable answer"), ([now] * g.per_minute, "minute"), ([now - 3600] * 20, "today"), ([now - 90000] * 20, "no usable answer")):
            usage.write_text(json.dumps(past))
            with self.assertRaisesRegex(planner.PlannerUnavailable, words):
                g.suggest(NEED, [], [])
        self.assertEqual(g.requests, 2)

    def test_no_real_names_reach_the_planner(self):
        plan = Scripted(["clip-1"])
        self.search(plan, self.LOOKS)
        for name in ("acme", "card1", "secret", "other.mp4"):
            self.assertNotIn(name, plan.seen[0].lower())
        self.assertIn("SAME NAME", plan.seen[0])
        with self.assertRaises(planner.PlannerUnavailable):
            planner.check_private('{"x": "Acme.mp4"}', ["card2/ACME.mp4"])
        planner.check_private(plan.seen[0], ["folder/clip.mp4"])      # our own words, not a leak


class Frames(unittest.TestCase):
    def test_reading_from_the_middle_with_an_audio_track(self):
        v = Path(self.enterContext(tempfile.TemporaryDirectory())) / "v.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=270x480:r=30:d=4", "-f", "lavfi", "-i", "sine=d=4",
                        "-pix_fmt", "yuv420p", str(v)], check=True)
        every, part = compare.read_frames(v), compare.read_frames(v, 40, 50)
        self.assertEqual((len(every), len(part)), (120, 50))
        self.assertTrue((part == every[40:90]).all())
        shape = mock.Mock(width=270, height=480, fps=30.0)
        got = engine.quick_look(v, {"start": 40, "length": 50}, shape)
        self.assertTrue((abs(got.astype(int) - every[[40, 65, 89]]) <= 2).all())
        self.assertIsNotNone(engine.quick_look(v, {"start": 0, "length": 120}, shape))
        self.assertIsNone(engine.quick_look(v, {"start": 40, "length": 81}, shape))
        self.assertEqual(engine.why_no_frames(v, {"start": 40, "length": 90}, shape), "too short for this shot (it ends at 4.0 s, the shot needs it up to 4.3 s)")
        self.assertIn("too short", engine.why_no_frames(v, {"start": 40, "length": 81}, shape))
        broken = v.with_name("broken.mp4")
        broken.write_bytes(v.read_bytes()[:3000])
        self.assertIsNone(engine.quick_look(broken, {"start": 0, "length": 50}, shape))
        self.assertEqual(engine.why_no_frames(broken, {"start": 0, "length": 50}, shape), "couldn't be read")


class Videos(unittest.TestCase):
    def test_a_playlist_named_mp4_is_refused(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (tmp / "a.mp4").write_text("#EXTM3U\nhttp://sprite.internal/v1/gateway\n")
        with self.assertRaises(ProjectError):
            engine.check_video(tmp / "a.mp4")
        for good in (b"\0\0\0\x20ftypisom", b"\x1a\x45\xdf\xa3" + b"\0" * 9):
            (tmp / "a.mp4").write_bytes(good)
            engine.check_video(tmp / "a.mp4")


class Paths(unittest.TestCase):
    def test_paths(self):
        self.assertEqual(safe_path("/home/me/job/card1/a.mp4", "/home/me/job"), "card1/a.mp4")
        self.assertEqual(safe_path("C:\\job\\a.mp4", "C:/job"), "a.mp4")
        for bad in ("../a", "a/../../b", "/etc/passwd", "http://x/a", "concat:a|b", "~/a", "", "a\nb", "C:/x/a.mp4", "-i"):
            with self.assertRaises(ProjectError):
                safe_path(bad, "/home/me/job")


unittest.main()
