"""The virtual board: a SIMULATED ESP32 that behaves like the firmware, fed by physics.Ride.

It runs the same Python reference detector the firmware mirrors (sim/crashsense), the same outbox with
SMS fallback, and builds the same alert payload. Gaps of the real starter build are kept on purpose:
- no GPS: speed is unknown, so the speed gate fails open; no location; the clock is uptime
  (event ids stay unique: firmware 0.4 adds the boot counter and alert number)
- no backup cell: a 12 V cut kills the board and anything queued
- starter "SMS" goes over the same link as HTTP, so it fails when the link is down
Packets it would send are collected in `outgoing` (path, body); a transport delivers them.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np

from crashsense.detector import Detector, Sample
from crashsense.outbox import Outbox
from crashsense.payload import build_payload

from . import physics as P
from .scenarios import PLACES, SCENARIOS, Scenario

FS = 200.0
TICK_S = 0.1                 # one telemetry packet per tick
TELEMETRY_FS = 100           # samples sent to the dashboard are decimated to 100 Hz
SOURCE = "VIRTUAL BOARD"


@dataclass
class Outcome:
    scenario: str
    expected: str
    result: str = "none"            # none | cancelled | alert | dead
    pre_alert_t: float | None = None
    alert_t: float | None = None
    delivered_t: float | None = None
    channel: str | None = None      # http | sms
    severity: str | None = None
    flags: list = field(default_factory=list)
    peak_g_seen: float | None = None
    dv_kmh: float | None = None
    clipped: bool = False
    event_id: str | None = None
    truth: list = field(default_factory=list)
    notes: list = field(default_factory=list)

    @property
    def passed(self) -> bool:
        if self.expected == "alert":
            return self.result == "alert" and self.delivered_t is not None
        return self.result == self.expected

    def public(self) -> dict:
        d = dict(self.__dict__)
        d["passed"] = self.passed
        return d


class VirtualBoard:
    def __init__(self, scenario: Scenario | str, hw: P.HwConfig | str = "starter", seed: int = 0,
                 device_id: str | None = None, mount: str = "aligned", start_epoch: float | None = None,
                 start: tuple[float, float] | None = None, city: str | None = None):
        sc = SCENARIOS[scenario] if isinstance(scenario, str) else scenario
        self.sc = sc
        self.hw = P.HwConfig.preset(hw) if isinstance(hw, str) else hw
        self.rng = np.random.default_rng(seed)
        self.plan = sc.build(self.rng)
        self.ride = P.Ride(sc.profile, sc.road, FS, seed=seed + 1, cruise_kmh=self.plan.cruise_kmh or None,
                           start=start or PLACES[sc.place], mount=mount, parked=sc.parked or self.plan.cruise_kmh == 0, hw=self.hw)
        self.det = Detector(sc.profile, FS)
        self.outbox = Outbox()
        self.device_id = device_id or f"VB-{sc.profile[:3].upper()}-{seed:04d}"
        self.epoch0 = time.time() if start_epoch is None else start_epoch
        self.out = Outcome(sc.id, sc.expected)
        self.outgoing: list[tuple[str, dict]] = []
        self.alive = True
        self.t = 0.0
        self._pending_events = sorted(self.plan.events)
        self._faults = sorted(self.plan.faults)
        self._active: dict[str, float] = {}
        self._fix = None
        self._next_fix = 0.0
        self._cancel_at = None
        self._sos_done = False
        self._buttons = {"cancel": False, "sos": False}
        self._last_comms = -1.0
        self._window_sent = False
        self._recent = []               # last 3 s of (acc, gyro) at FS for the incident window
        self._aux = []                  # last 12 s of (mic_db, baro_hpa) when fitted, for sensor fusion
        self.state = "IDLE"
        self.city = city
        self.boot = int(self.rng.integers(1, 500))     # power-on counter the firmware keeps in flash
        self._seq = 0
        self._ev_out: list[str] = []
        self._window = None

    # ------------------------------------------------------------------ links
    def _link_up(self) -> bool:
        return "net_down" not in self._active

    def _send_http(self, payload: dict) -> bool:
        if not self._link_up():
            return False
        self.outgoing.append(("/api/incidents", payload))
        self._delivered("http")
        return True

    def _send_sms(self, text: str) -> bool:
        real_sms = self.hw.modem or self.hw.phone
        if not real_sms and not self._link_up():
            return False                 # starter build: the "SMS" rides the same Wi-Fi link
        self.outgoing.append(("/api/sms", {"text": text}))
        self._delivered("sms")
        return True

    def _delivered(self, ch: str):
        if self.out.delivered_t is None:
            self.out.delivered_t, self.out.channel = round(self.t, 2), ch

    def _epoch(self) -> int:
        if self.hw.has_location and self._fix is not None:
            return int(self.epoch0 + self.t)          # GNSS / phone time
        return int(self.t)                             # firmware fallback: seconds since boot (P0 bug kept)

    # ------------------------------------------------------------------ main loop
    def step(self, dt: float = TICK_S) -> list[tuple[str, dict]]:
        """Advance dt seconds. Returns the packets produced in this step."""
        self.outgoing = []
        if not self.alive:
            return []
        n = int(round(dt * FS))
        t_end = self.t + dt
        while self._pending_events and self._pending_events[0][0] < t_end:
            at, name, kw = self._pending_events.pop(0)
            self.ride.add(P.EVENTS[name](self.ride, **kw), at_s=at)
        while self._faults and self._faults[0][0] < t_end:
            at, fault, dur = self._faults.pop(0)
            self._active[fault] = at + dur
            if fault == "gps_loss":
                self.ride.gps_outage_until = at + dur
            if fault == "power_cut":
                self.ride.ext_power = False
                if not self.hw.backup_cell:
                    self.alive = False
                    self.out.result = "dead" if self.out.result == "none" else self.out.result
                    self.out.notes.append(f"{at:.1f}s 12 V cut, no backup cell: board OFF, queue lost")
                    if self.out.alert_t is not None and self.out.delivered_t is None:
                        self.out.result = "dead"
                    return []
        for f, until in list(self._active.items()):
            if self.t >= until:
                self._active.pop(f)
        d = self.ride.step(n)
        self.out.clipped |= d["clipped"]
        has_loc = self.hw.has_location
        samples = []
        for k in range(n):
            t = float(d["t"][k])
            if has_loc and t >= self._next_fix:
                self._next_fix = np.floor(t) + 1.0
                fx = self.ride.gps_fix()
                if fx is not None:
                    self._fix = (fx, t)
            a, g = d["acc"][k], d["gyro"][k]
            self._recent.append((a, g))
            if self.hw.mic or self.hw.baro:
                self._aux.append((float(d["mic_db"][k]) if self.hw.mic else None,
                                  float(d["baro_hpa"][k]) if self.hw.baro else None))
            if "sensor_fault" in self._active:
                continue                               # I2C read failed: firmware skips the tick
            hg = d["high_g"][k] if d["high_g"] is not None else a
            fx = self._fix
            fresh = fx is not None and t - fx[1] < 5.0
            s = Sample(t, float(a[0]), float(a[1]), float(a[2]), float(g[0]), float(g[1]), float(g[2]),
                       float(hg[0]), float(hg[1]), float(hg[2]),
                       fx[0]["speed_kmh"] if fresh else None,
                       fx[0]["lat"] if fresh else None, fx[0]["lon"] if fresh else None,
                       (t - fx[1]) if fresh else 0.0, bool(d["ext_power"]) or not self.hw.backup_cell)
            evs = self.det.step(s)
            evs += self._buttons_at(t)
            for e in evs:
                self._handle(e)
            if k % 2 == 0:
                samples.append([round(float(v), 3) for v in (*a, *g)])
        self._recent = self._recent[-int(3 * FS):]
        self._aux = self._aux[-int(12 * FS):]
        self.t = t_end
        if self.outbox.pending and self.t - self._last_comms >= 1.0:
            self._last_comms = self.t
            self.outbox.tick(self.t, self._send_http, self._send_sms)
        self.state = self.det.state
        self.outgoing.append(("/api/telemetry", self._telemetry(samples, d)))
        return self.outgoing

    def _buttons_at(self, t: float):
        evs = []
        r = self.plan.rider
        if self._cancel_at is not None and t >= self._cancel_at:
            self._cancel_at = None
            self._buttons["cancel"] = True
            evs += self.det.press_cancel(t)
        if "sos_at" in r and not self._sos_done and t >= r["sos_at"]:
            self._sos_done = True
            self._buttons["sos"] = True
            evs += self.det.press_sos(t)
        return evs

    def press_cancel(self):
        self._buttons["cancel"] = True
        for e in self.det.press_cancel(self.t):
            self._handle(e)

    def press_sos(self):
        self._buttons["sos"] = True
        for e in self.det.press_sos(self.t):
            self._handle(e)

    def _handle(self, e):
        o = self.out
        self._ev_out.append({"PRE_ALERT": "pre_alert", "CANCELLED": "cancelled", "ALERT": "alert"}[e.kind])
        if e.kind == "PRE_ALERT":
            self._window = self._incident_window()
            o.pre_alert_t = round(e.t, 2)
            o.result = "pre_alert"
            if "cancel_after_s" in self.plan.rider:
                self._cancel_at = e.t + self.plan.rider["cancel_after_s"]
        elif e.kind == "CANCELLED":
            o.result = "cancelled"
        elif e.kind == "ALERT":
            if e.data["trigger"] == "manual" and o.pre_alert_t is None:
                self._ev_out.append("sos")
                self._window = self._incident_window()
            o.result = "alert"
            o.alert_t = round(e.t, 2)
            o.severity = e.severity
            o.flags = list(e.data["flags"])
            o.peak_g_seen = round(e.data["peak_g"], 1)
            o.dv_kmh = round(e.data["delta_v_kmh"], 1)
            self._seq += 1
            p = build_payload(e, self.device_id, self._epoch(), self.boot, self._seq)   # firmware 0.4 event id
            p["source"] = SOURCE
            o.event_id = p["event_id"]
            if not self.outbox.enqueue(p, self.t):
                o.notes.append("outbox refused the alert (duplicate event_id)")
            self._last_comms = -1.0

    def _incident_window(self) -> dict:
        """Last 2 s of samples at 100 Hz, the window the dashboard's ML scorer expects."""
        rec = self._recent[-int(2 * FS):][::2]
        w = {"fs": 100, "accel_g": [[round(float(v), 3) for v in a] for a, _ in rec],
             "gyro_dps": [[round(float(v), 2) for v in g] for _, g in rec], "source": SOURCE}
        if self._aux and self.hw.mic:       # loudest moment in the last 12 s (the impact is before the alert)
            w["mic_db"] = round(max(m for m, _ in self._aux), 1)
        if self._aux and self.hw.baro:      # cabin pressure pulse above the resting level
            b = np.array([x for _, x in self._aux])
            w["baro_jump_hpa"] = round(float(b.max() - np.median(b)), 2)
        return w

    def _telemetry(self, samples, d) -> dict:
        det_state = self.det.state
        fx = self._fix[0] if self._fix else None
        body = {"device_id": self.device_id, "source": SOURCE, "detector": "onboard", "fw": "cs-fw 0.4.0 (virtual)",
                "boot": self.boot, "fs": TELEMETRY_FS, "samples": samples,
                "profile": self.sc.profile, "scenario": self.sc.id, "t": round(self.t, 2),
                "state": det_state, "buttons": dict(self._buttons),
                "led": det_state not in ("IDLE",), "buzzer": det_state == "CANCEL_WINDOW",
                "ext_power": bool(d["ext_power"]), "hw": self.hw.as_dict(), "mount_deg": self.ride.mount_deg,
                "speed_true_kmh": round(float(d["speed_kmh"][-1]), 1), "faults": sorted(self._active)}
        body["truth"] = {"lat": round(self.ride.lat, 6), "lon": round(self.ride.lon, 6),
                         "heading": round(self.ride.heading), "speed_kmh": body["speed_true_kmh"],
                         "note": "simulation ground truth, for the map only"}
        if self.city:
            body["city"] = self.city
        if self._ev_out:
            body["events"] = self._ev_out
            self._ev_out = []
        if self._window is not None:
            body["window"] = self._window
            self._window = None
        if self.hw.has_location and fx is not None and self.ride.t >= self.ride.gps_outage_until:
            body["gps"] = fx
        if self.hw.baro:
            body["baro_hpa"] = round(float(d["baro_hpa"].mean()), 2)
            body["baro_max_hpa"] = round(float(d["baro_hpa"].max()), 2)
        if self.hw.mic:
            body["mic_db"] = round(float(d["mic_db"].max()), 1)
        self._buttons = {"cancel": False, "sos": False}
        return body

    def run(self, dt: float = TICK_S) -> Outcome:
        """Run the whole scenario as fast as possible (no transport)."""
        while self.t < self.plan.duration_s and self.alive:
            self.step(dt)
        while self.alive and self.outbox.pending and self.t < self.plan.duration_s + 120:
            self.step(dt)                      # keep retrying a little longer when the link is down
        o = self.out
        if o.result == "pre_alert":
            o.result = "stuck_pre_alert"
        o.truth = self.ride.truth_log
        if o.result == "alert" and o.delivered_t is None and self.alive:
            o.notes.append("alert raised but never delivered")
        return o
