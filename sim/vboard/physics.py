"""SIMULATED ride physics for the virtual board: one vehicle, streamed sample by sample.

What it models (all our own models, NOT validated against real crash recordings):
- vehicle motion: speed with traffic-like targets, braking limits, curves (lateral accel = v * yaw rate)
- attitude: roll/pitch, so gravity moves between axes on a lean, a fall or a rollover
- road vibration: coloured noise through a chassis resonance, scaled by road type and speed, plus engine buzz
- events rendered as short buffers: crash pulses (haversine + rebound + ringing, sized so the pulse integral
  equals the Delta-V), falls, slides, rollovers, ditch drops, potholes, speed breakers, kerb strikes, braking
- extra channels: barometer (altitude, cabin pressure pulse on airbag deployment), microphone level,
  12 V supply, GPS (1 Hz, noise, outages)
- the sensor itself: mounting misalignment, noise, gyro bias random walk, full-scale clipping

Axes (vehicle frame, as in sim/synth.py): x forward, y left, z up. Accel is specific force in g
(at rest +1 g on z). Gyro in deg/s. Impact sign convention follows sim/synth.py: a frontal impact is -x.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from scipy.signal import lfilter, lfilter_zi

G = 9.80665
EARTH_M_PER_DEG = 111_320.0

# road roughness: vertical vibration RMS in g at 60 km/h on a car chassis (ASSUMPTION)
ROAD_RMS = {"highway": 0.035, "city": 0.07, "rural": 0.14, "ghat": 0.06}
VEHICLE_VIB = {"two_wheeler": 1.6, "car": 1.0, "truck": 1.3}       # chassis stiffness factor (ASSUMPTION)
RESONANCE_HZ = {"two_wheeler": 14.0, "car": 11.0, "truck": 8.0}    # dominant chassis mode (ASSUMPTION)
ENGINE = {"two_wheeler": (38.0, 0.05), "car": (27.0, 0.012), "truck": (18.0, 0.03)}  # Hz, g (ASSUMPTION)
MAX_ACCEL_G = {"two_wheeler": 0.30, "car": 0.25, "truck": 0.12}

# sensor models: full scale and noise (datasheet-order values, ASSUMPTION where not checked)
IMUS = {
    "mpu6050":   {"acc_fs": 16.0,  "acc_noise": 0.012, "gyro_fs": 2000.0, "gyro_noise": 0.25},
    "lsm6dso32": {"acc_fs": 32.0,  "acc_noise": 0.008, "gyro_fs": 2000.0, "gyro_noise": 0.20},
    "icm42688":  {"acc_fs": 16.0,  "acc_noise": 0.004, "gyro_fs": 2000.0, "gyro_noise": 0.10},
}
HIGH_G = {"adxl375": {"acc_fs": 200.0, "acc_noise": 0.06}}


def rot_matrix(yaw_deg: float, pitch_deg: float, roll_deg: float) -> np.ndarray:
    """Rotation vehicle -> sensor frame (Z-Y-X intrinsic)."""
    y, p, r = (math.radians(a) for a in (yaw_deg, pitch_deg, roll_deg))
    cz, sz, cy, sy, cx, sx = math.cos(y), math.sin(y), math.cos(p), math.sin(p), math.cos(r), math.sin(r)
    rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    return (rz @ ry @ rx).T


@dataclass
class Rendered:
    """An event as buffers at the ride's sample rate. Every array has the same length."""
    name: str
    lin: np.ndarray                         # (L, 3) extra specific force, vehicle frame, g
    roll: np.ndarray | None = None          # (L,) absolute roll target, deg (held after the end)
    pitch: np.ndarray | None = None         # (L,) absolute pitch target, deg (held after the end)
    yaw_rate: np.ndarray | None = None      # (L,) extra yaw rate, deg/s
    speed: np.ndarray | None = None         # (L,) absolute speed override, km/h (held after the end)
    vib_gain: np.ndarray | None = None      # (L,) multiplies road vibration
    mic_db: np.ndarray | None = None        # (L,) sound level floor, dB SPL
    baro_dhpa: np.ndarray | None = None     # (L,) cabin pressure pulse, hPa
    alt_dm: float = 0.0                     # altitude change at the end, m (ditch, embankment)
    disables: bool = False                  # vehicle cannot drive on afterwards
    truth: dict = field(default_factory=dict)

    @property
    def n(self) -> int:
        return len(self.lin)


