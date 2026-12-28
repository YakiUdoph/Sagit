"""Suggests which clips to look at first. It never sees names or pictures, and never decides a match."""
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

class PlannerUnavailable(Exception):
    pass


def ranked(rows):
    """Sagit's own order, without AI: same name, likely renamed copy, same filming day, then the rest."""
    todo = [r for r in rows if not r["is_current_clip"]]
    return [r["clip"] for r in sorted(todo, key=lambda r: (
        not r["same_name"], not r["name_contains"], r["used_elsewhere"], 999 if r["days_from_edit"] is None else r["days_from_edit"], r["same_folder"]))]


INSTRUCTIONS = """You help find which video clip belongs in one shot of an edit. The clip there now is wrong.
You get a table of clips with hints. Reply with the labels of the 3 clips to look at first, best first.
A wrong clip usually replaced one with the SAME NAME in another folder, so choose such clips first. Next, a likely renamed copy.
Then clips filmed 0 days from the other shots. Clips already used for another shot are unlikely. Prefer clips that are not from the
folder of the wrong clip. Weigh the hints together. You do not decide matches; measurements do."""


def table(need, rows):
    """What the model sees: one row per clip, with hints in words. Labels only."""
    clips = {}
    for r in rows:
        if r["is_current_clip"]:
            continue
        hints = [w for k, w in (("same_name", "SAME NAME as the wrong clip"), ("same_folder", "same folder as the wrong clip"),
                                ("used_elsewhere", "already used for another shot")) if r[k]]
        if r["name_contains"] and not r["same_name"]:
            hints.append("LIKELY RENAMED COPY of the wrong clip")
        if r["days_from_edit"] is not None:
            hints.append(f"filmed {r['days_from_edit']} days from the other shots")
        clips[r["clip"]] = {"folder": r["folder"], "megabytes": r["megabytes"], "hints": hints or ["none"]}
    return json.dumps({"shot": need, "clips": clips})


class Gemini:
    """Google Gemini through a Fly.io connector. The key stays in the connector.

    Free tier: 500 requests a day and about 15 a minute. The private product stops at 350 a day and 8 a minute.
    The public demo uses the same key and stops at 150 a day and 6 a minute (start.sh), so together they stay below both limits. Counts are kept in a file, because the Sprite sleeps.
    """
    TIMEOUT = 25

    def __init__(self, model="gemini-3.5-flash-lite", thinking="low", base=None, usage_file=None, per_day=None):
        self.model, self.thinking = model, thinking
        self.base = (base or os.environ.get("SAGIT_GEMINI_URL", "")).rstrip("/")
        self.usage_file = Path(usage_file or os.environ.get("SAGIT_USAGE_FILE", Path.home() / ".sagit-model-usage.json"))
        self.per_day = per_day or int(os.environ.get("SAGIT_MODEL_PER_DAY", "350"))
        self.per_minute = int(os.environ.get("SAGIT_MODEL_PER_MINUTE", "8"))
        self.requests, self.sent, self.tokens = 0, [], 0

    def _reserve(self):
        now = time.time()
        try:
            past = [t for t in json.loads(self.usage_file.read_text()) if now - t < 86400]
        except (OSError, ValueError):
            past = []
        if len(past) >= self.per_day:
            raise PlannerUnavailable("today's request limit is reached")
        if sum(now - t < 60 for t in past) >= self.per_minute:
            raise PlannerUnavailable("too many requests this minute")
        self.usage_file.write_text(json.dumps([*past, now]))
        self.requests += 1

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

    def suggest(self, need, rows, private):
        """Labels of up to 3 clips to look at first. One request; a second only if the service was busy."""
        if not self.base:
            raise PlannerUnavailable("not connected")
        text = table(need, rows)
        check_private(text, private)
        body = {"systemInstruction": {"parts": [{"text": INSTRUCTIONS}]}, "contents": [{"role": "user", "parts": [{"text": text}]}],
                "generationConfig": {"responseMimeType": "application/json", "thinkingConfig": {"thinkingLevel": self.thinking},
                                     "responseSchema": {"type": "ARRAY", "minItems": 1, "maxItems": 3, "items": {"type": "STRING"}}}}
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
        if not isinstance(plan, list) or not plan:
            raise PlannerUnavailable("no usable answer")
        return plan[:3]


def check_private(text, private):
    """Refuse to send anything that contains a real file or folder name. A name made of our own fixed words gives nothing away."""
    row = {"clip": "clip-1", "folder": "folder-1", "megabytes": 1, "is_current_clip": False, "used_elsewhere": True, "days_from_edit": 1}
    ours = "".join(table({"start_frame": 1, "length_frames": 1}, [{**row, "same_name": s, "same_folder": s, "name_contains": True}]) for s in (True, False)).lower()
    low = text.lower()
    for path in private:
        for word in re.split(r"[/\\]", path.lower()):
            stem = word.rsplit(".", 1)[0]
            if len(stem) > 2 and stem in low and stem not in ours:
                raise PlannerUnavailable("request blocked: it contained a real name")
