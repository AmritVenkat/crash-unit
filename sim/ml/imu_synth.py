"""SIMULATED labelled 2-second IMU windows at 100 Hz. NOT validated on real crashes.

Our own physics models: half-sine and damped pulses, road vibration, sensor noise and bias,
a random mounting orientation and MPU6050 clipping (+-16 g, +-2000 deg/s).
Axes (vehicle frame): x forward, y left, z up. Accel in g (specific force: at rest it reads +1 g on z),
gyro in deg/s.

Each window uses the same JSON schema as the ESP32 telemetry window (see docs/TWIN.md):
  {"fs": 100, "accel_g": [[x, y, z], ...], "gyro_dps": [[x, y, z], ...],
   "speed_before_kmh", "speed_after_kmh", "belts_frac", "occupants", ...labels}

Run:  python -m ml.imu_synth --n 50000 --out data/ml      (from sim/, or with sim on PYTHONPATH)
"""
from __future__ import annotations

import argparse
import json
import math
import pathlib

import numpy as np
from scipy.signal import lfilter

FS = 100
N = 200                     # 2 s at 100 Hz
G = 9.80665
ACC_CLIP_G = 16.0           # MPU6050 full scale (the starter kit's only IMU)
GYRO_CLIP_DPS = 2000.0
SEED = 2026
LABEL_NOTE = "SIMULATED, not validated on real crashes"

CLASSES = ["normal_driving", "pothole", "speed_breaker", "hard_braking", "sharp_turn", "device_drop",
           "minor_crash", "moderate_crash", "severe_crash", "rollover"]
CRASH_CLASSES = {"minor_crash", "moderate_crash", "severe_crash", "rollover"}
# Hard negatives are common on purpose: 66 % of windows are not crashes, most of them spiky.
MIX = {"normal_driving": 0.18, "pothole": 0.14, "speed_breaker": 0.11, "hard_braking": 0.10,
       "sharp_turn": 0.07, "device_drop": 0.06, "minor_crash": 0.10, "moderate_crash": 0.10,
       "severe_crash": 0.08, "rollover": 0.06}
SEVERITY_CLASSES = ["none", "minor", "moderate", "severe", "critical"]
DIRECTIONS = ["none", "front", "rear", "left", "right", "rollover"]


def severity_class(score: float, crash: bool = True) -> str:
    if not crash or score <= 0:
        return "none"
    if score < 30:
        return "minor"
    if score < 55:
        return "moderate"
    if score < 75:
        return "severe"
    return "critical"


def severity_score(dv_kmh: float, belts_frac: float, direction: str, roll_deg: float = 0.0) -> float:
    """Ground-truth rule for the SIMULATED labels: grows with Delta-V; side impacts, rollovers and
    unbelted occupants score higher. An ASSUMPTION, loosely shaped like Delta-V injury-risk curves."""
    s = 100.0 * (1.0 - math.exp(-max(dv_kmh, 0.0) / 60.0))
    if direction in ("left", "right"):
        s += 6.0
    if direction == "rollover":
        s = max(s, 55.0) + (15.0 if roll_deg >= 180 else 0.0)
    s += 12.0 * (1.0 - belts_frac) * (0.4 + s / 100.0)
    return float(min(100.0, max(1.0, s)))


# ---------------------------------------------------------------- building blocks
def _half_sine(n_total, i0, k):
    out = np.zeros(n_total)
    k = max(1, int(k))
    s = np.sin(np.pi * (np.arange(k) + 0.5) / k)
    i0 = int(i0)
    if i0 >= n_total:
        return out
    k2 = min(k, n_total - i0)
    out[i0:i0 + k2] = s[:k2]
    return out


def _damped(n_total, i0, f_hz, tau_s):
    out = np.zeros(n_total)
    i0 = int(i0)
    t = np.arange(n_total - i0) / FS
    out[i0:] = np.exp(-t / tau_s) * np.sin(2 * np.pi * f_hz * t)
    return out


def _smooth_step(n_total, i0, ramp):
    t = (np.arange(n_total) - i0) / max(ramp, 1)
    return np.clip(t, 0, 1)