@dataclass
class HwConfig:
    """What is fitted on the board. The default matches the starter kit: ESP32 + MPU6050 only."""
    imu: str = "mpu6050"
    high_g: str | None = None       # "adxl375"
    gps: bool = False
    baro: bool = False
    mic: bool = False
    modem: bool = False             # 4G + SMS on the board
    phone: bool = False             # BLE-tethered phone gives GPS, clock and delivery
    backup_cell: bool = False       # keeps running when 12 V is cut

    @classmethod
    def preset(cls, name: str) -> "HwConfig":
        return {
            "starter": cls(),
            "tethered": cls(imu="lsm6dso32", baro=True, mic=True, phone=True, backup_cell=True),
            "standalone": cls(imu="lsm6dso32", gps=True, baro=True, mic=True, modem=True, backup_cell=True),
            "pro": cls(imu="icm42688", high_g="adxl375", gps=True, baro=True, mic=True, modem=True, backup_cell=True),
        }[name]

    @property
    def has_location(self) -> bool:
        return self.gps or self.phone

    def as_dict(self) -> dict:
        return dict(self.__dict__)


class Ride:
    """One vehicle driving. Call step(n) to get the next n samples of every channel."""

    def __init__(self, profile: str, road: str = "city", fs: float = 200.0, seed: int = 0,
                 cruise_kmh: float | None = None, start=(13.0827, 80.2707), heading_deg: float = 90.0,
                 mount: str = "aligned", parked: bool = False, hw: HwConfig | None = None):
        self.profile, self.road, self.fs, self.dt = profile, road, fs, 1.0 / fs
        self.rng = np.random.default_rng(seed)
        self.hw = hw or HwConfig()
        r = self.rng
        self.t = 0.0
        self.cruise = cruise_kmh if cruise_kmh is not None else {"two_wheeler": 45.0, "car": 60.0, "truck": 50.0}[profile]
        self.v = 0.0 if parked else self.cruise / 3.6        # m/s
        self.v_target = 0.0 if parked else self.cruise / 3.6
        self.parked = parked
        self.disabled = False
        self.lat, self.lon = start
        self.heading = heading_deg
        self.alt = 20.0
        self.roll = self.pitch = 0.0
        self.yaw_rate = 0.0
        self._curve_until = 0.0
        self._next_target = 4.0
        if mount == "aligned":
            ang = r.normal(0, 2.0, 3)
        elif mount == "random":
            ang = np.array([r.uniform(-180, 180), r.uniform(-30, 30), r.uniform(-30, 30)])
        else:
            ang = np.asarray(mount, float)
        self.mount_deg = [round(float(a), 1) for a in ang]
        self.R = rot_matrix(*ang)
        imu = IMUS[self.hw.imu]
        self.imu = imu
        self.gyro_bias = r.normal(0, 0.8, 3)
        self.acc_bias = r.normal(0, 0.02, 3)
        f0 = RESONANCE_HZ[profile]
        w = 2 * math.pi * f0 / fs
        zeta = 0.25
        a1, a2 = -2 * math.exp(-zeta * w) * math.cos(w * math.sqrt(1 - zeta ** 2)), math.exp(-2 * zeta * w)
        self._vb, self._va = np.array([1 + a1 + a2]), np.array([1.0, a1, a2])
        self._vzi = np.tile(lfilter_zi(self._vb, self._va), (3, 1)) * 0.0
        self._engine_phase = 0.0
        self.events: list[tuple[int, Rendered]] = []     # (sample index of start, event)
        self._i = 0
        self.ext_power = True
        self.gps_outage_until = -1.0
        self._gps_last = None
        self.truth_log: list[dict] = []

    # ------------------------------------------------------------------ events
    def add(self, ev: Rendered, at_s: float | None = None) -> None:
        start = self._i if at_s is None else int(round(at_s * self.fs))
        self.events.append((start, ev))
        self.truth_log.append({"t": start / self.fs, "event": ev.name, **ev.truth})

    def state(self) -> dict:
        return {"speed_kmh": self.v * 3.6, "roll": self.roll, "pitch": self.pitch, "profile": self.profile,
                "road": self.road, "parked": self.parked or self.v < 0.3}

    # ------------------------------------------------------------------ driving model
    def _drive(self, n: int):
        """Base speed and yaw for the next n samples (before events)."""
        v = np.empty(n)
        yaw = np.empty(n)
        a_max = MAX_ACCEL_G[self.profile] * G
        r = self.rng
        for k in range(n):
            t = self.t + k * self.dt
            if not (self.parked or self.disabled):
                if t >= self._next_target:
                    spread = {"highway": 0.12, "city": 0.35, "rural": 0.25, "ghat": 0.3}[self.road]
                    self.v_target = max(0.0, self.cruise / 3.6 * (1 + r.normal(0, spread)))
                    if self.road == "city" and r.random() < 0.15:
                        self.v_target = 0.0          # signal / traffic stop
                    self._next_target = t + r.uniform(4, 12)
                dv = np.clip(self.v_target - self.v, -a_max * self.dt, a_max * self.dt)
                self.v = max(0.0, self.v + dv)
                if t >= self._curve_until:
                    p_turn = {"highway": 0.002, "city": 0.006, "rural": 0.004, "ghat": 0.02}[self.road]
                    if r.random() < p_turn * 200 / self.fs:
                        dur = r.uniform(2, 6)
                        self.yaw_rate = r.choice([-1, 1]) * min(25.0, (0.35 * G) / max(self.v, 3) * 57.3) * r.uniform(0.3, 1)
                        self._curve_until = t + dur
                    else:
                        self.yaw_rate *= 0.98
            else:
                self.v = max(0.0, self.v - 3.0 * self.dt) if self.disabled else 0.0
                self.yaw_rate = 0.0
            v[k] = self.v
            yaw[k] = self.yaw_rate
        return v, yaw

    # ------------------------------------------------------------------ main generator
    def step(self, n: int) -> dict:
        fs, dt, r = self.fs, self.dt, self.rng
        v, yaw = self._drive(n)
        lin = np.zeros((n, 3))
        roll = np.full(n, np.nan)
        pitch = np.full(n, np.nan)
        speed_ovr = np.full(n, np.nan)
        vib_gain = np.ones(n)
        mic = np.zeros(n)
        baro_p = np.zeros(n)
        keep = []
        for start, ev in self.events:
            a, b = start - self._i, start - self._i + ev.n      # event span relative to this chunk
            if b <= 0:
                self._finish(ev)
                continue
            keep.append((start, ev))
            if a >= n:
                continue
            lo, hi = max(a, 0), min(b, n)
            src = slice(lo - a, hi - a)
            lin[lo:hi] += ev.lin[src]
            for arr, dst in ((ev.roll, roll), (ev.pitch, pitch), (ev.speed, speed_ovr)):
                if arr is not None:
                    dst[lo:hi] = arr[src]
            if ev.yaw_rate is not None:
                yaw[lo:hi] += ev.yaw_rate[src]
            if ev.vib_gain is not None:
                vib_gain[lo:hi] *= ev.vib_gain[src]
            if ev.mic_db is not None:
                mic[lo:hi] = np.maximum(mic[lo:hi], ev.mic_db[src])
            if ev.baro_dhpa is not None:
                baro_p[lo:hi] += ev.baro_dhpa[src]
            if b <= n:
                self._finish(ev)
                keep.pop()
        self.events = keep
        # speed overrides from events (crash stops the vehicle, slides decay it)
        has_ovr = ~np.isnan(speed_ovr)
        if has_ovr.any():
            v = np.where(has_ovr, speed_ovr / 3.6, v)
            self.v = float(v[-1])
        # attitude: hold last value; events set targets
        roll = self._hold(roll, "roll")
        pitch = self._hold(pitch, "pitch")
        lean = np.zeros(n)
        if self.profile == "two_wheeler":       # a bike leans into curves: tan(lean) = v * yaw_rate / g
            lean = np.degrees(np.arctan(v * np.radians(yaw) / G))
        roll_total = roll + lean
        # longitudinal accel from the speed trace, lateral from the curve
        ax = np.gradient(np.concatenate([[getattr(self, "_v_prev", v[0])], v]))[1:] / dt / G
        self._v_prev = float(v[-1])
        ay = v * np.radians(yaw) / G
        if self.profile == "two_wheeler":
            ay = ay * 0.0                        # leaning bike: lateral force stays in the bike's plane
        lin[:, 0] += ax
        lin[:, 1] += ay
        # gravity in the vehicle frame
        phr, thr = np.radians(roll_total), np.radians(pitch)
        grav = np.stack([-np.sin(thr), np.sin(phr) * np.cos(thr), np.cos(phr) * np.cos(thr)], axis=1)
        # road vibration
        moving = (v > 0.5).astype(float)
        base = ROAD_RMS[self.road] * VEHICLE_VIB[self.profile] * (0.35 + v * 3.6 / 60.0)
        noise = r.normal(0, 1, (3, n))
        vib = np.empty((3, n))
        for k in range(3):
            vib[k], self._vzi[k] = lfilter(self._vb, self._va, noise[k], zi=self._vzi[k])
        vib = vib.T * (base * vib_gain * moving)[:, None] * np.array([0.45, 0.45, 1.0]) * 2.2
        ef, ea = ENGINE[self.profile]
        if not (self.parked or self.disabled):
            ph = self._engine_phase + 2 * np.pi * ef * np.arange(1, n + 1) * dt
            self._engine_phase = float(ph[-1] % (2 * np.pi))
            vib[:, 2] += ea * np.sin(ph)
            vib[:, 0] += ea * 0.4 * np.sin(ph + 1.0)
        true_acc = lin + grav + vib
        # gyro: attitude rates + yaw + vibration-induced noise
        roll_rate = np.gradient(np.concatenate([[getattr(self, "_roll_prev", roll_total[0])], roll_total]))[1:] / dt
        pitch_rate = np.gradient(np.concatenate([[getattr(self, "_pitch_prev", pitch[0])], pitch]))[1:] / dt
        self._roll_prev, self._pitch_prev = float(roll_total[-1]), float(pitch[-1])
        true_gyro = np.stack([roll_rate, pitch_rate, yaw], axis=1) + vib * 4.0
        # sensor: mounting, bias, noise, clipping
        self.gyro_bias += r.normal(0, 0.002, 3)
        imu = self.imu
        acc = true_acc @ self.R.T + self.acc_bias + r.normal(0, imu["acc_noise"], (n, 3))
        gyr = true_gyro @ self.R.T + self.gyro_bias + r.normal(0, imu["gyro_noise"], (n, 3))
        acc_s = np.clip(acc, -imu["acc_fs"], imu["acc_fs"])
        gyr_s = np.clip(gyr, -imu["gyro_fs"], imu["gyro_fs"])
        hg = None
        if self.hw.high_g:
            h = HIGH_G[self.hw.high_g]
            hg = np.clip(true_acc @ self.R.T + r.normal(0, h["acc_noise"], (n, 3)), -h["acc_fs"], h["acc_fs"])
        # position
        dist = v * dt
        hd = np.radians(self.heading + np.cumsum(yaw) * dt)
        self.heading = float(math.degrees(hd[-1]) % 360)
        self.lat += float(np.sum(dist * np.cos(hd))) / EARTH_M_PER_DEG
        self.lon += float(np.sum(dist * np.sin(hd))) / (EARTH_M_PER_DEG * math.cos(math.radians(self.lat)))
        # microphone (dB SPL inside the cabin / at the unit; ASSUMPTION levels)
        road_db = 58 + 20 * np.log10(1 + v * 3.6 / 10) + r.normal(0, 1.5, n)
        mic_db = np.maximum(road_db, mic)
        # barometer: altitude + pulses (hPa); 0.12 hPa per metre near sea level
        baro = 1013.25 - self.alt * 0.12 + baro_p + r.normal(0, 0.02, n)
        t = self.t + np.arange(n) * dt
        self.t += n * dt
        self._i += n
        return {"t": t, "acc": acc_s, "gyro": gyr_s, "high_g": hg, "acc_true": true_acc, "speed_kmh": v * 3.6,
                "mic_db": mic_db, "baro_hpa": baro, "ext_power": self.ext_power,
                "clipped": bool((np.abs(acc) > imu["acc_fs"]).any())}

    def _hold(self, arr: np.ndarray, name: str) -> np.ndarray:
        last = getattr(self, name)
        out = arr.copy()
        for k in range(len(out)):
            if np.isnan(out[k]):
                out[k] = last
            else:
                last = out[k]
        setattr(self, name, float(last))
        return out

    def _finish(self, ev: Rendered) -> None:
        if getattr(ev, "_done", False):
            return
        ev._done = True
        self.alt += ev.alt_dm
        if ev.disables:
            self.disabled = True
            self.v_target = 0.0

    def gps_fix(self) -> dict | None:
        """1 Hz receiver output; None during an outage or before the first fix."""
        if self.t < self.gps_outage_until:
            return None
        r = self.rng
        n_m = r.normal(0, 3.5, 2)
        return {"lat": round(self.lat + n_m[0] / EARTH_M_PER_DEG, 6),
                "lon": round(self.lon + n_m[1] / (EARTH_M_PER_DEG * math.cos(math.radians(self.lat))), 6),
                "speed_kmh": round(max(0.0, self.v * 3.6 + r.normal(0, 0.4)), 1), "heading": round(self.heading),
                "alt_m": round(self.alt + r.normal(0, 2), 1), "sats": int(r.integers(7, 14)), "hdop": round(r.uniform(0.7, 1.6), 1)}


