"""Measure every approved shot against every clip, to set the thresholds.

Usage: python tune.py TEST_PROJECTS_FOLDER
"""
import json
import sys
from pathlib import Path

import paths  # noqa: F401
from compare import read_frames, score

root = Path(sys.argv[1])
layout = json.loads((root / "approved-state/layout.json").read_text())
clips = {c: read_frames(root / "approved-state" / c) for c in layout["files"]}
name = {c: s[:2] for c, s in layout["files"].items()}
same, other, shifted = [], [], []
for edit, shots in layout["edits"].items():
    for quality in ("approved", "approved-rough"):
        video = read_frames(root / f"approved/{edit}-{quality}.mp4")
        at = 0
        for clip, start, length in shots:
            part = video[at:at + length]
            at += length
            row = []
            for c, f in clips.items():
                if start + length > len(f):
                    continue
                r = score(part, f[start:start + length])
                (same if c == clip else other).append((r["ssim"], r["low"], r["bits"], edit, quality, name[clip], name[c]))
                row.append(f"{name[c]}={r['ssim']:.3f}/{r['bits']:.0f}")
            for d in (1, 2, 5, 15, 30):
                f = clips[clip][start + d:start + d + length]
                if len(f) == length:
                    r = score(part, f)
                    shifted.append((d, r["ssim"], r["low"], r["bits"], name[clip], quality))
            print(f"{edit:9}{quality:15}{name[clip]}  " + "  ".join(row))
print("\nsame clip, lowest ssim:", *sorted(same)[:4], sep="\n  ")
print("same clip, lowest low / highest bits:", min(s[1] for s in same), max(s[2] for s in same))
print("other clip, highest ssim:", *sorted(other, reverse=True)[:5], sep="\n  ")
print("other clip, lowest bits:", *sorted(other, key=lambda s: s[2])[:5], sep="\n  ")
print("same clip shifted by n frames (n, min ssim, max ssim, min bits):")
for d in (1, 2, 5, 15, 30):
    v = [s for s in shifted if s[0] == d]
    print("  ", d, min(s[1] for s in v), max(s[1] for s in v), min(s[3] for s in v))