def _rot(roll, pitch, yaw):
    cr, sr, cp, sp, cy, sy = math.cos(roll), math.sin(roll), math.cos(pitch), math.sin(pitch), math.cos(yaw), math.sin(yaw)
    rx = np.array([[1, 0, 0], [0, cr, -sr], [0, sr, cr]])
    ry = np.array([[cp, 0, sp], [0, 1, 0], [-sp, 0, cp]])
    rz = np.array([[cy, -sy, 0], [sy, cy, 0], [0, 0, 1]])
    return rz @ ry @ rx


def _gravity(phi_deg, theta_deg):
    """Specific-force reading of gravity in the vehicle frame for roll phi and pitch theta."""
    phi, th = np.radians(phi_deg), np.radians(theta_deg)
    return np.stack([-np.sin(th), np.sin(phi) * np.cos(th), np.cos(phi) * np.cos(th)], axis=-1)


def _lowpass_noise(rng, n, sigma, alpha):
    y = lfilter([1 - alpha], [1, -alpha], rng.normal(0, 1, n))
    sd = y.std()
    return y / sd * sigma if sd > 0 else y


# ---------------------------------------------------------------- one window
def make_window(cls: str, rng: np.random.Generator, belts_frac: float | None = None,
                occupants: int | None = None, speed_before: float | None = None) -> dict:
    """One labelled window. Context (belts, occupants, speed) can be fixed by the caller (the digital twin)."""
    if cls not in CLASSES:
        raise ValueError(f"unknown class {cls}")
    t = np.arange(N) / FS
    ie = int(rng.uniform(0.6, 1.2) * FS)       # event onset index (pre-event part calibrates gravity)
    lin = np.zeros((N, 3))                     # linear accel, vehicle frame, g
    gyr = np.zeros((N, 3))                     # body rates, deg/s
    phi = np.zeros(N)                          # roll, deg
    theta = np.zeros(N)                        # pitch, deg
    occupants = int(occupants if occupants is not None else rng.choice([1, 1, 1, 2, 2, 3, 4, 5]))
    if belts_frac is None:
        belts_frac = float(rng.choice([1.0, 1.0, 1.0, 1.0, 0.0, 0.5])) if occupants > 1 else float(rng.choice([1.0, 1.0, 1.0, 0.0]))
    vib = rng.uniform(0.02, 0.10)              # road roughness, g
    still_after = None                         # index after which the vehicle is still (engine noise only)
    direction, dv_true, roll_total = "none", 0.0, 0.0
    sb = speed_before
    sensor_override = None                     # device_drop builds the sensor-frame signal itself

    if cls == "normal_driving":
        sb = sb if sb is not None else rng.uniform(15, 90)
        for ax, amp in ((0, rng.uniform(0.03, 0.25)), (1, rng.uniform(0.03, 0.2))):
            lin[:, ax] += amp * np.sin(2 * np.pi * rng.uniform(0.1, 0.6) * t + rng.uniform(0, 6.3))
        gyr[:, 2] += rng.uniform(0, 8) * np.sin(2 * np.pi * rng.uniform(0.1, 0.5) * t + rng.uniform(0, 6.3))
        sa = max(0.0, sb + float(np.sum(lin[:, 0])) / FS * G * 3.6)
    elif cls == "pothole":
        sb = sb if sb is not None else rng.uniform(20, 70)
        a = rng.uniform(1.2, 9.0) if rng.random() < 0.85 else rng.uniform(9.0, 14.0)  # some are brutal
        d1, d2 = rng.uniform(0.02, 0.05), rng.uniform(0.02, 0.06)
        lin[:, 2] += -0.6 * a * _half_sine(N, ie, d1 * FS) + a * _half_sine(N, ie + d1 * FS, d2 * FS)
        lin[:, 2] += 0.4 * a * _damped(N, ie + (d1 + d2) * FS, rng.uniform(8, 15), rng.uniform(0.05, 0.12))
        lin[:, 0] += -rng.uniform(0.1, 0.6) * a * _half_sine(N, ie + d1 * FS, d2 * FS)
        gyr[:, 1] += rng.choice([-1, 1]) * rng.uniform(10, 70) * _half_sine(N, ie, (d1 + d2) * FS * 1.5)
        sa = max(0.0, sb - rng.uniform(0, 3))
    elif cls == "speed_breaker":
        sb = sb if sb is not None else rng.uniform(10, 40)
        a, d = rng.uniform(0.6, 2.5), rng.uniform(0.08, 0.18)
        gap = min(0.9, 2.5 / max(sb / 3.6, 1.0))
        brake = rng.uniform(0.15, 0.4)
        lin[:, 0] += -brake * _half_sine(N, max(0, ie - 50), 50)
        for k, frac in ((0, 1.0), (gap, rng.uniform(0.6, 1.0))):
            lin[:, 2] += frac * a * _half_sine(N, ie + k * FS, d * FS)
            lin[:, 2] += -0.35 * frac * a * _damped(N, ie + (k + d) * FS, rng.uniform(2, 4), 0.15)
            gyr[:, 1] += (1 if k == 0 else -1) * rng.uniform(15, 45) * _half_sine(N, ie + k * FS, d * FS * 2)
        sa = max(0.0, sb - rng.uniform(2, 8))
    elif cls == "hard_braking":
        sb = sb if sb is not None else rng.uniform(40, 100)
        dec, dur = rng.uniform(0.5, 1.05), rng.uniform(0.7, 1.6)
        dur = min(dur, sb / 3.6 / (dec * G))        # stops early at low speed
        env = _smooth_step(N, ie, 15) * (1 - _smooth_step(N, ie + dur * FS, 10))
        lin[:, 0] += -dec * env + 0.05 * env * np.sin(2 * np.pi * 15 * t)   # ABS ripple
        theta += -rng.uniform(1.5, 4.0) * env                               # nose dive
        gyr[:, 1] += np.gradient(theta) * FS
        sa = max(0.0, sb - dec * G * dur * 3.6)
    elif cls == "sharp_turn":
        sb = sb if sb is not None else rng.uniform(25, 70)
        a, dur, sgn = rng.uniform(0.4, 0.95), rng.uniform(1.0, 1.8), rng.choice([-1, 1])
        k = int(dur * FS)
        env = np.zeros(N)
        k2 = min(k, N - ie)
        env[ie:ie + k2] = np.sin(np.pi * np.arange(k2) / k) ** 2
        lin[:, 1] += sgn * a * env
        gyr[:, 2] += sgn * np.degrees(a * G / max(sb / 3.6, 3.0)) * env
        phi += -sgn * rng.uniform(2, 5) * env
        gyr[:, 0] += np.gradient(phi) * FS
        sa = max(0.0, sb - rng.uniform(0, 10))
    elif cls == "device_drop":
        # The unit itself falls (loose mount, or dropped while being handled). The vehicle does nothing.
        sb = sb if sb is not None else float(rng.choice([0.0, rng.uniform(10, 50)]))
        sa = sb
        tf = rng.uniform(0.15, 0.45)
        i_land = min(N - 30, ie + int(tf * FS))
        down0 = np.array([0.0, 0.0, 1.0])
        v = rng.normal(0, 1, 3)
        down1 = v / np.linalg.norm(v)
        acc_s = np.tile(down0, (N, 1))
        acc_s[ie:i_land] = rng.normal(0, 0.05, (i_land - ie, 3))         # free fall: ~0 g on every axis
        acc_s[i_land:] = down1
        spike = rng.uniform(6, 25)
        acc_s[i_land] += down1 * spike
        if i_land + 1 < N:
            acc_s[i_land + 1] += down1 * spike * rng.uniform(0.1, 0.5)
        for b in range(int(rng.integers(0, 3))):                          # bounces
            j = i_land + int(rng.integers(5, 25))
            if j < N:
                acc_s[j] += rng.normal(0, 1, 3) * rng.uniform(1.5, 5)
        g_s = np.zeros((N, 3))
        axis = rng.normal(0, 1, 3)
        axis /= np.linalg.norm(axis)
        g_s[ie:i_land] = axis * rng.uniform(100, 600)
        g_s[i_land:i_land + 6] = rng.normal(0, 150, (min(6, N - i_land), 3))
        sensor_override = (acc_s, g_s)
        still_after = i_land + 10
    else:  # crashes
        if cls == "rollover":
            direction = "rollover"
            sb = sb if sb is not None else rng.uniform(40, 100)
            trip = rng.uniform(3, 10)
            side = rng.choice([-1, 1])
            lin[:, 1] += side * trip * _half_sine(N, ie, rng.uniform(0.08, 0.15) * FS)
            roll_total = float(rng.choice([90, 180, 180, 270, 360]))
            rdur = rng.uniform(0.6, 1.3) * roll_total / 180
            k = int(min(rdur * FS, N - ie - 5))
            rate = np.zeros(N)
            rate[ie + 5:ie + 5 + k] = np.sin(np.pi * np.arange(k) / k)
            rate *= roll_total / max(rate.sum() / FS, 1e-6)
            phi = -side * np.cumsum(rate) / FS
            gyr[:, 0] += -side * rate
            for cross in range(90, int(roll_total) + 1, 90):                  # ground hits during the roll
                j = int(np.argmax(np.abs(phi) >= cross))
                if j > 0:
                    lin[:, 2] += rng.uniform(3, 8) * _half_sine(N, j, rng.uniform(0.03, 0.06) * FS)
            lin[:, 0] += -rng.uniform(0.3, 0.8) * _smooth_step(N, ie, 10) * (1 - _smooth_step(N, ie + 120, 10))
            dv_true = min(sb, rng.uniform(15, 45))
            sa = rng.uniform(0, 5)
            still_after = min(N - 1, ie + 5 + k + 15)
        else:
            a_rng, d_rng = {"minor_crash": ((3.5, 8.0), (0.08, 0.16)),
                            "moderate_crash": ((8.0, 20.0), (0.07, 0.13)),
                            "severe_crash": ((18.0, 50.0), (0.06, 0.12))}[cls]
            a, d = rng.uniform(*a_rng), rng.uniform(*d_rng)
            dv_true = a * G * d * (2 / math.pi) * 3.6
            direction = str(rng.choice(["front", "front", "front", "front", "front", "rear", "rear",
                                        "left", "left", "left", "right", "right", "right"]))
            if direction == "rear":
                sb = sb if sb is not None else rng.uniform(0, 30)
            else:
                sb = sb if sb is not None else max(rng.uniform(20, 100), dv_true + rng.uniform(2, 20))
            vec = {"front": np.array([-1.0, 0, 0]), "rear": np.array([1.0, 0, 0]),
                   "left": np.array([0, -1.0, 0]), "right": np.array([0, 1.0, 0])}[direction]
            cross = np.array([0.0, 0.0, 0.0])
            cross[1 if direction in ("front", "rear") else 0] = rng.uniform(-0.4, 0.4)
            cross[2] = rng.uniform(-0.3, 0.3)
            pulse = _half_sine(N, ie, d * FS)
            lin += np.outer(pulse, (vec + cross) * a)
            lin += np.outer(_half_sine(N, ie + d * FS, d * FS * 1.5), -vec * a * rng.uniform(0.1, 0.35))
            yaw = rng.uniform(30, 220) if direction in ("left", "right") else rng.uniform(0, 80)
            gyr[:, 2] += rng.choice([-1, 1]) * yaw * _damped(N, ie, 0.6, 0.5).clip(0) * 1.6
            gyr[:, 0] += rng.uniform(-60, 60) * pulse
            slide = rng.uniform(0.3, 1.0)
            lin[:, 0] += -rng.uniform(0.2, 0.6) * (_smooth_step(N, ie + d * FS * 2.5, 5)
                                                   - _smooth_step(N, ie + (d * 2.5 + slide) * FS, 5))
            if direction == "front":
                sa = rng.uniform(0, max(1.0, min(10.0, sb - dv_true)))
            elif direction == "rear":
                sa = rng.uniform(0, 10)
            else:
                sa = rng.uniform(0, sb * 0.4)
            still_after = min(N - 1, int(ie + (d * 2.5 + slide) * FS + 10))

    # ---- assemble: gravity + noise in the vehicle frame, then mounting rotation, then clipping
    if sensor_override is None:
        grav = _gravity(phi, theta)
        acc_v = lin + grav
        noise_scale = np.ones(N)
        if still_after is not None:
            noise_scale[still_after:] = 0.15
        road = np.stack([_lowpass_noise(rng, N, vib * 0.4, 0.6), _lowpass_noise(rng, N, vib * 0.4, 0.6),
                         _lowpass_noise(rng, N, vib, 0.5)], axis=1)
        acc_v += road * noise_scale[:, None]
        if sb > 1:
            eng_f, eng_a = rng.uniform(25, 45), rng.uniform(0.005, 0.03)
            acc_v[:, 2] += eng_a * np.sin(2 * np.pi * eng_f * t) * noise_scale
        gyr = gyr + rng.normal(0, 1.5, (N, 3)) * noise_scale[:, None] * (vib / 0.05)
        mount = _rot(*np.radians(rng.uniform(-12, 12, 2)), math.radians(rng.uniform(-8, 8)))
        acc_s = acc_v @ mount.T
        gyr_s = gyr @ mount.T
    else:
        acc_s, gyr_s = sensor_override
    acc_s = acc_s + rng.normal(0, rng.uniform(0.008, 0.03), (N, 3)) + rng.normal(0, 0.02, 3)   # white noise + bias
    gyr_s = gyr_s + rng.normal(0, rng.uniform(0.3, 1.0), (N, 3)) + rng.normal(0, 1.5, 3)
    acc_s = np.clip(acc_s, -ACC_CLIP_G, ACC_CLIP_G)
    gyr_s = np.clip(gyr_s, -GYRO_CLIP_DPS, GYRO_CLIP_DPS)

    crash = cls in CRASH_CLASSES
    score = severity_score(dv_true, belts_frac, direction, roll_total) + float(rng.normal(0, 2)) if crash else 0.0
    score = float(np.clip(score, 1, 100)) if crash else 0.0
    return {
        "fs": FS,
        "accel_g": acc_s.astype(np.float32),
        "gyro_dps": gyr_s.astype(np.float32),
        "speed_before_kmh": float(round(sb, 1)),
        "speed_after_kmh": float(round(max(0.0, sa), 1)),
        "belts_frac": float(belts_frac),
        "occupants": occupants,
        "label": cls,
        "is_crash": crash,
        "direction": direction,
        "delta_v_true_kmh": float(round(dv_true, 1)),
        "severity_score": round(score, 1),
        "severity_class": severity_class(score, crash),
        "source": "SIMULATED",
        "note": LABEL_NOTE,
    }