# ---------------------------------------------------------------------- event library
def _haversine(k: int) -> np.ndarray:
    return np.sin(np.pi * (np.arange(k) + 0.5) / k) ** 2


def _crash_pulse(fs: float, dv_kmh: float, dur_s: float, rng) -> np.ndarray:
    """Pulse in g whose integral over time equals dv: haversine main lobe, 12 % rebound, structural ringing."""
    k = max(3, int(round(dur_s * fs)))
    main = _haversine(k)
    reb_k = max(2, int(k * 0.6))
    rebound = -0.12 * _haversine(reb_k)
    shape = np.concatenate([main, rebound])
    tt = np.arange(len(shape)) / fs
    ring = 0.18 * np.sin(2 * np.pi * rng.uniform(35, 60) * tt) * np.exp(-tt / (dur_s * 0.6)) * (shape > 0)
    shape = shape * (1 + ring)
    area = shape.sum() / fs                       # g*s per unit peak
    peak = (dv_kmh / 3.6) / (G * area)
    return shape * peak


DIRS = {"front": (-1.0, 0.0), "rear": (1.0, 0.0), "right": (0.0, 1.0), "left": (0.0, -1.0)}
PULSE_S = {  # main-lobe duration by vehicle and direction (ASSUMPTION, literature-order values)
    "car": {"front": (0.07, 0.12), "rear": (0.09, 0.15), "left": (0.04, 0.07), "right": (0.04, 0.07)},
    "truck": {"front": (0.12, 0.20), "rear": (0.12, 0.20), "left": (0.07, 0.12), "right": (0.07, 0.12)},
    "two_wheeler": {"front": (0.03, 0.08), "rear": (0.05, 0.10), "left": (0.03, 0.06), "right": (0.03, 0.06)},
}


