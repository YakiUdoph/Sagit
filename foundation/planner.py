"""Chooses what to look at next. It never sees names or pictures, and never decides a match."""
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

TOOLS = ("list_folder", "inspect_clip", "test_clip", "stop")


class PlannerUnavailable(Exception):
    pass


class FixedOrder:
    """No AI model: same name first, then clips with the current clip's length, then the rest."""

    def next(self, need, events, private):
        seen = {(e["tool"], e["target"]) for e in events}
        rows = [r for e in events if e["tool"] == "list_folder" and isinstance(e["result"], list) for r in e["result"]]
        for r in rows:
            if "folder" in r and ("list_folder", r["folder"]) not in seen:
                return {"tool": "list_folder", "target": r["folder"]}
        todo = [r for r in rows if "clip" in r and not r["is_current_clip"] and ("test_clip", r["clip"]) not in seen]
        if not todo:
            return {"tool": "stop"}
        return {"tool": "test_clip", "target": min(todo, key=lambda r: not r["same_name_as_expected"])["clip"]}


INSTRUCTIONS = """You help find which video clip belongs in one shot of an edit. The clip there now is wrong.
You get a table of clips with hints and results so far. Reply with the next 1 to 3 steps, best first.
Steps run in order and stop as soon as a clip passes.
test_clip TARGET: measure a clip against the approved shot. It also checks the length. Use this for nearly every step.
inspect_clip TARGET: only read length and size. Rarely needed.
list_folder TARGET: open a folder that is not opened yet.
stop: give up, only when no clip is left with status "not tested".
How to choose: a wrong clip usually replaced one with the SAME NAME in another folder, so test such clips first.
Next, a likely renamed copy. Then clips filmed 0 days from the other shots. Clips already used for another shot are unlikely. Weigh the hints together.
Then prefer clips that are not from the folder of the wrong clip. A score near 0.4 means a similar scene but the wrong clip;
near 0.1 means unrelated. Only choose clips with status "not tested". You do not decide matches; measurements do."""


def table(need, events):
    """What the model sees: one row per clip, with hints in words. Labels only."""
    clips, folders = {}, {}
    for e in events:
        if e["tool"] == "list_folder" and isinstance(e["result"], list):
            folders[e["target"]] = "opened"
            for r in e["result"]:
                if "folder" in r:
                    folders.setdefault(r["folder"], "not opened")
                    continue
                hints = [w for k, w in (("same_name_as_expected", "SAME NAME as the wrong clip"),
                                        ("same_folder_as_current_clip", "same folder as the wrong clip")) if r[k]]
                if r.get("name_contains") and not r["same_name_as_expected"]:
                    hints.append("LIKELY RENAMED COPY: its name contains the wrong clip's name")
                elif r.get("name_similarity", 0) >= 80 and not r["same_name_as_expected"]:
                    hints.append(f"name {r['name_similarity']}% similar to the wrong clip's name")
                if r.get("used_elsewhere"):
                    hints.append("already used for another shot")
                if "days_from_edit" in r:
                    hints.append(f"filmed {r['days_from_edit']} days from the other shots")
                if r.get("frames", 10 ** 9) < need["start_frame"] + need["length_frames"]:
                    hints.append("too short, never test")
                elif "frames" in r:
                    hints.append(f"{r['frames']} frames long")
                clips[r["clip"]] = {"folder": r["in"], "megabytes": r["megabytes"], "hints": hints or ["none"],
                                    "status": "the wrong clip, never test" if r["is_current_clip"] else "not tested"}
        elif e["target"] in clips:
            clips[e["target"]]["status" if e["tool"] == "test_clip" else "details"] = e["result"]
    return json.dumps({"shot": {"start_frame": need["start_frame"], "length_frames": need["length_frames"]}, "folders": folders, "clips": clips})


class RankedOrder(FixedOrder):
    """No AI model: the same hints the model gets, ranked by a fixed rule."""

    def next(self, need, events, private):
        seen = {e["target"] for e in events if e["tool"] == "test_clip"}
        rows = [r for e in events if e["tool"] == "list_folder" and isinstance(e["result"], list) for r in e["result"]]
        todo = [r for r in rows if "clip" in r and not r["is_current_clip"] and r["clip"] not in seen
                and r.get("frames", 10 ** 9) >= need["start_frame"] + need["length_frames"]]
        if not todo:
            return {"tool": "stop"}
        best = min(todo, key=lambda r: (not r["same_name_as_expected"], not r.get("name_contains"), r.get("used_elsewhere", False),
                                         r.get("days_from_edit", 999), r["same_folder_as_current_clip"]))
        return {"tool": "test_clip", "target": best["clip"]}


