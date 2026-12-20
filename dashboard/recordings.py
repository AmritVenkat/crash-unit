"""Real-world negative data from a phone: potholes, speed breakers, hard braking, sharp turns, normal riding.

The phone page /record buffers the phone's accelerometer and gyro. A PASSENGER taps a label right after an event;
the page keeps the last few seconds, stores them on the phone (it works without signal) and uploads them later.
This module turns each upload into the same 2 s, 100 Hz window the ML model and the digital twin use:

  1. m/s^2 -> g; sort by time; drop broken samples;
  2. rotate so gravity points along +z (a phone in a holder is not mounted like the chassis unit);
  3. resample to 100 Hz;
  4. cut 2 s around the strongest moment (0.8 s before, 1.2 s after), or the latest 2 s for normal riding.

Crashes are NEVER recorded this way: the labels are non-crash events only. A phone in a holder is not the chassis
unit, so these windows measure real roads, not the final hardware; that limit is printed with every result.
Saved to data/real/recordings.jsonl (git-ignored: it holds GPS positions).
"""
from __future__ import annotations

import json
import pathlib
import threading
import time

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
DEFAULT_FILE = ROOT / "data" / "real" / "recordings.jsonl"
LABELS = ["normal_driving", "pothole", "speed_breaker", "hard_braking", "sharp_turn", "device_drop"]
VEHICLES = ["two_wheeler", "car", "truck", "auto_rickshaw", "bus"]
MOUNTS = ["handlebar_holder", "dashboard_holder", "tank_bag", "pocket", "hand"]
G = 9.80665
FS = 100
N = 200
MAX_SAMPLES = 3000
MAX_BATCH = 300


def _rotation_to_z(g_vec: np.ndarray) -> np.ndarray:
    """Rotation matrix that maps the measured gravity direction onto +z (Rodrigues)."""
    a = g_vec / (np.linalg.norm(g_vec) or 1.0)
    b = np.array([0.0, 0.0, 1.0])
    v = np.cross(a, b)
    c = float(np.dot(a, b))
    if np.linalg.norm(v) < 1e-9:
        return np.eye(3) if c > 0 else np.diag([1.0, -1.0, -1.0])
    vx = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + vx + vx @ vx * (1.0 / (1.0 + c))


def to_window(raw: dict) -> dict:
    """One phone recording -> one labelled window in the shared schema. Raises ValueError if unusable."""
    label = raw.get("label")
    if label not in LABELS:
        raise ValueError(f"label must be one of {LABELS}")
    s = np.asarray(raw.get("samples") or [], dtype=float)
    if s.ndim != 2 or s.shape[1] < 7 or len(s) > MAX_SAMPLES:
        raise ValueError("samples: rows of [t_ms, ax, ay, az, gx, gy, gz], at most 3000")
    s = s[np.all(np.isfinite(s[:, :7]), axis=1)]
    s = s[np.argsort(s[:, 0])]
    s = s[np.concatenate([[True], np.diff(s[:, 0]) > 0])]
    if len(s) < 40:
        raise ValueError("too few samples")
    t = (s[:, 0] - s[0, 0]) / 1000.0
    span = float(t[-1])
    rate = (len(s) - 1) / span if span > 0 else 0
    if span < 2.0 or rate < 30:
        raise ValueError(f"need at least 2 s at 30 Hz or more (got {span:.1f} s at {rate:.0f} Hz)")
    acc = s[:, 1:4] / G
    gyr = s[:, 4:7]
    rest = acc[t <= min(0.5, span / 4)]
    rot = _rotation_to_z(rest.mean(axis=0) if len(rest) else acc.mean(axis=0))
    acc, gyr = acc @ rot.T, gyr @ rot.T
    grid = np.arange(0, span, 1.0 / FS)
    acc = np.stack([np.interp(grid, t, acc[:, k]) for k in range(3)], axis=1)
    gyr = np.stack([np.interp(grid, t, gyr[:, k]) for k in range(3)], axis=1)
    if label == "normal_driving":
        start = len(grid) - N
    else:
        dyn = np.linalg.norm(acc - np.array([0, 0, 1.0]), axis=1)
        peak = int(np.argmax(dyn))
        start = int(np.clip(peak - 80, 0, len(grid) - N))
    acc, gyr = acc[start:start + N], gyr[start:start + N]
    speed = raw.get("speed_kmh")
    speed = None if speed is None else float(np.clip(float(speed), 0, 250))
    return {"label": label, "source": "phone", "fs": FS,
            "accel_g": np.round(acc, 4).tolist(), "gyro_dps": np.round(gyr, 2).tolist(),
            "speed_before_kmh": speed, "speed_after_kmh": speed,
            "vehicle": raw.get("vehicle") if raw.get("vehicle") in VEHICLES else "unknown",
            "mount": raw.get("mount") if raw.get("mount") in MOUNTS else "unknown",
            "phone_rate_hz": round(rate), "id": str(raw.get("id") or "")[:40],
            "recorded_at": str(raw.get("recorded_at") or "")[:30],
            "lat": None if raw.get("lat") is None else round(float(raw["lat"]), 4),     # ~10 m: enough for a map
            "lon": None if raw.get("lon") is None else round(float(raw["lon"]), 4),
            "note": "REAL road data from a phone, not the chassis unit"}


class RecordingStore:
    def __init__(self, path: pathlib.Path | str | None = None):
        self.path = pathlib.Path(path or DEFAULT_FILE)
        self.lock = threading.Lock()

    def ids(self) -> set[str]:
        return {w["id"] for w in self.load() if w.get("id")}

    def add(self, items: list) -> dict:
        if not isinstance(items, list) or len(items) > MAX_BATCH:
            raise ValueError(f"send a list of at most {MAX_BATCH} recordings")
        saved, rejected = [], []
        with self.lock:
            seen = self.ids()
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as f:
                for i, raw in enumerate(items):
                    try:
                        if not isinstance(raw, dict):
                            raise ValueError("not an object")
                        rid = str(raw.get("id") or "")
                        if rid and rid in seen:          # the phone re-sends after a dropped connection
                            saved.append(rid)
                            continue
                        w = to_window(raw)
                        w["saved_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                        f.write(json.dumps(w, separators=(",", ":")) + "\n")
                        seen.add(rid)
                        saved.append(rid)
                    except (ValueError, TypeError) as e:
                        rejected.append({"index": i, "id": str((raw or {}).get("id", ""))[:40], "error": str(e)})
        return {"saved": saved, "rejected": rejected}

    def load(self) -> list[dict]:
        if not self.path.exists():
            return []
        out = []
        with open(self.path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        continue
        return out

    def summary(self) -> dict:
        rows = self.load()
        by = {}
        for w in rows:
            by[w["label"]] = by.get(w["label"], 0) + 1
        return {"total": len(rows), "by_label": by, "file": str(self.path.relative_to(ROOT))
                if self.path.is_relative_to(ROOT) else str(self.path)}