def _span(fs, seconds):
    return max(1, int(round(seconds * fs)))


def ev_crash(ride: Ride, dv_kmh: float, direction: str = "front", post_s: float = 4.0, airbag: bool | None = None,
             name: str = "crash") -> Rendered:
    fs, r = ride.fs, ride.rng
    lo, hi = PULSE_S[ride.profile][direction]
    dur = r.uniform(lo, hi)
    p = _crash_pulse(fs, dv_kmh, dur, r)
    L = len(p) + _span(fs, post_s)
    lin = np.zeros((L, 3))
    dx, dy = DIRS[direction]
    lin[:len(p), 0] += dx * p
    lin[:len(p), 1] += dy * p
    lin[:len(p), 2] += 0.15 * p * r.uniform(0.5, 1.5)
    v0 = ride.state()["speed_kmh"]
    drop = dv_kmh if direction in ("front", "rear") else dv_kmh * 0.5
    v_after = max(0.0, v0 - drop) if direction != "rear" else min(v0 + dv_kmh * 0.3, v0 + 20)
    speed = np.empty(L)
    speed[:len(p)] = np.linspace(v0, v_after, len(p))
    tail = L - len(p)
    speed[len(p):] = v_after * np.exp(-np.arange(tail) / (fs * 0.8))      # skids to a stop
    peak = float(np.abs(p).max())
    if airbag is None:
        airbag = ride.profile in ("car", "truck") and direction == "front" and dv_kmh >= 25
    baro = None
    if airbag:   # cabin pressure pulse a few hPa for ~1 s (ASSUMPTION; airbag inflation into a closed cabin)
        baro = np.zeros(L)
        k0 = int(0.03 * fs)
        k = min(_span(fs, 1.2), L - k0)
        baro[k0:k0 + k] = r.uniform(1.5, 4.0) * np.exp(-np.arange(k) / (0.3 * fs))
    mic = np.zeros(L)
    mic[:_span(fs, 0.4)] = min(145.0, 118 + 0.4 * dv_kmh)
    return Rendered(name, lin, speed=speed, mic_db=mic, baro_dhpa=baro, disables=True,
                    truth={"crash": True, "dv_kmh": round(dv_kmh, 1), "direction": direction,
                           "true_peak_g": round(peak, 1), "pulse_ms": round(dur * 1000), "airbag": bool(airbag)})