class Gemini:
    """Google Gemini through a Fly.io connector. The key stays in the connector.

    Free tier: 500 requests a day and about 15 a minute. This client stops at 12 a minute, and at 350 a day
    so that 150 stay free for the public demo. Counts are kept in a file, because the Sprite sleeps.
    """
    PER_MINUTE, PER_SEARCH, TIMEOUT = 12, 4, 25

    def __init__(self, model="gemini-3.5-flash-lite", thinking="low", base=None, usage_file=None, per_day=None):
        self.model, self.thinking = model, thinking
        self.base = (base or os.environ.get("SAGIT_GEMINI_URL", "")).rstrip("/")
        self.usage_file = Path(usage_file or os.environ.get("SAGIT_USAGE_FILE", Path.home() / ".sagit-model-usage.json"))
        self.per_day = per_day or int(os.environ.get("SAGIT_MODEL_PER_DAY", "350"))
        self.requests, self.sent, self.tokens, self.steps = 0, [], 0, []
        self.start()

    def start(self):
        """Called at the start of each search."""
        self.queue, self.used = [], 0

    def _reserve(self):
        now = time.time()
        try:
            past = [t for t in json.loads(self.usage_file.read_text()) if now - t < 86400]
        except (OSError, ValueError):
            past = []
        if self.used >= self.PER_SEARCH:
            raise PlannerUnavailable("this check used its allowance of requests")
        if len(past) >= self.per_day:
            raise PlannerUnavailable("today's request limit is reached")
        if sum(now - t < 60 for t in past) >= self.PER_MINUTE:
            raise PlannerUnavailable("too many requests this minute")
        self.usage_file.write_text(json.dumps([*past, now]))
        self.requests, self.used = self.requests + 1, self.used + 1

    def _send(self, req, text):
        for last in (False, True):
            self._reserve()
            self.sent.append(text)
            try:
                with urllib.request.urlopen(req, timeout=self.TIMEOUT) as r:
                    return json.load(r)
            except urllib.error.HTTPError as e:
                if e.code != 503 or last:
                    raise
                time.sleep(3)      # busy: try once more; it counts towards the limits

    def next(self, need, events, private):
        if not self.queue:
            self.queue = self._ask(need, events, private)
        action = self.queue.pop(0)
        self.steps.append(f"{action.get('tool')} {action.get('target', '')}".strip()[:40])
        return action

    def _ask(self, need, events, private):
        if not self.base:
            raise PlannerUnavailable("not connected")
        text = table(need, events)
        check_private(text, private)
        step = {"type": "OBJECT", "required": ["tool"], "properties": {
            "tool": {"type": "STRING", "enum": list(TOOLS)}, "target": {"type": "STRING"}}}
        body = {"systemInstruction": {"parts": [{"text": INSTRUCTIONS}]}, "contents": [{"role": "user", "parts": [{"text": text}]}],
                "generationConfig": {"responseMimeType": "application/json", "thinkingConfig": {"thinkingLevel": self.thinking},
                                     "responseSchema": {"type": "ARRAY", "minItems": 1, "maxItems": 3, "items": step}}}
        req = urllib.request.Request(f"{self.base}/v1beta/models/{self.model}:generateContent", json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
        try:
            reply = self._send(req, text)
            self.tokens += reply.get("usageMetadata", {}).get("totalTokenCount", 0)
            plan = json.loads(next(p["text"] for p in reply["candidates"][0]["content"]["parts"] if p.get("text") and not p.get("thought")))
        except urllib.error.HTTPError as e:
            raise PlannerUnavailable("its request limit is reached" if e.code == 429 else f"service error {e.code}") from None
        except (OSError, ValueError, KeyError, IndexError, StopIteration):
            raise PlannerUnavailable("no usable answer") from None
        plan = [a for a in plan if isinstance(a, dict)][:3] if isinstance(plan, list) else []
        if not plan:
            raise PlannerUnavailable("no usable answer")
        return plan


def check_private(text, private):
    """Refuse to send anything that contains a real file or folder name."""
    low = text.lower()
    for path in private:
        for word in re.split(r"[/\\]", path.lower()):
            stem = word.rsplit(".", 1)[0]
            if len(stem) > 2 and stem in low:
                raise PlannerUnavailable("request blocked: it contained a real name")