def to_json(w: dict, decimals: int = 3) -> dict:
    """Window as plain JSON, the same schema the ESP32 sends in a telemetry window."""
    out = dict(w)
    out["accel_g"] = np.round(np.asarray(w["accel_g"], float), decimals).tolist()
    out["gyro_dps"] = np.round(np.asarray(w["gyro_dps"], float), 1).tolist()
    return out


def generate(n: int = 50_000, seed: int = SEED):
    """Arrays for n windows: accel (n,200,3), gyro (n,200,3) float32, plus a dict of label/context arrays."""
    rng = np.random.default_rng(seed)
    names = list(MIX)
    counts = np.floor(np.array([MIX[c] for c in names]) * n).astype(int)
    counts[0] += n - counts.sum()
    order = np.repeat(np.arange(len(names)), counts)
    rng.shuffle(order)
    acc = np.empty((n, N, 3), np.float32)
    gyr = np.empty((n, N, 3), np.float32)
    meta = {k: [] for k in ("label", "direction", "severity_score", "severity_class", "speed_before_kmh",
                            "speed_after_kmh", "belts_frac", "occupants", "delta_v_true_kmh")}
    for i, ci in enumerate(order):
        w = make_window(names[ci], rng)
        acc[i], gyr[i] = w["accel_g"], w["gyro_dps"]
        for k in meta:
            meta[k].append(w[k])
    meta = {k: np.array(v) for k, v in meta.items()}
    return acc, gyr, meta


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--n", type=int, default=50_000)
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--out", default="data/ml")
    ap.add_argument("--raw", action="store_true", help="also save every raw window (float16, ~120 MB at 50k)")
    a = ap.parse_args()
    out = pathlib.Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    acc, gyr, meta = generate(a.n, a.seed)
    if a.raw:
        np.savez_compressed(out / "imu_windows_raw.npz", accel_g=acc.astype(np.float16),
                            gyro_dps=gyr.astype(np.float16), **meta)
    rng = np.random.default_rng(a.seed + 1)
    samples = [to_json(make_window(c, rng)) for c in CLASSES for _ in range(3)]
    (out / "sample_windows.json").write_text(json.dumps({"note": LABEL_NOTE, "windows": samples}))
    print(f"{a.n} windows generated ({LABEL_NOTE}); samples in {out / 'sample_windows.json'}")


if __name__ == "__main__":
    main()