def ev_fall(ride: Ride, to_deg: float = 88.0, over_s: float = 0.6, slide: bool = True, name: str = "fall") -> Rendered:
    """Two-wheeler goes down: roll to the side, ground hit, optional slide with scraping, then lies still."""
    fs, r = ride.fs, ride.rng
    k = _span(fs, over_s)
    v0 = ride.state()["speed_kmh"]
    slide_s = (v0 / 3.6) / (0.6 * G) if slide else 0.3
    L = k + _span(fs, slide_s) + _span(fs, 2.0)
    u = np.linspace(0, 1, k)
    roll = np.full(L, to_deg * np.sign(to_deg))
    roll[:k] = to_deg * (1 - np.cos(np.pi * u)) / 2
    lin = np.zeros((L, 3))
    hit = _haversine(_span(fs, 0.025)) * r.uniform(4.0, 9.0)
    lin[k:k + len(hit), 1] -= np.sign(to_deg) * hit
    lin[k:k + len(hit), 2] += hit * 0.4
    s0, s1 = k, k + _span(fs, slide_s)
    lin[s0:s1, 0] -= 0.6                                    # sliding friction
    vib = np.ones(L)
    vib[s0:s1] = 6.0                                        # scraping on tarmac
    vib[s1:] = 0.0
    speed = np.empty(L)
    speed[:k] = v0
    speed[s0:s1] = np.linspace(v0, 0, s1 - s0)
    speed[s1:] = 0.0
    mic = np.zeros(L)
    mic[k:s1] = 100.0
    return Rendered(name, lin, roll=roll, speed=speed, vib_gain=vib, mic_db=mic, disables=True,
                    truth={"crash": True, "fall": True, "roll_deg": to_deg, "slide_s": round(slide_s, 1)})


