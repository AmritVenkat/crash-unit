"""SIMULATED labelled 2 s windows from the virtual board's ride physics (sim/vboard/physics.py).

A second, independent simulator next to imu_synth.py: road vibration through a chassis resonance, random
mounting angles, three IMU models with their own full scale and noise, parked vs moving vehicles, and the
event library the bench uses. Training on both makes the model less tied to one simulator's quirks
(domain randomisation). NOT validated on real crashes.

Each window: 1 s before the event and 1 s after, 100 Hz, in the shared telemetry schema. GPS speed is
present only for about half the windows, like a fleet where many boards have no GPS.
"""
from __future__ import annotations

import math

import numpy as np

from vboard import physics as P

from . import imu_synth as S

FS_RIDE = 200.0
PRE_S, POST_S = 1.0, 1.0
WARMUP_S = 1.5

# event -> label, which profiles it applies to
PLAN = {
    "normal_driving": (None, ("two_wheeler", "car", "truck")),
    "rough_road": ("rough", ("two_wheeler", "car", "truck")),
    "pothole": ("pothole", ("two_wheeler", "car", "truck")),
    "kerb_strike": ("kerb", ("car", "truck")),
    "speed_breaker": ("speed_breaker", ("two_wheeler", "car", "truck")),
    "hard_braking": ("hard_brake", ("two_wheeler", "car", "truck")),
    "sharp_turn": ("sharp_turn", ("two_wheeler", "car", "truck")),
    "device_drop": ("device_drop", ("two_wheeler", "car", "truck")),
    "parked_tipover": ("parked_tipover", ("two_wheeler",)),
    "parking_bump": ("parking_bump", ("car", "truck")),
    "crash": ("crash", ("two_wheeler", "car", "truck")),
    "fall": ("fall", ("two_wheeler",)),
    "highside": ("highside", ("two_wheeler",)),
    "rollover": ("rollover", ("car", "truck")),
    "ditch": ("ditch", ("two_wheeler", "car")),
}
NEW_NEG = ["rough_road", "kerb_strike", "parked_tipover", "parking_bump"]   # labels imu_synth does not have
PARKED = {"device_drop", "parked_tipover", "parking_bump"}


def _crash_label(score: float, rollover: bool = False) -> str:
    if rollover:
        return "rollover"
    c = S.severity_class(score)
    return {"minor": "minor_crash", "moderate": "moderate_crash"}.get(c, "severe_crash")


