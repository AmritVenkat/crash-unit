"""Features from a 2 s IMU window (synthetic or from the ESP32: same schema, same code).

Works on one window (200, 3) or a batch (B, 200, 3). Gravity is estimated from the first 0.2 s,
so the window must start before the event (the generator and the server buffer both do this).
"""
from __future__ import annotations

import numpy as np

FS = 100
G = 9.80665
ARM_G = 3.0          # "duration above threshold" threshold
FREEFALL_G = 0.35

NAMES = ["peak_g", "peak_horizontal_g", "vertical_ratio", "delta_v_kmh", "jerk_max_gps", "dur_above_3g_ms",
         "gyro_peak_dps", "tilt_change_deg", "post_still_acc_std", "post_still_gyro_dps", "freefall_ms",
         "speed_drop_kmh", "speed_before_kmh", "speed_known", "pre_motion_std"]
# v2 (Dec 2026): belts_frac and occupants dropped (no sensor on the unit); speed is optional (NaN = no GPS),
# speed_known says which, and pre_motion_std (vibration in the first 0.5 s) tells a moving vehicle from a parked one.


def _batch(x):
    x = np.asarray(x, dtype=np.float64)
    return (x[None], True) if x.ndim == 2 else (x, False)


def extract(accel_g, gyro_dps, speed_before_kmh, speed_after_kmh, belts_frac=None, occupants=None, fs: int = FS):
    """belts_frac and occupants are accepted for old callers and ignored. NaN speeds mean "no GPS"."""
    """Feature matrix (B, len(NAMES)); a single window gives shape (1, len(NAMES))."""
    acc, _ = _batch(accel_g)
    gyr, _ = _batch(gyro_dps)
    b = acc.shape[0]
    sb = np.broadcast_to(np.asarray(speed_before_kmh, float), (b,))
    sa = np.broadcast_to(np.asarray(speed_after_kmh, float), (b,))
    known = (~np.isnan(sb)).astype(float)
    sb, sa = np.nan_to_num(sb), np.nan_to_num(sa)
    n0 = max(2, int(0.2 * fs))
    g0 = acc[:, :n0].mean(1)
    gn = np.linalg.norm(g0, axis=1, keepdims=True)
    ghat = np.where(gn > 0.3, g0 / np.maximum(gn, 1e-9), np.array([[0.0, 0.0, 1.0]]))
    lin = acc - ghat[:, None, :]
    mag = np.linalg.norm(lin, axis=2)
    ip = mag.argmax(1)
    peak = mag[np.arange(b), ip]
    vert = np.einsum("bnk,bk->bn", lin, ghat)
    hor = lin - vert[..., None] * ghat[:, None, :]
    hor_mag = np.linalg.norm(hor, axis=2)
    vel = np.cumsum(hor, axis=1) / fs * G * 3.6
    dv = np.linalg.norm(vel, axis=2).max(1)
    jerk = (np.abs(np.diff(mag, axis=1)) * fs).max(1)
    dur = (mag > ARM_G).sum(1) * 1000.0 / fs
    gyro_peak = np.linalg.norm(gyr, axis=2).max(1)
    g1 = acc[:, -n0:].mean(1)
    cosang = np.einsum("bk,bk->b", ghat, g1) / np.maximum(np.linalg.norm(g1, axis=1), 1e-9)
    tilt = np.degrees(np.arccos(np.clip(cosang, -1, 1)))
    tail = max(2, int(0.5 * fs))
    still_acc = np.linalg.norm(acc[:, -tail:], axis=2).std(1)
    still_gyro = np.linalg.norm(gyr[:, -tail:], axis=2).mean(1)
    freefall = (np.linalg.norm(acc, axis=2) < FREEFALL_G).sum(1) * 1000.0 / fs
    vratio = np.abs(vert[np.arange(b), ip]) / np.maximum(peak, 1e-9)
    n_pre = max(2, int(0.5 * fs))
    pre_motion = np.linalg.norm(acc[:, :n_pre], axis=2).std(1)
    return np.stack([peak, hor_mag.max(1), vratio, dv, jerk, dur, gyro_peak, tilt, still_acc, still_gyro,
                     freefall, (sb - sa) * known, sb * known, known, pre_motion], axis=1)


def from_window(w: dict) -> np.ndarray:
    """Features for one window dict in the shared JSON schema."""
    sb, sa = w.get("speed_before_kmh"), w.get("speed_after_kmh")
    sb = float("nan") if sb is None else float(sb)
    sa = float("nan") if sa is None else float(sa)
    return extract(w["accel_g"], w["gyro_dps"], sb, sa if not np.isnan(sb) else float("nan"), fs=w.get("fs", FS))


def impact_direction(accel_g, gyro_dps, fs: int = FS) -> str:
    """Rule-based direction from the horizontal peak (vehicle frame assumed after mounting calibration)."""
    acc = np.asarray(accel_g, float)
    gyr = np.asarray(gyro_dps, float)
    f = extract(acc, gyr, 0, 0, 1, 1, fs)[0]
    if f[NAMES.index("tilt_change_deg")] >= 60 and f[NAMES.index("gyro_peak_dps")] >= 120:
        return "rollover"
    n0 = max(2, int(0.2 * fs))
    g0 = acc[:n0].mean(0)
    ghat = g0 / max(np.linalg.norm(g0), 1e-9)
    lin = acc - ghat
    hor = lin - np.outer(lin @ ghat, ghat)
    i = int(np.linalg.norm(hor, axis=1).argmax())
    x, y = hor[i, 0], hor[i, 1]
    if abs(x) >= abs(y):
        return "front" if x < 0 else "rear"
    return "left" if y < 0 else "right"


def baseline_is_crash(feats: np.ndarray) -> np.ndarray:
    """Fixed-threshold baseline, the kind of rule a simple unit uses: impact >= 4 g for >= 20 ms,
    or a tilt past 60 deg with a fast roll."""
    f = np.atleast_2d(feats)
    i = NAMES.index
    impact = (f[:, i("peak_g")] >= 4.0) & (f[:, i("dur_above_3g_ms")] >= 20)
    roll = (f[:, i("tilt_change_deg")] >= 60) & (f[:, i("gyro_peak_dps")] >= 100)
    return impact | roll


def baseline_severity(feats: np.ndarray) -> np.ndarray:
    """Baseline severity: Delta-V curve alone (no context)."""
    f = np.atleast_2d(feats)
    return 100.0 * (1.0 - np.exp(-f[:, NAMES.index("delta_v_kmh")] / 60.0))