def ev_highside(ride: Ride) -> Rendered:
    """Rear wheel regains grip mid-slide: bike snaps upright then flips over the high side, hits hard."""
    fs, r = ride.fs, ride.rng
    k1, k2 = _span(fs, 0.25), _span(fs, 0.5)
    L = k1 + k2 + _span(fs, 3.0)
    roll = np.empty(L)
    roll[:k1] = np.linspace(0, -25, k1)
    roll[k1:k1 + k2] = np.linspace(-25, 110, k2)
    roll[k1 + k2:] = 95.0
    lin = np.zeros((L, 3))
    lin[k1 - 5:k1 + 5, 2] += 2.5
    hit = _haversine(_span(fs, 0.03)) * r.uniform(8, 15)
    lin[k1 + k2:k1 + k2 + len(hit), 1] -= hit
    lin[k1 + k2:k1 + k2 + len(hit), 2] += hit * 0.5
    v0 = ride.state()["speed_kmh"]
    speed = np.concatenate([np.full(k1 + k2, v0), np.linspace(v0 * 0.6, 0, L - k1 - k2)])
    vib = np.ones(L)
    vib[k1 + k2:] = 0.0
    mic = np.zeros(L)
    mic[k1 + k2:k1 + k2 + _span(fs, 0.5)] = 115.0
    return Rendered("highside", lin, roll=roll, speed=speed, vib_gain=vib, mic_db=mic, disables=True,
                    truth={"crash": True, "fall": True, "highside": True})


def ev_rollover(ride: Ride, turns: float = 0.5) -> Rendered:
    """Car/truck rolls: continuous roll with a ground hit every quarter turn. turns=0.25 tips on the side."""
    fs, r = ride.fs, ride.rng
    total = 360.0 * turns
    dur = max(0.8, turns * 2.4)
    k = _span(fs, dur)
    L = k + _span(fs, 4.0)
    roll = np.empty(L)
    roll[:k] = total * np.linspace(0, 1, k) ** 1.2
    roll[k:] = total % 360
    lin = np.zeros((L, 3))
    lin[:k] += r.normal(0, 0.5, (k, 3))
    for q in range(1, int(turns * 4) + 1):
        i = int(k * q / (turns * 4)) - 1
        hit = _haversine(_span(fs, 0.04)) * r.uniform(5, 12)
        j = min(L, i + len(hit))
        lin[i:j, 2] += hit[:j - i]
        lin[i:j, 1] += hit[:j - i] * 0.6
    v0 = ride.state()["speed_kmh"]
    speed = np.concatenate([np.linspace(v0, v0 * 0.3, k), np.linspace(v0 * 0.3, 0, L - k)])
    vib = np.concatenate([np.full(k, 3.0), np.zeros(L - k)])
    mic = np.zeros(L)
    mic[:k] = 120.0
    return Rendered("rollover", lin, roll=roll, speed=speed, vib_gain=vib, mic_db=mic, disables=True,
                    truth={"crash": True, "rollover": True, "turns": turns})


