"""Measured frame comparison. It decides matches; the AI model never does.

Each video becomes small grey frames. Two frames are compared with SSIM (structure,
1.0 = identical) and a 64-bit difference fingerprint (0 = identical, about 32 = unrelated).
"""
import subprocess

import numpy as np

W, H = 135, 240
WINDOW = 8


def read_frames(path, start=0, count=None, fps=30, timeout=300):
    """Grey frames [start, start + count) of a video as an array (n, H, W)."""
    select = f"trim=start_frame={start}" + (f":end_frame={start + count}" if count else "")
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-map", "0:v:0", "-vf",
           f"fps={fps},{select},setpts=PTS-STARTPTS,scale={W}:{H}:flags=area,format=gray", "-fps_mode", "passthrough", "-f", "rawvideo", "-"]
    r = subprocess.run(cmd, capture_output=True, timeout=timeout)
    if r.returncode:
        raise ValueError("cannot read video: " + r.stderr.decode("utf-8", "replace")[-200:])
    return np.frombuffer(r.stdout, np.uint8).reshape(-1, H, W)[:count]


def _box(x):
    """Mean over every WINDOW x WINDOW square. int32 may wrap, but the differences stay exact."""
    c = np.pad(x.cumsum(1, dtype=np.int32).cumsum(2, dtype=np.int32), ((0, 0), (1, 0), (1, 0)))
    w = WINDOW
    return (c[:, w:, w:] - c[:, :-w, w:] - c[:, w:, :-w] + c[:, :-w, :-w]).astype(np.float32) / (w * w)


def ssim(a, b):
    """SSIM of each frame pair."""
    out = []
    for i in range(0, len(a), 32):
        x, y = a[i:i + 32].astype(np.int32), b[i:i + 32].astype(np.int32)
        mx, my = _box(x), _box(y)
        vx, vy, cov = _box(x * x) - mx * mx, _box(y * y) - my * my, _box(x * y) - mx * my
        c1, c2 = 6.5025, 58.5225
        s = ((2 * mx * my + c1) * (2 * cov + c2)) / ((mx * mx + my * my + c1) * (vx + vy + c2))
        out.append(s.mean((1, 2)))
    return np.concatenate(out) if out else np.zeros(0)


def fingerprint(a):
    """64-bit difference fingerprint of each frame."""
    ys, xs = np.linspace(0, H, 9).astype(int), np.linspace(0, W, 10).astype(int)
    small = np.stack([[a[:, ys[r]:ys[r + 1], xs[c]:xs[c + 1]].mean((1, 2)) for c in range(9)] for r in range(8)])
    return (small[:, 1:] > small[:, :-1]).reshape(64, -1).T


def score(a, b):
    """Compare two equal-length frame runs.

    ssim: mean. low: the 10th percentile, so a partly different shot cannot hide in the mean.
    bits: mean fingerprint distance out of 64.
    """
    if len(a) != len(b) or not len(a):
        return {"ssim": 0.0, "low": 0.0, "bits": 64.0, "frames": 0}
    s = ssim(a, b)
    return {"ssim": round(float(s.mean()), 4), "low": round(float(np.percentile(s, 10)), 4),
            "bits": round(float((fingerprint(a) != fingerprint(b)).sum(1).mean()), 2), "frames": len(a)}
