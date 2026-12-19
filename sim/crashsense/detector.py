"""Crash detection state machine (Python reference; firmware/src/detector.cpp mirrors it).

IDLE -> (impact confirmed) -> [two-wheeler: ROLL_CHECK -> INACTIVITY_CHECK] -> CANCEL_WINDOW (15 s)
     -> ALERT_SENT, or -> CANCELLED if the cancel button is pressed. SOS from any state -> ALERT_SENT.
Car/truck also enter CANCEL_WINDOW on a rollover tilt; two-wheeler on a fall tilt (low-side slide).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional

from .config import (ARM_G, CANCEL_WINDOW_S, COOLDOWN_S, FS, INACTIVITY_DPS, INACTIVITY_S,
                     INACTIVITY_TIMEOUT_S, LPF_HZ, MOVING_KMH, MOVING_RECENT_S, MULTI_IMPACT_S,
                     PREBUFFER_S, PROFILES, ROLL_CHECK_S, STALE_FIX_S)
from .filters import AutoZero, Biquad, Orientation, smv
from .ringbuffer import RingBuffer
from .severity import ImpactWindow, classify, pick_accel

__all__ = ["Sample", "Event", "Detector", "run_trace", "CANCEL_WINDOW_S"]


@dataclass
class Sample:
    t: float
    ax: float; ay: float; az: float          # MPU6050 accel, g (clips at +-16)
    gx: float; gy: float; gz: float          # MPU6050 gyro, deg/s
    hax: float; hay: float; haz: float       # ADXL375 accel, g (+-200)
    speed_kmh: Optional[float]               # GPS speed, None = no fix
    lat: Optional[float]
    lon: Optional[float]
    fix_age_s: float = 0.0
    ext_power: bool = True                   # 12 V vehicle supply present


@dataclass
class Event:
    kind: str                # PRE_ALERT | ALERT | CANCELLED
    t: float
    severity: str
    data: dict = field(default_factory=dict)


@dataclass
class _Incident:
    t_impact: float
    trigger: str = "auto"
    peak_g: float = 0.0
    dv_kmh: float = 0.0
    direction: str = "-"
    impacts: int = 0
    last_impact_t: float = -1e9
    rollover: bool = False
    rider_down: bool = False
    high_g: bool = False
    power_cut: bool = False
    speed_unknown: bool = False
    prebuffer: list = field(default_factory=list)


class Detector:
    def __init__(self, profile: str, fs: float = FS):
        self.p = PROFILES[profile]
        self.fs = fs
        self.dt = 1.0 / fs
        self.az = AutoZero(fs)
        self.ori = Orientation(fs)
        self.lp = Biquad.lowpass(LPF_HZ, fs)
        self.rb = RingBuffer(PREBUFFER_S, fs)
        self.state = "IDLE"
        self.log: list[str] = []
        self._init = False
        self._win: Optional[ImpactWindow] = None
        self._win_prebuf: list = []
        self._win_high_g = False
        self._inc: Optional[_Incident] = None
        self._t = 0.0
        self._deadline = 0.0
        self._still_since = 0.0
        self._cw_start = 0.0
        self._done_t = 0.0
        self._speed_seen = False
        self._last_moving_t = -1e9
        self._fix = None  # (lat, lon, time_of_fix)
        self.tilt = 0.0
        self.f_smv = 0.0

    # ---------------------------------------------------------------- helpers
    def _speed_gate(self) -> bool:
        if not self._speed_seen:
            return True  # fail-safe: no GPS speed -> do not block alerts
        return self._t - self._last_moving_t <= MOVING_RECENT_S

    def _start_incident(self, t_impact: float, prebuf: list) -> _Incident:
        inc = _Incident(t_impact=t_impact, prebuffer=prebuf, speed_unknown=not self._speed_seen)
        self._inc = inc
        return inc

    def _add_impact(self, w: ImpactWindow, high_g: bool) -> None:
        inc = self._inc
        inc.impacts += 1
        inc.last_impact_t = self._t
        if w.peak_g > inc.peak_g:
            inc.peak_g = w.peak_g
            inc.direction = w.direction
        inc.dv_kmh = max(inc.dv_kmh, w.delta_v_kmh)
        inc.high_g = inc.high_g or high_g

    def _enter_cancel_window(self) -> list[Event]:
        self.state = "CANCEL_WINDOW"
        self._cw_start = self._t
        inc = self._inc
        sev = classify(inc.peak_g, inc.dv_kmh, inc.rollover, inc.impacts, False, inc.rider_down)
        self.log.append(f"{self._t:.3f} PRE_ALERT {sev}: buzzer+LED on, {CANCEL_WINDOW_S:.0f} s to cancel")
        return [Event("PRE_ALERT", self._t, sev, {"provisional": True})]

    def _alert(self, manual: bool) -> list[Event]:
        inc = self._inc
        sev = classify(inc.peak_g, inc.dv_kmh, inc.rollover, inc.impacts, manual, inc.rider_down)
        flags = []
        if manual:
            flags.append("manual_sos")
        if inc.rollover:
            flags.append("rollover")
        if inc.rider_down:
            flags.append("rider_down")
        if inc.high_g:
            flags.append("high_g_used")
        if inc.power_cut:
            flags.append("power_cut")
        if inc.speed_unknown:
            flags.append("speed_unknown")
        lat = lon = None
        fix_age = None
        if self._fix is None:
            flags.append("no_fix")
        else:
            lat, lon, tfix = self._fix
            fix_age = self._t - tfix
            if fix_age > STALE_FIX_S:
                flags.append("stale_fix")
        pre = inc.prebuffer
        recent = [s.speed_kmh for s in pre[-int(5 * self.fs):] if s.speed_kmh is not None]
        data = {
            "trigger": "manual" if (manual and inc.impacts == 0 and not inc.rider_down and not inc.rollover) else "auto",
            "profile": self.p.name,
            "severity": sev,
            "peak_g": inc.peak_g,
            "delta_v_kmh": inc.dv_kmh,
            "direction": inc.direction,
            "impacts": inc.impacts,
            "rollover": inc.rollover,
            "flags": flags,
            "t_impact": inc.t_impact,
            "t_alert": self._t,
            "lat": lat,
            "lon": lon,
            "fix_age_s": fix_age,
            "speed_before_kmh": max(recent) if recent else None,
            "prebuffer": pre,
        }
        self.state = "ALERT_SENT"
        self._done_t = self._t
        self.log.append(f"{self._t:.3f} ALERT {sev} flags={flags}")
        return [Event("ALERT", self._t, sev, data)]

    def _reset(self, why: str) -> None:
        self.log.append(f"{self._t:.3f} reset to IDLE: {why}")
        self.state = "IDLE"
        self._inc = None

    # ---------------------------------------------------------------- buttons
    def press_cancel(self, t: float) -> list[Event]:
        self._t = t
        if self.state == "CANCEL_WINDOW":
            self.state = "CANCELLED"
            self._done_t = t
            self.log.append(f"{t:.3f} CANCELLED by occupant")
            return [Event("CANCELLED", t, "-", {})]
        why = "alert already sent" if self.state == "ALERT_SENT" else f"no pending alert (state {self.state})"
        self.log.append(f"{t:.3f} cancel ignored: {why}")
        return []

    def press_sos(self, t: float) -> list[Event]:
        self._t = t
        if self.state == "ALERT_SENT":
            self.log.append(f"{t:.3f} SOS ignored: alert already sent")
            return []
        if self._inc is None:
            inc = self._start_incident(t, self.rb.snapshot())
            inc.trigger = "manual"
        return self._alert(manual=True)

    # ---------------------------------------------------------------- main step
    def step(self, s: Sample) -> list[Event]:
        self._t = s.t
        out: list[Event] = []
        mpu = (s.ax, s.ay, s.az)
        acc, high_g = pick_accel(mpu, (s.hax, s.hay, s.haz))
        if not self._init:
            self.ori.reset(acc)
            self._init = True
        if self.az.update(acc, (s.gx, s.gy, s.gz), s.speed_kmh) and self.state == "IDLE":
            self.ori.reset(self.az.gravity)
        b = self.az.gyro_bias
        gyro = (s.gx - b[0], s.gy - b[1], s.gz - b[2])
        self.ori.update(acc, gyro)
        lin = self.ori.remove_gravity(acc)
        self.f_smv = f = self.lp.step(smv(*lin))
        self.tilt = tilt = self.ori.tilt_deg
        self.rb.push(s)

        if s.speed_kmh is not None:
            self._speed_seen = True
            if s.speed_kmh >= MOVING_KMH:
                self._last_moving_t = s.t
        if s.lat is not None and s.lon is not None:
            self._fix = (s.lat, s.lon, s.t - s.fix_age_s)
        if self._inc is not None and not s.ext_power:
            self._inc.power_cut = True

        # impact windows run in every state except the terminal ones
        if self.state not in ("ALERT_SENT", "CANCELLED"):
            if self._win is None and f >= ARM_G:
                self._win = ImpactWindow(self.fs)
                self._win_prebuf = self.rb.snapshot()
                self._win_high_g = False
            if self._win is not None:
                self._win.add(lin, f, self.p.impact_g)
                self._win_high_g = self._win_high_g or high_g
                if self._win.closed:
                    out += self._window_closed(self._win)
                    self._win = None

        st = self.state
        if st == "IDLE":
            if tilt >= self.p.rollover_deg and self._speed_gate():
                inc = self._start_incident(s.t, self.rb.snapshot())
                if self.p.needs_fall:
                    self.log.append(f"{s.t:.3f} fall tilt {tilt:.0f} deg without impact spike")
                    self._to_inactivity()
                else:
                    inc.rollover = True
                    out += self._enter_cancel_window()
        elif st == "ROLL_CHECK":
            if tilt >= self.p.rollover_deg:
                self._to_inactivity()
            elif s.t > self._deadline:
                self._reset("impact but no fall within 2 s (two-wheeler chain)")
        elif st == "INACTIVITY_CHECK":
            if tilt < self.p.rollover_deg * 0.5:
                self._reset("vehicle upright again")
            else:
                if max(abs(gyro[0]), abs(gyro[1]), abs(gyro[2])) >= INACTIVITY_DPS:
                    self._still_since = s.t
                if s.t - self._still_since >= INACTIVITY_S:
                    self._inc.rider_down = True
                    out += self._enter_cancel_window()
                elif s.t > self._deadline:
                    self._reset("movement continued after fall (rider likely OK)")
        elif st == "CANCEL_WINDOW":
            if not self.p.needs_fall and tilt >= self.p.rollover_deg:
                self._inc.rollover = True
            if s.t - self._cw_start >= CANCEL_WINDOW_S - 1e-9:
                out += self._alert(manual=False)
        elif st in ("ALERT_SENT", "CANCELLED"):
            if s.t - self._done_t >= COOLDOWN_S and tilt < self.p.rollover_deg * 0.5:
                self._reset("cooldown over")
        return out

    def _to_inactivity(self) -> None:
        self.state = "INACTIVITY_CHECK"
        self._still_since = self._t
        self._deadline = self._t + INACTIVITY_TIMEOUT_S

    def _window_closed(self, w: ImpactWindow) -> list[Event]:
        need = math.ceil(self.p.min_duration_ms * self.fs / 1000.0 - 1e-9)
        if w.n_above < need:
            return []
        if self.state == "IDLE":
            if not self._speed_gate():
                self.log.append(f"{self._t:.3f} impact ignored: vehicle not moving (parked / unit handled)")
                return []
            if w.delta_v_kmh < self.p.min_dv_kmh:
                self.log.append(f"{self._t:.3f} impact ignored: dV {w.delta_v_kmh:.1f} km/h < {self.p.min_dv_kmh}")
                return []
            self._start_incident(self._t - w.n_samples * self.dt, self._win_prebuf)
            self._add_impact(w, self._win_high_g)
            if self.p.needs_fall:
                self.state = "ROLL_CHECK"
                self._deadline = self._t + ROLL_CHECK_S
                return []
            return self._enter_cancel_window()
        if self._inc is not None and self._t - self._inc.last_impact_t <= MULTI_IMPACT_S:
            self._add_impact(w, self._win_high_g)
        elif self._inc is not None and self._inc.impacts == 0:
            self._add_impact(w, self._win_high_g)
        return []


def run_trace(det: Detector, trace, buttons=None) -> list[Event]:
    """Feed a trace (list of Sample, or object with .samples) through a detector.
    buttons: list of (t, "cancel" | "sos"), applied at the first sample with s.t >= t."""
    samples = getattr(trace, "samples", trace)
    pending = sorted(buttons or [])
    out: list[Event] = []
    for s in samples:
        while pending and pending[0][0] <= s.t + 1e-9:
            _, b = pending.pop(0)
            out += det.press_cancel(s.t) if b == "cancel" else det.press_sos(s.t)
        out += det.step(s)
    return out