def ev_ditch(ride: Ride, drop_m: float = 3.0) -> Rendered:
    """Leaves the road into a ditch: free fall, hard landing, tips over, altitude lower afterwards."""
    fs, r = ride.fs, ride.rng
    t_ff = math.sqrt(2 * drop_m / G)
    kf = _span(fs, t_ff)
    L = kf + _span(fs, 4.0)
    lin = np.zeros((L, 3))
    lin[:kf, 2] -= 1.0                                   # free fall cancels gravity (|a| -> 0)
    v_hit = math.sqrt(2 * G * drop_m) * 3.6
    p = _crash_pulse(fs, v_hit, r.uniform(0.04, 0.08), r)
    lin[kf:kf + len(p), 2] += p
    lin[kf:kf + len(p), 0] -= 0.4 * p
    roll = np.full(L, np.nan)
    tip = 75.0 if ride.profile == "two_wheeler" else 35.0
    kt = _span(fs, 0.8)
    roll[kf:kf + kt] = np.linspace(0, tip, kt)
    roll[kf + kt:] = tip
    roll[:kf] = 0.0
    v0 = ride.state()["speed_kmh"]
    speed = np.concatenate([np.full(kf, v0), np.linspace(v0 * 0.3, 0, L - kf)])
    mic = np.zeros(L)
    mic[kf:kf + _span(fs, 0.4)] = 125.0
    return Rendered("ditch", lin, roll=roll, speed=speed, mic_db=mic, alt_dm=-drop_m, disables=True,
                    vib_gain=np.concatenate([np.ones(kf), np.zeros(L - kf)]),
                    truth={"crash": True, "drop_m": drop_m, "true_peak_g": round(float(p.max()), 1)})


def ev_pothole(ride: Ride, deep: bool = False) -> Rendered:
    fs, r = ride.fs, ride.rng
    pk = r.uniform(8, 13) if deep else r.uniform(3, 8)
    pk *= 1.3 if ride.profile == "two_wheeler" else 1.0
    d = r.uniform(0.04, 0.07) if deep else r.uniform(0.012, 0.03)
    k = _span(fs, d)
    L = 3 * k + _span(fs, 0.3)
    lin = np.zeros((L, 3))
    h = _haversine(k) * pk
    lin[:k, 2] += h
    lin[:k, 0] -= h * r.uniform(0.05, 0.15)
    lin[k:2 * k, 2] -= h * 0.5
    lin[2 * k:3 * k, 2] += h * (0.6 if ride.profile != "two_wheeler" else 0.8)   # rear wheel
    mic = np.zeros(L)
    mic[:3 * k] = r.uniform(82, 95)
    return Rendered("pothole_deep" if deep else "pothole", lin, mic_db=mic,
                    truth={"crash": False, "peak_g": round(pk, 1)})


def ev_speed_breaker(ride: Ride) -> Rendered:
    fs, r = ride.fs, ride.rng
    v = max(ride.state()["speed_kmh"], 5)
    pk = min(3.0, r.uniform(0.8, 1.4) * (v / 25.0))
    wb = {"two_wheeler": 1.3, "car": 2.6, "truck": 4.5}[ride.profile]
    gap = _span(fs, wb / (v / 3.6))
    k = _span(fs, 0.15)
    L = gap + 2 * k + _span(fs, 0.5)
    lin = np.zeros((L, 3))
    h = _haversine(k) * pk
    lin[:k, 2] += h
    lin[k:2 * k, 2] -= h * 0.4
    lin[gap:gap + k, 2] += h * 0.85
    lin[gap + k:gap + 2 * k, 2] -= h * 0.35
    pitch = np.zeros(L)
    pitch[:gap] = 3.0 * np.sin(np.pi * np.linspace(0, 1, gap))
    return Rendered("speed_breaker", lin, pitch=pitch, truth={"crash": False, "peak_g": round(pk, 1)})


def ev_hard_brake(ride: Ride, to_kmh: float = 0.0) -> Rendered:
    fs, r = ride.fs, ride.rng
    v0 = ride.state()["speed_kmh"]
    dec = r.uniform(0.6, 0.95) * (0.85 if ride.profile == "truck" else 1.0)
    dur = max(0.2, (v0 - to_kmh) / 3.6 / (dec * G))
    k = _span(fs, dur)
    L = k + _span(fs, 1.0)
    speed = np.concatenate([np.linspace(v0, to_kmh, k), np.full(L - k, to_kmh)])
    pitch = np.concatenate([np.full(k, -2.5 * dec), np.zeros(L - k)])
    mic = np.zeros(L)
    mic[:k] = r.uniform(80, 95)                         # tyre squeal
    return Rendered("hard_brake", np.zeros((L, 3)), speed=speed, pitch=pitch, mic_db=mic,
                    truth={"crash": False, "decel_g": round(dec, 2)})