def make_window(kind: str, rng: np.random.Generator) -> dict:
    ev_name, profiles = PLAN[kind]
    profile = str(rng.choice(profiles))
    road = str(rng.choice(["highway", "city", "rural", "ghat"]))
    imu = str(rng.choice(["mpu6050", "mpu6050", "lsm6dso32", "icm42688"]))
    parked = kind in PARKED
    cruise = 0.0 if parked else float(rng.uniform(15, 90 if profile == "car" else 70))
    mount = "random" if rng.random() < 0.25 else "aligned"
    ride = P.Ride(profile, road, FS_RIDE, seed=int(rng.integers(0, 2**31)), cruise_kmh=cruise or None,
                  mount=mount, parked=parked, hw=P.HwConfig(imu=imu))
    ride.step(int(WARMUP_S * FS_RIDE))
    pre = ride.step(int(PRE_S * FS_RIDE))
    v_before = float(pre["speed_kmh"][-1])
    label, sev, direction, dv_true, roll_deg = kind, 0.0, "none", 0.0, 0.0
    if ev_name is not None:
        kw = {}
        if ev_name == "crash":
            direction = str(rng.choice(["front", "front", "rear", "left", "right"]))
            dv_true = float(rng.uniform(6, 65) if profile != "truck" else rng.uniform(5, 40))
            dv_true = min(dv_true, max(v_before, 8.0) * 1.1) if direction == "front" else dv_true
            kw = {"dv_kmh": dv_true, "direction": direction, "post_s": 1.5}
        elif ev_name == "rollover":
            kw = {"turns": float(rng.choice([0.25, 0.5, 0.75, 1.0]))}
            roll_deg = kw["turns"] * 360
        elif ev_name == "ditch":
            kw = {"drop_m": float(rng.uniform(1.0, 4.0))}
        elif ev_name == "fall":
            kw = {"to_deg": float(rng.choice([-1, 1]) * rng.uniform(70, 100)), "slide": bool(rng.random() < 0.8)}
        elif ev_name == "pothole":
            kw = {"deep": bool(rng.random() < 0.35)}
        elif ev_name == "hard_brake":
            kw = {"to_kmh": float(rng.uniform(0, 20))}
        elif ev_name == "rough":
            kw = {"seconds": 3.0, "gain": float(rng.uniform(2.5, 5.0))}
        ev = P.EVENTS[ev_name](ride, **kw)
        ride.add(ev)
        tr = ev.truth
        if tr.get("crash"):
            if ev_name == "crash":
                sev = S.severity_score(dv_true, 1.0, direction)
            elif ev_name == "rollover":
                direction = "rollover"
                sev = S.severity_score(max(v_before * 0.5, 15), 1.0, "rollover", roll_deg)
            elif ev_name == "ditch":
                dv_true = math.sqrt(2 * P.G * kw["drop_m"]) * 3.6
                sev = S.severity_score(dv_true, 1.0, "front")
                direction = "front"
            elif ev_name == "highside":
                sev = S.severity_score(max(v_before * 0.7, 30), 1.0, "left")
                direction = "left"
            else:   # low-side fall: slide energy, rider not belted in
                sev = S.severity_score(max(v_before * 0.45, 8), 0.0, "left")
                direction = "left"
            label = _crash_label(sev, ev_name == "rollover")
    post = ride.step(int(POST_S * FS_RIDE))
    acc = np.concatenate([pre["acc"], post["acc"]])[::2]
    gyr = np.concatenate([pre["gyro"], post["gyro"]])[::2]
    v_after = float(post["speed_kmh"][-1])
    gps = rng.random() < 0.5
    return {"fs": 100, "accel_g": acc.astype(np.float32), "gyro_dps": gyr.astype(np.float32),
            "label": label, "direction": direction, "severity_score": round(float(sev), 1),
            "speed_before_kmh": round(v_before, 1) if gps else float("nan"),
            "speed_after_kmh": round(v_after, 1) if gps else float("nan"),
            "profile": profile, "imu": imu, "mount": mount, "delta_v_true_kmh": round(dv_true, 1)}


MIX = {"normal_driving": 0.12, "rough_road": 0.07, "pothole": 0.10, "kerb_strike": 0.04, "speed_breaker": 0.07,
       "hard_braking": 0.06, "sharp_turn": 0.05, "device_drop": 0.05, "parked_tipover": 0.04, "parking_bump": 0.03,
       "crash": 0.22, "fall": 0.06, "highside": 0.03, "rollover": 0.04, "ditch": 0.02}


def generate(n: int = 8000, seed: int = 2027):
    rng = np.random.default_rng(seed)
    kinds = list(MIX)
    p = np.array([MIX[k] for k in kinds])
    order = rng.choice(len(kinds), size=n, p=p / p.sum())
    acc = np.empty((n, 200, 3), np.float32)
    gyr = np.empty((n, 200, 3), np.float32)
    meta = {k: [] for k in ("label", "direction", "severity_score", "speed_before_kmh", "speed_after_kmh",
                            "profile", "imu", "mount", "delta_v_true_kmh")}
    for i, k in enumerate(order):
        w = make_window(kinds[k], rng)
        acc[i], gyr[i] = w["accel_g"], w["gyro_dps"]
        for key in meta:
            meta[key].append(w[key])
    return acc, gyr, {k: np.array(v) for k, v in meta.items()}
