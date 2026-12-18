"""SIMULATED sensor traces for tests and the replay harness.

These are our own simple physics models (half-sine crash pulses, tilt from integrated
roll rate, Gaussian noise, 1 Hz GPS). They test the logic against our model of a crash;
they are NOT real crash recordings. Axes: x forward, y left, z up; accel in g.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from crashsense.detector import Sample

FS = 200.0
G = 9.80665
STILL_S = 6.0        # parked at start so auto-zero can calibrate
RAMP_S = 4.0
T_EVENT = 16.0
START_LAT, START_LON = 12.9600, 79.9500   # ASSUMPTION: demo point on NH48 near Sriperumbudur
GYRO_BIAS = np.array([0.5, -0.3, 0.2])
VIB = {"two_wheeler": 0.06, "car": 0.04, "truck": 0.05}
CRUISE = {"two_wheeler": 40.0, "car": 60.0, "truck": 50.0}


@dataclass
class Trace:
    samples: list
    label: str
    meta: dict = field(default_factory=dict)


class _Builder:
    def __init__(self, profile: str, duration: float, seed: int, v_cruise: float | None = None):
        self.profile = profile
        self.rng = np.random.default_rng(seed)
        self.n = int(duration * FS)
        self.t = np.arange(self.n) / FS
        self.lin = np.zeros((self.n, 3))
        self.phi = np.zeros(self.n)     # roll angle, deg
        self.speed = np.zeros(self.n)
        self.power = np.ones(self.n, dtype=bool)
        self.gps = True
        v = CRUISE[profile] if v_cruise is None else v_cruise
        ramp = (self.t >= STILL_S) & (self.t < STILL_S + RAMP_S)
        self.speed[ramp] = v * (self.t[ramp] - STILL_S) / RAMP_S
        self.speed[self.t >= STILL_S + RAMP_S] = v

    def idx(self, t):
        return min(self.n - 1, max(0, int(round(t * FS))))

    def half_sine(self, t0, dur, vec_g):
        i0, k = self.idx(t0), max(1, int(round(dur * FS)))
        s = np.sin(np.pi * (np.arange(k) + 0.5) / k)
        k = min(k, self.n - i0)
        self.lin[i0:i0 + k] += np.outer(s[:k], vec_g)

    def speed_to(self, t0, dur, v_end):
        i0, i1 = self.idx(t0), self.idx(t0 + dur)
        v0 = self.speed[i0]
        if i1 > i0:
            self.speed[i0:i1] = np.linspace(v0, v_end, i1 - i0)
        self.speed[i1:] = v_end

    def roll_to(self, t0, dur, deg):
        i0, i1 = self.idx(t0), self.idx(t0 + dur)
        p0 = self.phi[i0]
        u = np.linspace(0, 1, max(1, i1 - i0))
        self.phi[i0:i1] = p0 + (deg - p0) * (1 - np.cos(np.pi * u)) / 2
        self.phi[i1:] = deg

    def build(self, label, **meta) -> Trace:
        rng, n, t = self.rng, self.n, self.t
        phr = np.radians(self.phi)
        grav = np.stack([np.zeros(n), np.sin(phr), np.cos(phr)], axis=1)
        moving = self.speed > 0.5
        vib = np.zeros((n, 3))
        vib[:, 2] = VIB[self.profile] * np.sin(2 * np.pi * 11.0 * t) * moving
        vib += rng.normal(0, VIB[self.profile] / 2, (n, 3)) * moving[:, None]
        true = self.lin + grav + vib
        mpu = np.clip(true + rng.normal(0, 0.01, (n, 3)), -16.0, 16.0)
        hg = np.clip(true + rng.normal(0, 0.05, (n, 3)), -200.0, 200.0)
        gyro = np.zeros((n, 3))
        gyro[:, 0] = np.gradient(self.phi, 1 / FS)
        gyro += GYRO_BIAS + rng.normal(0, 0.3, (n, 3))
        # GPS at 1 Hz: sample-and-hold speed and position (heading west along NH48)
        sec = np.floor(t).astype(int)
        gps_idx = np.minimum(sec * int(FS), n - 1)
        dist_km = np.cumsum(self.speed / 3600.0 / FS)
        lon = START_LON - dist_km / (111.32 * math.cos(math.radians(START_LAT)))
        out = []
        for i in range(n):
            j = gps_idx[i]
            out.append(Sample(
                t=float(t[i]), ax=float(mpu[i, 0]), ay=float(mpu[i, 1]), az=float(mpu[i, 2]),
                gx=float(gyro[i, 0]), gy=float(gyro[i, 1]), gz=float(gyro[i, 2]),
                hax=float(hg[i, 0]), hay=float(hg[i, 1]), haz=float(hg[i, 2]),
                speed_kmh=float(round(self.speed[j], 1)) if self.gps else None,
                lat=START_LAT if self.gps else None,
                lon=float(round(lon[j], 6)) if self.gps else None,
                fix_age_s=float(t[i] - sec[i]) if self.gps else 0.0,
                ext_power=bool(self.power[i])))
        return Trace(out, label, dict(profile=self.profile, **meta))


_DIR = {"F": (-1.0, 0.0), "B": (1.0, 0.0), "R": (0.0, 1.0), "L": (0.0, -1.0)}


def pulse_duration(dv_kmh: float, peak_g: float) -> float:
    """Half-sine pulse length giving Delta-V: dv = (2/pi) * peak * g * T."""
    return (dv_kmh / 3.6) * math.pi / (2.0 * peak_g * G)


def crash(profile, dv_kmh=40.0, peak_g=25.0, fall=False, rollover=False, direction="F",
          v0_kmh=None, seed=0, power_cut_after_s=None, gps_fix=True,
          second_impact_after_s=None, post_s=26.0) -> Trace:
    v0 = v0_kmh if v0_kmh is not None else max(30.0, dv_kmh * 1.2)
    b = _Builder(profile, T_EVENT + post_s, seed, v_cruise=v0)
    b.gps = gps_fix
    dx, dy = _DIR[direction]
    dur = pulse_duration(dv_kmh, peak_g)
    b.half_sine(T_EVENT, dur, (dx * peak_g, dy * peak_g, 0.2 * peak_g))
    b.speed_to(T_EVENT, dur, max(0.0, v0 - dv_kmh))
    b.speed_to(T_EVENT + dur, 2.0, 0.0)
    if second_impact_after_s:
        b.half_sine(T_EVENT + second_impact_after_s, dur, (dx * peak_g * 0.8, dy * peak_g * 0.8, 0.1 * peak_g))
    if fall:  # two-wheeler goes down on its side, ground contact bump, then lies still
        b.roll_to(T_EVENT + 0.2, 0.8, 90.0)
        b.half_sine(T_EVENT + 1.0, 0.03, (0.0, 0.0, 2.0))
    if rollover:
        if profile == "truck":
            b.roll_to(T_EVENT + 0.3, 2.0, 90.0)
        else:
            b.roll_to(T_EVENT + 0.3, 1.5, 180.0)
        i0, i1 = b.idx(T_EVENT + 0.3), b.idx(T_EVENT + 2.3)
        b.lin[i0:i1] += b.rng.normal(0, 0.4, (i1 - i0, 3))
    if power_cut_after_s is not None:
        b.power[b.idx(T_EVENT + power_cut_after_s):] = False
    return b.build("crash", dv_kmh=dv_kmh, peak_g=peak_g, fall=fall, rollover=rollover,
                   direction=direction, expected="crash")


def pothole(profile, seed=0, deep=False) -> Trace:
    """deep=True: long, hard hit (50-70 ms, 8-12 g) that passes the duration check,
    so rejection must come from the Delta-V floor (car/truck) or the roll chain (two-wheeler)."""
    b = _Builder(profile, T_EVENT + 6.0, seed)
    r = b.rng
    pk = r.uniform(4.0, 8.0) * (1.25 if profile == "two_wheeler" else 1.0)
    dur = r.uniform(0.015, 0.030)
    if deep:
        pk, dur = r.uniform(8.0, 12.0), r.uniform(0.050, 0.070)
    b.half_sine(T_EVENT, dur, (-r.uniform(0.3, 0.8), r.uniform(-0.3, 0.3), pk))
    b.half_sine(T_EVENT + dur, dur, (0.0, 0.0, -pk * 0.5))  # rebound
    return b.build("pothole", expected="none", peak_g=pk)


def speed_bump(profile, seed=0) -> Trace:
    b = _Builder(profile, T_EVENT + 6.0, seed)
    pk = b.rng.uniform(1.5, 2.5)
    b.half_sine(T_EVENT, 0.15, (-0.2, 0.0, pk))
    b.half_sine(T_EVENT + 0.4, 0.15, (-0.1, 0.0, pk * 0.8))  # rear axle
    return b.build("speed_bump", expected="none")


def hard_brake(profile, seed=0) -> Trace:
    b = _Builder(profile, T_EVENT + 10.0, seed)
    decel = b.rng.uniform(0.7, 1.0)
    v = b.speed[b.idx(T_EVENT)]
    dur = (v / 3.6) / (decel * G)
    i0, i1 = b.idx(T_EVENT), b.idx(T_EVENT + dur)
    b.lin[i0:i1, 0] -= decel
    b.speed_to(T_EVENT, dur, 0.0)
    return b.build("hard_brake", expected="none")


def unit_drop(profile, seed=0) -> Trace:
    """Unit dropped while parked (installation / maintenance): free fall, hard hit, lands on its side."""
    b = _Builder(profile, T_EVENT + 25.0, seed, v_cruise=0.0)
    r = b.rng
    i0, i1 = b.idx(T_EVENT), b.idx(T_EVENT + 0.3)
    b.lin[i0:i1] -= np.stack([np.zeros(i1 - i0), np.zeros(i1 - i0), np.ones(i1 - i0)], axis=1)
    b.roll_to(T_EVENT, 0.3, 90.0)
    ang = r.uniform(0, 2 * np.pi)
    b.half_sine(T_EVENT + 0.3, 0.008, (30 * math.cos(ang), 30 * math.sin(ang), 10.0))
    return b.build("unit_drop", expected="none")


def drive(profile, minutes=10.0, seed=0, events_per_min=4.0) -> Trace:
    """Long non-crash drive with random potholes, bumps and hard brakes (for false alarms per hour)."""
    dur = minutes * 60.0
    b = _Builder(profile, STILL_S + RAMP_S + dur, seed)
    r = b.rng
    t = STILL_S + RAMP_S + 5.0
    counts = {"pothole": 0, "speed_bump": 0, "hard_brake": 0}
    while t < STILL_S + RAMP_S + dur - 15.0:
        kind = r.choice(["pothole", "pothole", "speed_bump", "hard_brake"])
        if kind == "pothole":
            pk = r.uniform(4.0, 8.0) * (1.25 if profile == "two_wheeler" else 1.0)
            d = r.uniform(0.015, 0.030)
            b.half_sine(t, d, (-r.uniform(0.3, 0.8), r.uniform(-0.3, 0.3), pk))
            b.half_sine(t + d, d, (0.0, 0.0, -pk * 0.5))
        elif kind == "speed_bump":
            pk = r.uniform(1.5, 2.5)
            b.half_sine(t, 0.15, (-0.2, 0.0, pk))
            b.half_sine(t + 0.4, 0.15, (-0.1, 0.0, pk * 0.8))
        else:
            decel = r.uniform(0.5, 0.9)
            b.lin[b.idx(t):b.idx(t + 1.5), 0] -= decel  # brake, no full stop (GPS speed kept simple)
        counts[kind] += 1
        t += r.exponential(60.0 / events_per_min) + 3.0
    return b.build("drive", expected="none", minutes=minutes, counts=counts)