def ev_sharp_turn(ride: Ride) -> Rendered:
    fs, r = ride.fs, ride.rng
    v = max(ride.state()["speed_kmh"] / 3.6, 3.0)
    lat = r.uniform(0.4, 0.75)
    yaw = math.degrees(lat * G / v) * r.choice([-1, 1])
    k = _span(fs, r.uniform(1.0, 2.5))
    env = np.sin(np.pi * np.linspace(0, 1, k))
    return Rendered("sharp_turn", np.zeros((k, 3)), yaw_rate=yaw * env, truth={"crash": False, "lat_g": round(lat, 2)})


def ev_kerb(ride: Ride) -> Rendered:
    fs, r = ride.fs, ride.rng
    k = _span(fs, r.uniform(0.015, 0.03))
    L = 2 * k + _span(fs, 0.3)
    lin = np.zeros((L, 3))
    h = _haversine(k) * r.uniform(3, 6)
    side = r.choice([-1, 1])
    lin[:k, 1] += side * h
    lin[:k, 2] += h * 0.6
    lin[k:2 * k, 1] -= side * h * 0.3
    mic = np.zeros(L)
    mic[:2 * k] = 95.0
    return Rendered("kerb_strike", lin, mic_db=mic, truth={"crash": False})


def ev_rough(ride: Ride, seconds: float = 20.0, gain: float = 3.5) -> Rendered:
    k = _span(ride.fs, seconds)
    return Rendered("rough_road", np.zeros((k, 3)), vib_gain=np.full(k, gain), truth={"crash": False})


def ev_device_drop(ride: Ride) -> Rendered:
    """Unit dropped (installation, parked): free fall 0.3 s, hard hit on a corner, lands on its side."""
    fs, r = ride.fs, ride.rng
    kf = _span(fs, 0.3)
    L = kf + _span(fs, 3.0)
    lin = np.zeros((L, 3))
    lin[:kf, 2] -= 1.0
    ang = r.uniform(0, 2 * np.pi)
    hit = _haversine(_span(fs, 0.01)) * r.uniform(20, 40)
    lin[kf:kf + len(hit), 0] += hit * math.cos(ang)
    lin[kf:kf + len(hit), 1] += hit * math.sin(ang)
    lin[kf:kf + len(hit), 2] += hit * 0.4
    roll = np.concatenate([np.linspace(0, 90, kf), np.full(L - kf, 90.0)])
    return Rendered("device_drop", lin, roll=roll, truth={"crash": False})


def ev_parked_tipover(ride: Ride) -> Rendered:
    """Parked bike falls off its stand: slow roll to the side, small hit, no speed."""
    fs, r = ride.fs, ride.rng
    k = _span(fs, r.uniform(0.6, 1.0))
    L = k + _span(fs, 3.0)
    roll = np.concatenate([85 * (1 - np.cos(np.pi * np.linspace(0, 1, k))) / 2, np.full(L - k, 85.0)])
    lin = np.zeros((L, 3))
    hit = _haversine(_span(fs, 0.02)) * r.uniform(2.5, 5)
    lin[k:k + len(hit), 1] -= hit
    return Rendered("parked_tipover", lin, roll=roll, truth={"crash": False})


def ev_parking_bump(ride: Ride) -> Rendered:
    """Parked car nudged by another car: small low-Delta-V push."""
    fs, r = ride.fs, ride.rng
    p = _crash_pulse(fs, r.uniform(2, 5), r.uniform(0.08, 0.15), r)
    L = len(p) + _span(fs, 1.0)
    lin = np.zeros((L, 3))
    lin[:len(p), 0] += p * r.choice([-1, 1])
    return Rendered("parking_bump", lin, truth={"crash": False, "true_peak_g": round(float(p.max()), 1)})


EVENTS = {
    "crash": ev_crash, "fall": ev_fall, "highside": ev_highside, "rollover": ev_rollover, "ditch": ev_ditch,
    "pothole": ev_pothole, "speed_breaker": ev_speed_breaker, "hard_brake": ev_hard_brake,
    "sharp_turn": ev_sharp_turn, "kerb": ev_kerb, "rough": ev_rough, "device_drop": ev_device_drop,
    "parked_tipover": ev_parked_tipover, "parking_bump": ev_parking_bump,
}
