"""The digital-twin world: 5 cities, crash units (virtual + the real ESP32), 100 ambulances, 25 hospitals.

Crashes arrive ONE AT A TIME (Poisson arrivals, mean interval adjustable). Each runs the full chain:
impact detected -> safing check -> airbag decision -> GPS fix -> severity scored -> 10 s cancel window ->
alert (eCall-shaped MSD) -> dispatched -> en_route -> on_scene -> to_hospital -> closed.
A hard shake or a SOS press on the real ESP32 creates a live incident through the same chain.

Every state change is passed to listeners as a small event dict:
  incident_created | incident_updated | ambulance_moved | unit_status | hospital_updated
SIMULATED unless marked LIVE HARDWARE. Ambulances drive at SPEEDUP x real speed (shown on screen).
"""
from __future__ import annotations

import collections
import itertools
import math
import time

import numpy as np

from ml import imu_synth as S
from ml.model import Scorer
from twin.hazards import KINDS as HAZARD_KINDS, HazardMap

from . import sensors as X
from .geo import CITIES, Grid, Mover, fake_hospitals, haversine_km
from .msd import build_msd

TICK_S = 0.5
SPEEDUP = 10.0             # ambulance movement speed-up (simulated time); shown on screen
AMB_KMH = 40.0             # base urban ambulance speed before the city traffic factor
CANCEL_S = 10.0
MOBILISE_S = 3.0           # crew mobilisation after dispatch (screen seconds)
SCENE_S = 6.0
KEEP_INCIDENTS = 200
SHAKE_G = 2.5              # |a| on the real MPU6050 that starts a live window capture
HW_COOLDOWN_S = 8.0
FALSE_TRIGGER_P = 0.18     # share of scheduled triggers that are hard negatives (pothole, dropped unit...)
CRASH_MIX = {"minor_crash": 0.36, "moderate_crash": 0.30, "severe_crash": 0.20, "rollover": 0.14}
FALSE_MIX = {"pothole": 0.45, "device_drop": 0.25, "hard_braking": 0.15, "speed_breaker": 0.15}
INC_STATES = ["detected", "cancel_window", "alert", "dispatched", "en_route", "on_scene", "to_hospital", "closed",
              "false_alarm"]


def _r(x, n=5):
    return None if x is None else round(float(x), n)


def triage_hints(inc: dict) -> list[str]:
    """Mechanism-of-injury prompts for the receiving team (field-triage style). Prompts, not a diagnosis."""
    out = []
    dv, veh, d = inc.get("delta_v_kmh") or 0, inc.get("vehicle_type") or "car", inc.get("direction")
    if inc.get("severity_class") in ("severe", "critical") or dv >= 40:
        out.append("High-energy mechanism: consider trauma team activation")
    if d == "rollover":
        out.append("Rollover: spinal precautions; ask about ejection")
    if d in ("left", "right"):
        out.append("Side impact: check chest, abdomen and pelvis")
    if d == "front" and dv >= 25:
        out.append("Frontal: steering-wheel and lower-limb injuries likely")
    if veh == "two_wheeler":
        out.append("Two-wheeler: head injury likely; helmet off only by trained staff with in-line support")
    if (inc.get("airbag") or {}).get("deploy"):
        out.append("Airbag deployed: face, eyes, forearms")
    if (inc.get("occupants") or 1) > 1:
        out.append(f"{inc['occupants']} occupants reported by the seat sensors (SIMULATED)")
    return out or ["Low-energy mechanism by the unit's numbers: assess as usual"]


class Unit:
    """One crash unit (vehicle). kind = 'virtual' (all SIMULATED) or 'hardware' (ESP32 signals LIVE)."""

    def __init__(self, uid, city, grid, rng, kind="virtual", tel: X.Telemetry | None = None):
        self.id, self.city, self.kind, self.grid, self.rng, self.tel = uid, city, kind, grid, rng, tel
        self.node = grid.random_node(rng)
        self.lat, self.lon = grid.node(*self.node)
        self.mover = Mover([(self.lat, self.lon)])
        self.heading, self.speed_kmh = 0.0, 0.0
        self.cruise = float(rng.uniform(25, 55))
        self.sats = int(rng.integers(7, 13))
        self.in_tunnel, self.tunnel_until = False, 0.0
        self.incident_id, self.phase, self.last_window, self.stopped_until = None, "idle", None, None
        self.safing = X.SafingAccelerometer(rng)
        self.airbag = X.AirbagController(self.safing, rng)
        self.seats = X.VirtualSeats(rng)
        self.vehicle = X.VirtualVehicle(self, rng)
        self.driver = X.DriverProfile(CITIES[city]["plate"], rng, uid)
        gps, imu, io = X.VirtualGps(self, CITIES[city]["alt_m"], rng), X.VirtualImu(self, rng), X.VirtualButtons(self)
        if tel is not None:   # the real ESP32: IMU and buttons LIVE now, GPS LIVE once the firmware sends it
            gps = X.Fallback(X.TelemetrySensor("gps", tel, X.tel_gps), gps)
            imu = X.Fallback(X.TelemetrySensor("imu", tel, X.tel_imu), imu)
            io = X.Fallback(X.TelemetrySensor("io", tel, X.tel_buttons), io)
        self.sensors = {"gps": gps, "imu": imu, "io": io, "safing": self.safing, "airbag": self.airbag,
                        "seats": self.seats, "vehicle": self.vehicle, "driver": self.driver,
                        "diagnostics": X.Diagnostics(self, rng, tel)}
        # hardware-only state
        self.buf = collections.deque(maxlen=600)
        self.buf_total = 0
        self.pending = None
        self.cooldown_until = 0.0
        self.prev_cancel = self.prev_sos = False

    def io_state(self):
        return {"led_on": self.phase != "idle", "buzzer_on": self.phase == "cancel_window",
                "firmware_state": {"idle": "IDLE", "cancel_window": "PRE_ALERT"}.get(self.phase, "ALERT")}

    @property
    def connected(self):
        return self.tel is not None and self.tel.fresh()

    def move(self, dt_s, now):
        if self.kind == "vboard":
            tr = (self.tel.last or {}).get("truth") if self.tel else None
            if tr:
                self.lat, self.lon = tr["lat"], tr["lon"]
                self.heading, self.speed_kmh = float(tr.get("heading") or 0), float(tr.get("speed_kmh") or 0)
            return
        if self.incident_id or (self.stopped_until and now < self.stopped_until):
            self.speed_kmh = 0.0
            return
        if self.mover.done:
            dest = self.grid.random_node(self.rng)
            self.mover.set_path(self.grid.path(self.grid.nearest_node(self.lat, self.lon), dest, self.rng))
            self.cruise = float(self.rng.uniform(25, 55))
        self.speed_kmh = max(0.0, self.cruise + float(self.rng.normal(0, 3)))
        self.mover.advance(self.speed_kmh * dt_s / 3600)
        p = self.mover.position()
        if p:
            self.lat, self.lon = p
            self.heading = self.mover.heading
        if self.in_tunnel and now >= self.tunnel_until:
            self.in_tunnel = False
        elif not self.in_tunnel and self.rng.random() < 0.0015:     # GPS drop: tunnel / underpass
            self.in_tunnel, self.tunnel_until = True, now + float(self.rng.uniform(8, 20))
        self.sats = int(np.clip(self.sats + self.rng.integers(-1, 2), 5, 14))
        self.vehicle.tick(dt_s)

    def snapshot(self):
        return {"id": self.id, "city": self.city, "kind": self.kind, "connected": self.connected,
                "incident_id": self.incident_id, "phase": self.phase,
                "sensors": {k: s.read() for k, s in self.sensors.items()}}

    def compact(self):
        state = "incident" if self.incident_id else ("tunnel" if self.in_tunnel else "ok")
        return [self.id, _r(self.lat), _r(self.lon), round(self.heading), round(self.speed_kmh), state, self.kind]


class World:
    def __init__(self, seed: int = 7, clock=time.monotonic, scorer: Scorer | None = None, vehicles_per_city: int = 8,
                 ambulances_per_city: int = 20, als_per_city: int = 6):
        self.rng = np.random.default_rng(seed)
        self.clock = clock
        self.scorer = scorer if scorer is not None else Scorer()
        self.listeners = []
        self.vboard_press = None     # set by dashboard/vboard.py: (unit_id, "cancel" | "sos") -> bool
        self.settings = {"crash_interval_s": 10.0, "paused": False, "speedup": SPEEDUP, "cancel_s": CANCEL_S}
        self.grids = {c: Grid(c, self.rng) for c in CITIES}
        self.hospitals = {c: fake_hospitals(c, self.grids[c], self.rng) for c in CITIES}
        self.hazards = HazardMap(self.grids, np.random.default_rng(seed + 101), now=clock())
        self.units: dict[str, Unit] = {}
        self.ambulances: dict[str, dict] = {}
        for c, meta in CITIES.items():
            g = self.grids[c]
            for k in range(vehicles_per_city):
                uid = f"VEH-{meta['code']}-{k + 1:02d}"
                self.units[uid] = Unit(uid, c, g, self.rng)
            for k in range(ambulances_per_city):
                node = g.random_node(self.rng)
                lat, lon = g.node(*node)
                aid = f"{meta['code']}-{'A' if k < als_per_city else 'B'}{k + 1:02d}"
                self.ambulances[aid] = {"id": aid, "city": c, "type": "ALS" if k < als_per_city else "BLS",
                                        "status": "available", "lat": lat, "lon": lon, "heading": 0.0,
                                        "station": node, "incident": None, "leg": None, "eta_min": None,
                                        "returning": False, "_mover": None, "_until": None, "_dirty": True}
        self.incidents: collections.OrderedDict[str, dict] = collections.OrderedDict()
        self._ids = itertools.count(1)
        self._last = clock()
        self._next_crash = self._last + self._exp()
        self._next_beds = self._last + 15
        self.stats = {"created": 0, "false_alarms": 0, "dispatched": 0, "closed": 0, "dispatch_latency_s": [],
                      "eta_min": [], "inference_ms": [], "hw_incidents": 0}

    # ------------------------------------------------------------------ events
    def on(self, fn):
        self.listeners.append(fn)

    def emit(self, ev: dict):
        for fn in list(self.listeners):
            fn(ev)

    def _exp(self):
        return float(self.rng.exponential(max(1.0, self.settings["crash_interval_s"])))

    # ------------------------------------------------------------------ views
    def amb_public(self, a):
        return {k: v for k, v in a.items() if not k.startswith("_") and k != "station"} | \
               {"path": [[_r(p[0]), _r(p[1])] for p in a["_mover"].pts] if a["_mover"] else None}

    def inc_public(self, inc, with_imu=True):
        out = {k: v for k, v in inc.items() if not k.startswith("_")}
        if not with_imu:
            out.pop("imu", None)
            out.pop("msd", None)
        return out

    def data_mode(self):
        hw = [u for u in self.units.values() if u.kind == "hardware"]
        live = [u.id for u in hw if u.connected]
        vb = [u.id for u in self.units.values() if u.kind == "vboard" and u.connected]
        return {"mode": "LIVE HARDWARE CONNECTED" if live else ("VIRTUAL BOARDS RUNNING" if vb else "SIMULATED DATA"),
                "live_units": live, "virtual_boards": vb,
                "hardware_units": [u.id for u in hw],
                "real_signals": ["MPU6050 accel/gyro", "CANCEL button", "SOS button", "LED state", "buzzer state"],
                "note": "Only the ESP32's IMU, buttons, LED and buzzer are real. Every other value is SIMULATED."}

    def hello(self):
        return {"type": "hello", "data_mode": self.data_mode(), "settings": self.settings,
                "incidents": [self.inc_public(i, with_imu=False) for i in reversed(self.incidents.values())],
                "ambulances": [self.amb_public(a) for a in self.ambulances.values()],
                "units": [u.compact() for u in self.units.values()],
                "hospitals": [{k: v for k, v in h.items() if k != "node"} for hs in self.hospitals.values() for h in hs],
                "cities": {c: {"code": m["code"], "box": m["box"]} for c, m in CITIES.items()},
                "model": self.scorer.kind}

    def live_metrics(self):
        st = self.stats
        by_status = collections.Counter(i["status"] for i in self.incidents.values())
        amb = collections.Counter(a["status"] for a in self.ambulances.values())
        per_city = {c: collections.Counter(a["status"] for a in self.ambulances.values() if a["city"] == c) for c in CITIES}

        def mean(v):
            return round(sum(v) / len(v), 2) if v else None
        return {"incidents_created": st["created"], "false_alarms": st["false_alarms"],
                "false_alarm_rate": round(st["false_alarms"] / st["created"], 3) if st["created"] else None,
                "dispatched": st["dispatched"], "closed": st["closed"], "hardware_incidents": st["hw_incidents"],
                "incidents_by_status": dict(by_status), "ambulances_by_status": dict(amb),
                "ambulances_by_city": {c: dict(v) for c, v in per_city.items()},
                "mean_detect_to_dispatch_s": mean(st["dispatch_latency_s"][-100:]),
                "mean_eta_min_real": mean(st["eta_min"][-100:]),
                "mean_inference_ms": mean(st["inference_ms"][-100:]), "model": self.scorer.kind,
                "crash_interval_s": self.settings["crash_interval_s"], "paused": self.settings["paused"],
                "speedup": SPEEDUP, "note": "SIMULATED operations"}

    # ------------------------------------------------------------------ incident helpers
    def _log(self, inc, step, text, t_ms=None, changes=None):
        entry = {"at": X.iso(), "step": step, "text": text}
        if t_ms is not None:
            entry["t_ms"] = round(t_ms, 1)
        inc["timeline"].append(entry)
        ch = dict(changes or {})
        for k, v in ch.items():
            inc[k] = v
        self.emit({"type": "incident_updated", "id": inc["id"], "changes": ch, "timeline": [entry]})

    def _set_status(self, inc, status, text, **extra):
        inc["status"] = status
        self._log(inc, status, text, changes={"status": status, **extra})

    def _add_incident(self, inc):
        self.incidents[inc["id"]] = inc
        while len(self.incidents) > KEEP_INCIDENTS:
            old = next((k for k, v in self.incidents.items() if v["status"] in ("closed", "false_alarm")),
                       next(iter(self.incidents)))
            self.incidents.pop(old)

    def create_incident(self, unit: Unit, window: dict, trigger: str = "auto", source: str = X.SIM,
                        truth: str | None = None, driver_cancels_at: float | None = None,
                        board_cancel_s: float | None = None) -> dict:
        now, wall = self.clock(), time.time()
        res = self.scorer.score(window)
        self.stats["inference_ms"].append(res["inference_ms"])
        peak = res["features"]["peak_g"]
        sev = res["severity_score"]
        if trigger == "manual" and not res["is_crash"]:
            sev_class = "manual_sos"
        else:
            sev_class = res["severity_class"]
        airbag = unit.airbag.decide(sev, peak) if trigger == "auto" else None
        if trigger == "auto":
            unit.vehicle.on_crash(sev, res["direction"])
        gps = unit.sensors["gps"].read()
        gf = gps["fields"]
        trusted = gf.get("lat") is not None
        board_driven = unit.kind == "vboard" or getattr(unit, "board_driven", False)
        if board_driven and gps["source"] == X.SIM:      # the board sent no position: do not invent one
            gps, gf, trusted = {"source": X.VBOARD if unit.kind == "vboard" else X.LIVE}, {}, False
        loc = {"lat": gf.get("lat") if trusted else gf.get("last_known_lat", unit.lat),
               "lon": gf.get("lon") if trusted else gf.get("last_known_lon", unit.lon),
               "heading_deg": gf.get("heading_deg"), "speed_kmh": gf.get("speed_kmh"), "fix": gf.get("fix"),
               "trusted": trusted, "gps_fix": trusted, "source": gps["source"],
               "note": "live fix" if trusted else f"no fix (tunnel): last known position, {gf.get('last_fix_age_s')} s old"}
        if board_driven and not trusted and not gf:
            loc.update(lat=None, lon=None, note="board has no location source (no GPS, no phone): call back to get it")
        iid = f"INC-{next(self._ids):05d}"
        imu_src = window.get("source", source)
        inc = {
            "id": iid, "unit_id": unit.id, "unit_kind": unit.kind, "city": unit.city, "trigger": trigger,
            "trigger_source": source, "created_at": X.iso(wall), "created_epoch": wall, "status": "detected",
            "event_class": res["event"], "model": res["model"], "p_crash": res["p_crash"], "top_probs": res["top_probs"],
            "severity_score": round(sev, 1), "severity_class": sev_class, "direction": res["direction"],
            "features": res["features"], "inference_ms": res["inference_ms"],
            "anomaly": res.get("anomaly"), "fusion": res.get("fusion"),
            "truth_label": truth, "airbag": airbag, "location": loc, "gps_fix": trusted,
            "delta_v_kmh": round(float(res["features"]["delta_v_kmh"]), 1), "peak_g": round(float(peak), 1),
            "occupants": unit.seats.occupants, "belts_frac": unit.seats.belts_frac,
            "imu": {"fs": window.get("fs", 100), "source": imu_src,
                    "accel_g": np.round(np.asarray(window["accel_g"], float), 2).tolist(),
                    "gyro_dps": np.round(np.asarray(window["gyro_dps"], float), 0).tolist()},
            "context_source": X.SIM, "ambulance_id": None, "ambulance_type": None, "hospital_id": None,
            "hospital_name": None, "eta_min": None, "cancel_deadline": None, "msd": None, "notes": [],
            "timeline": [], "label_note": S.LABEL_NOTE,
            "_t0": now, "_deadline": None, "_driver_cancel": driver_cancels_at, "_transport": None,
        }
        if trigger == "manual":
            inc["timeline"].append({"at": X.iso(wall), "step": "detected", "t_ms": 0.0,
                                    "text": f"SOS button pressed ({source})"})
        else:
            inc["timeline"].append({"at": X.iso(wall), "step": "impact", "t_ms": 0.0,
                                    "text": f"Impact detected: peak {peak:.1f} g on the " + ("MPU6050" if imu_src == X.LIVE else "virtual MPU6050") + f" ({imu_src})"})
            t = float(self.rng.uniform(2, 4))
            inc["timeline"].append({"at": X.iso(wall), "step": "safing", "t_ms": round(t, 1),
                                    "text": f"Safing check (SIMULATED 2nd accelerometer): {airbag['safing_peak_g']} g, "
                                            + ("agrees" if airbag["safing_agrees"] else "does NOT agree")})
            inc["timeline"].append({"at": X.iso(wall), "step": "airbag", "t_ms": airbag["time_to_fire_ms"] or round(t + 6, 1),
                                    "text": ("Airbag DEPLOY decision (SIMULATED): stage 1"
                                             + (f" + stage 2 (+{airbag['stage2_delay_ms']} ms)" if airbag["stage2"] else "")
                                             + f", fire at {airbag['time_to_fire_ms']} ms") if airbag["deploy"]
                                    else f"Airbag: no deploy ({airbag['reason']})"})
        inc["timeline"].append({"at": X.iso(wall), "step": "gps", "t_ms": 50.0,
                                "text": "No location: the board has no GPS and no phone" if loc["lat"] is None else
                                        f"GPS fix captured ({loc['source']}): {loc['lat']:.5f}, {loc['lon']:.5f}"
                                        + ("" if trusted else " (last known, no fix in tunnel)")})
        inc["timeline"].append({"at": X.iso(wall), "step": "severity", "t_ms": round(60 + res["inference_ms"], 1),
                                "text": f"Scored by {res['model']}: {res['event']} (p_crash {res['p_crash']:.2f}), "
                                        f"severity {sev:.0f} = {sev_class}, direction {res['direction']}"})
        unit.incident_id = iid
        unit.last_window = window
        self.stats["created"] += 1
        if unit.kind in ("hardware", "vboard"):
            self.stats["hw_incidents"] += 1
        self._add_incident(inc)
        if trigger == "manual":
            unit.phase = "alert"
            self.emit({"type": "incident_created", "incident": self.inc_public(inc)})
            self._alert(inc, "manual SOS: no cancel window")
        else:
            unit.phase = "cancel_window"
            inc["status"] = "cancel_window"
            cw = board_cancel_s or CANCEL_S
            inc["_deadline"] = None if board_cancel_s else now + CANCEL_S   # a board runs its own window
            inc["cancel_deadline"] = X.iso(wall + cw)
            inc["timeline"].append({"at": X.iso(wall), "step": "cancel_window", "t_ms": 200.0,
                                    "text": f"Cancel window open: {cw:.0f} s, buzzer + LED on"
                                            + (" (timed by the board)" if board_cancel_s else "")})
            self.emit({"type": "incident_created", "incident": self.inc_public(inc)})
        self._unit_full(unit)
        return inc

    def _alert(self, inc, why):
        unit = self.units.get(inc["unit_id"])
        snap = unit.snapshot() if unit else None
        inc["msd"] = build_msd(inc, snap) if snap else None
        net = snap["sensors"]["vehicle"]["fields"]["network"] if snap else "?"
        how = "4G data (SIMULATED)" if net == "4G LTE" else ("SMS fallback (SIMULATED)" if net.startswith("2G")
                                                               else "queued: no network, retry + SMS (SIMULATED)")
        if unit:
            unit.phase = "alert"
        self._set_status(inc, "alert", f"Alert sent ({why}); eCall-shaped MSD via {how}", msd=inc["msd"])
        self._dispatch(inc)

    def _finish_unit(self, inc, delay):
        u = self.units.get(inc["unit_id"])
        if u and u.incident_id == inc["id"]:
            u.incident_id = None
            u.phase = "idle"
            u.stopped_until = self.clock() + delay
            u._reset_at = self.clock() + delay
            self._unit_full(u)

    def cancel(self, iid: str, by: str) -> bool:
        inc = self.incidents.get(iid)
        if not inc or inc["status"] != "cancel_window":
            return False
        if inc["unit_kind"] == "vboard" and self.vboard_press and "virtual board" not in by:
            return bool(self.vboard_press(inc["unit_id"], "cancel"))   # press it on the board; the board reports back
        self.stats["false_alarms"] += 1
        self._set_status(inc, "false_alarm", f"Cancelled by {by}: false alarm, no dispatch")
        self._finish_unit(inc, 3.0)
        return True

    def cancel_unit(self, unit: Unit, by: str) -> bool:
        return bool(unit.incident_id) and self.cancel(unit.incident_id, by)

    # ------------------------------------------------------------------ dispatch
    def _amb_speed(self, city):
        return AMB_KMH * CITIES[city]["traffic"]

    def _choose_hospital(self, inc, from_node):
        hs = self.hospitals[inc["city"]]
        g = self.grids[inc["city"]]
        need_trauma = inc["severity_class"] in ("severe", "critical")
        cand = [h for h in hs if h["beds_free"] > 0 and (h["trauma"] or not need_trauma)]
        note = None
        if not cand:
            cand = [h for h in hs if h["beds_free"] > 0] or hs
            note = "no trauma bed free in city: nearest hospital with a bed" if need_trauma else "all hospitals full"
        speed = self._amb_speed(inc["city"])

        def cost(h):
            return g.manhattan_km(from_node, h["node"]) / speed * 60 + 10.0 / max(h["beds_free"], 0.5)
        return min(cand, key=cost), note

    def _dispatch(self, inc):
        city = inc["city"]
        if inc["location"]["lat"] is None:
            if not inc.get("needs_location"):
                self._log(inc, "location", "Location unknown: no automatic dispatch. Call back to get the location",
                          changes={"needs_location": True})
            return
        need_als = inc["severity_class"] in ("severe", "critical") or inc.get("vehicle_type") == "two_wheeler" \
            or inc.get("direction") == "rollover"
        g = self.grids[city]
        scene = g.nearest_node(inc["location"]["lat"], inc["location"]["lon"])
        free = [a for a in self.ambulances.values() if a["city"] == city and a["status"] == "available"]
        note = None
        cand = [a for a in free if a["type"] == "ALS"] if need_als else free
        if need_als and not cand and free:
            cand, note = free, "no ALS free: nearest BLS sent, ALS requested"
        if not cand:
            if not inc.get("waiting"):
                inc["waiting"] = True
                self._log(inc, "waiting", f"No free ambulance in {city}: queued, first free unit is sent",
                          changes={"waiting": True})
            return
        speed = self._amb_speed(city)

        def eta(a):
            return g.manhattan_km(g.nearest_node(a["lat"], a["lon"]), scene) / speed * 60
        a = min(cand, key=eta)
        self._send_ambulance(inc, a, "dispatched by ETA", note)

    # ------------------------------------------------------------------ bystander + hospital views
    def bystander_location(self, unit_id: str, lat: float, lon: float, accuracy_m: float | None = None) -> dict | None:
        """A bystander scanned the vehicle's QR sticker and shared their phone's position. If the unit has an open
        incident with no location (starter kit: no GPS), this fills the gap and dispatch can go ahead."""
        u = self.units.get(unit_id)
        inc = self.incidents.get(u.incident_id) if u and u.incident_id else None
        if inc is None or inc["status"] in ("cancelled", "false_alarm", "closed"):
            return None
        if inc["location"].get("lat") is not None and inc["location"].get("trusted"):
            self._log(inc, "bystander", "Bystander at the scene confirmed the crash (location already known)")
            return inc
        inc["location"].update(lat=round(lat, 6), lon=round(lon, 6), trusted=True, source="BYSTANDER PHONE",
                               note=f"from a bystander's phone, about ±{round(accuracy_m or 50)} m")
        inc["gps_fix"] = True
        u.lat, u.lon = lat, lon
        self._log(inc, "bystander", f"Bystander shared the scene location (±{round(accuracy_m or 50)} m) from the "
                  "vehicle's QR sticker", changes={"needs_location": False})
        if inc["status"] == "alert" and not inc.get("ambulance_id"):
            self._dispatch(inc)
        return inc

    def hospital_inbound(self, hid: str) -> dict | None:
        """What an emergency department needs before the ambulance arrives. No names: mechanism, ETA, hints."""
        hosp = next((h for hs in self.hospitals.values() for h in hs if h["id"] == hid), None)
        if hosp is None:
            return None
        rows = []
        for inc in self.incidents.values():
            if inc.get("hospital_id") != hid:
                continue
            done = inc["status"] == "closed"                       # closed = handed over at this hospital
            a = self.ambulances.get(inc.get("ambulance_id")) if inc.get("ambulance_id") and not done else None
            rows.append({"id": inc["id"], "status": inc["status"], "severity_class": inc["severity_class"],
                         "severity_score": inc["severity_score"], "event_class": inc["event_class"],
                         "direction": inc["direction"], "delta_v_kmh": inc.get("delta_v_kmh"),
                         "peak_g": inc.get("peak_g"), "vehicle_type": inc.get("vehicle_type") or "car",
                         "airbag": bool((inc.get("airbag") or {}).get("deploy")), "occupants": inc.get("occupants"),
                         "ambulance": a and {"id": a["id"], "type": a["type"], "status": a["status"],
                                             "eta_min": a.get("eta_min")},
                         "created_at": inc["created_at"], "simulated": inc["unit_kind"] == "virtual",
                         "hints": triage_hints(inc)})
        order = {"to_hospital": 0, "on_scene": 1, "en_route": 2, "dispatched": 3, "alert": 4, "closed": 5}
        rows.sort(key=lambda r: (order.get(r["status"], 4), (r["ambulance"] or {}).get("eta_min") or 99))
        return {"hospital": {k: v for k, v in hosp.items() if k != "node"}, "inbound": rows[:30]}

    def _send_ambulance(self, inc, a, how, note=None, hosp=None):
        city = inc["city"]
        g = self.grids[city]
        scene = g.nearest_node(inc["location"]["lat"], inc["location"]["lon"])
        eta_min = round(g.manhattan_km(g.nearest_node(a["lat"], a["lon"]), scene) / self._amb_speed(city) * 60, 1)
        hnote = None
        if hosp is None:
            hosp, hnote = self._choose_hospital(inc, scene)
        path = g.path(g.nearest_node(a["lat"], a["lon"]), scene)
        path.append((inc["location"]["lat"], inc["location"]["lon"]))
        a.update(status="dispatched", incident=inc["id"], leg="to_scene", eta_min=eta_min, returning=False,
                 _mover=Mover(path), _until=self.clock() + MOBILISE_S, _dirty=True)
        if not inc.get("ambulance_id"):      # first dispatch only: a reassignment is not a new dispatch
            self.stats["dispatched"] += 1
            self.stats["dispatch_latency_s"].append(round(self.clock() - inc["_t0"], 1))
            self.stats["eta_min"].append(eta_min)
        notes = [n for n in (note, hnote) if n]
        self._set_status(inc, "dispatched",
                         f"{a['id']} ({a['type']}) {how}: {eta_min} min real-time "
                         f"({self.grids[city].manhattan_km(g.nearest_node(a['lat'], a['lon']), scene):.1f} km); "
                         f"hospital {hosp['name']} ({'trauma' if hosp['trauma'] else 'general'}, "
                         f"{hosp['beds_free']} beds free)" + (f". {'; '.join(notes)}" if notes else ""),
                         ambulance_id=a["id"], ambulance_type=a["type"], hospital_id=hosp["id"],
                         hospital_name=hosp["name"], eta_min=eta_min, waiting=False,
                         notes=inc["notes"] + notes)
        self.emit({"type": "ambulance_moved", "moves": [self._amb_move(a)], "changed": [self.amb_public(a)]})

    def _amb_move(self, a):
        return [a["id"], _r(a["lat"]), _r(a["lon"]), round(a["heading"]), a["status"], a["incident"], a["eta_min"]]

    def _send_home(self, a):
        g = self.grids[a["city"]]
        path = g.path(g.nearest_node(a["lat"], a["lon"]), a["station"])
        a.update(status="available", incident=None, leg="to_base", eta_min=None, returning=True,
                 _mover=Mover(path), _until=None, _dirty=True)
        self.emit({"type": "ambulance_moved", "moves": [self._amb_move(a)], "changed": [self.amb_public(a)]})

    def _amb_arrive(self, a, now):
        inc = self.incidents.get(a["incident"]) if a["incident"] else None
        leg = a["leg"]
        a["_mover"] = None
        if leg == "to_base":
            a.update(returning=False, leg=None, _dirty=True)
            return
        if not inc:
            self._send_home(a)
            return
        if leg == "to_scene":
            a.update(status="on_scene", _until=now + SCENE_S, eta_min=0, _dirty=True)
            self._set_status(inc, "on_scene", f"{a['id']} on scene")
        elif leg == "to_hospital":
            h = next((h for h in self.hospitals[inc["city"]] if h["id"] == inc["hospital_id"]), None)
            if h:
                h["beds_free"] = max(0, h["beds_free"] - 1)
                self.emit({"type": "hospital_updated", "id": h["id"], "beds_free": h["beds_free"]})
            self.stats["closed"] += 1
            self._set_status(inc, "closed", f"Patient handed over at {inc['hospital_name']}; incident closed")
            self._finish_unit(inc, 5.0)
            self._send_home(a)

    def _after_scene(self, a, now):
        inc = self.incidents.get(a["incident"])
        if not inc:
            self._send_home(a)
            return
        cls = inc["severity_class"]
        transport = inc["_transport"]
        if transport is None:
            transport = cls in ("moderate", "severe", "critical") or self.rng.random() < (0.7 if cls == "manual_sos" else 0.4)
        if not transport:
            self.stats["closed"] += 1
            self._set_status(inc, "closed", "Treated on scene, no transport needed; incident closed")
            self._finish_unit(inc, 5.0)
            self._send_home(a)
            return
        g = self.grids[inc["city"]]
        node = g.nearest_node(a["lat"], a["lon"])
        h, note = self._choose_hospital(inc, node)
        path = g.path(node, h["node"])
        eta = round(g.manhattan_km(node, h["node"]) / self._amb_speed(inc["city"]) * 60, 1)
        a.update(status="to_hospital", leg="to_hospital", _mover=Mover(path), _until=None, eta_min=eta, _dirty=True)
        self.emit({"type": "ambulance_moved", "moves": [self._amb_move(a)], "changed": [self.amb_public(a)]})
        self._set_status(inc, "to_hospital", f"{a['id']} transporting to {h['name']}, ETA {eta} min real-time"
                         + (f" ({note})" if note else ""), hospital_id=h["id"], hospital_name=h["name"])

    # ------------------------------------------------------------------ dispatcher actions
    def false_alarm(self, iid: str, by: str) -> bool:
        """Dispatcher closes an open incident as a false alarm: the ambulance (if any) goes back to base."""
        inc = self.incidents.get(iid)
        if not inc or inc["status"] in ("closed", "false_alarm"):
            return False
        if inc["status"] == "cancel_window":
            return self.cancel(iid, by)
        a = self.ambulances.get(inc["ambulance_id"]) if inc.get("ambulance_id") else None
        if a and a["incident"] == iid:
            self._send_home(a)
        self.stats["false_alarms"] += 1
        self._set_status(inc, "false_alarm", f"Marked FALSE ALARM by {by}"
                         + (f": {a['id']} released, back to base" if a else ": no ambulance was assigned"),
                         waiting=False)
        self._finish_unit(inc, 3.0)
        return True

    def reassign(self, iid: str, by: str, ambulance_id: str | None = None, hospital_id: str | None = None) -> str | None:
        """Dispatcher override. Returns None on success, else the reason it was refused."""
        inc = self.incidents.get(iid)
        if not inc:
            return "unknown incident"
        if inc["status"] in ("closed", "false_alarm", "cancel_window", "detected"):
            return f"cannot reassign an incident in status {inc['status']}"
        if inc["location"]["lat"] is None:
            return "location unknown: get it by call-back first"
        hosp = None
        if hospital_id:
            hosp = next((h for h in self.hospitals[inc["city"]] if h["id"] == hospital_id), None)
            if hosp is None:
                return f"hospital {hospital_id} is not in {inc['city']}"
        new = None
        if ambulance_id and ambulance_id != inc.get("ambulance_id"):
            new = self.ambulances.get(ambulance_id)
            if new is None or new["city"] != inc["city"]:
                return f"ambulance {ambulance_id} is not in {inc['city']}"
            if new["status"] != "available":
                return f"{ambulance_id} is busy ({new['status']})"
            if inc["status"] in ("on_scene", "to_hospital"):
                return "the patient is already with an ambulance: change the hospital instead"
        if new:
            old = self.ambulances.get(inc["ambulance_id"]) if inc.get("ambulance_id") else None
            if old and old["incident"] == iid:
                self._send_home(old)
            if hosp is None and inc.get("hospital_id"):
                hosp = next((h for h in self.hospitals[inc["city"]] if h["id"] == inc["hospital_id"]), None)
            self._send_ambulance(inc, new, f"reassigned by {by}" + (f" (replaces {old['id']})" if old else ""),
                                 hosp=hosp)
            return None
        if hosp:
            a = self.ambulances.get(inc["ambulance_id"]) if inc.get("ambulance_id") else None
            text = f"Hospital changed to {hosp['name']} by {by}"
            if a and inc["status"] == "to_hospital":
                g = self.grids[inc["city"]]
                node = g.nearest_node(a["lat"], a["lon"])
                eta = round(g.manhattan_km(node, hosp["node"]) / self._amb_speed(inc["city"]) * 60, 1)
                a.update(_mover=Mover(g.path(node, hosp["node"])), eta_min=eta, _dirty=True)
                text += f": {a['id']} re-routed, ETA {eta} min real-time"
            self._log(inc, "override", text, changes={"hospital_id": hosp["id"], "hospital_name": hosp["name"]})
            return None
        return "nothing to change: give a different ambulance_id or a hospital_id"

    # ------------------------------------------------------------------ simulated crashes
    def simulate_crash(self, city: str | None = None, unit_id: str | None = None, kind: str | None = None) -> dict | None:
        """One crash on one virtual vehicle. kind: a class from ml.imu_synth.CLASSES, or None for the random mix."""
        if unit_id:
            u = self.units.get(unit_id)
            if u is None or u.incident_id:
                return None
        else:
            pool = [u for u in self.units.values() if u.kind == "virtual" and not u.incident_id
                    and (city is None or u.city == city) and not (u.stopped_until and self.clock() < u.stopped_until)]
            if not pool:
                return None
            u = pool[int(self.rng.integers(0, len(pool)))]
        if kind is None:
            mix = FALSE_MIX if self.rng.random() < FALSE_TRIGGER_P else CRASH_MIX
            kind = str(self.rng.choice(list(mix), p=list(mix.values())))
        w = S.make_window(kind, self.rng, belts_frac=u.seats.belts_frac, occupants=u.seats.occupants,
                          speed_before=max(u.speed_kmh, 15.0))
        cancel_at = None
        if kind not in S.CRASH_CLASSES:
            cancel_at = self.clock() + float(self.rng.uniform(2, 7))     # driver: "I'm fine" on a false trigger
        elif kind == "minor_crash" and self.rng.random() < 0.25:
            cancel_at = self.clock() + float(self.rng.uniform(3, 8))
        return self.create_incident(u, w, "auto", X.SIM, truth=kind, driver_cancels_at=cancel_at)

    # ------------------------------------------------------------------ the real ESP32
    def hardware_unit(self, device_id: str, body: dict | None = None) -> Unit:
        u = self.units.get(device_id)
        if u is None:
            body = body or {}
            vb = body.get("source") == X.VBOARD
            city = body.get("city") if body.get("city") in CITIES else "Chennai"
            tel = X.Telemetry(device_id, self.clock)
            u = Unit(device_id, city, self.grids[city], self.rng, kind="vboard" if vb else "hardware", tel=tel)
            u.sensors["diagnostics"].fw = "cs-fw vboard (SIMULATED ESP32)" if vb else "unknown"
            self.units[device_id] = u
            self.emit({"type": "unit_status", "units": [u.compact()], "data_mode": self.data_mode()})
        return u

    def telemetry(self, body: dict) -> dict:
        did = str(body.get("device_id") or "ESP32-HW")[:32]
        u = self.hardware_unit(did, body)
        was_live = u.connected
        u.tel.update(body)
        if u.kind == "vboard" or body.get("detector") == "onboard":   # firmware >= 0.4 runs the detector itself
            u.board_driven = True
            return self._vboard_telemetry(u, body, was_live)
        fs = int(body.get("fs") or 100)
        samples = body.get("samples")
        if not samples and "accel_g" in body and "gyro_dps" in body:
            samples = [list(body["accel_g"]) + list(body["gyro_dps"])]
        samples = [[float(v) for v in s[:6]] for s in (samples or []) if len(s) >= 6]
        u.buf.extend(samples)
        u.buf_total += len(samples)
        events = set(body.get("events") or [])
        bt = body.get("buttons") or {}
        cancel_edge = bool(bt.get("cancel")) and not u.prev_cancel
        sos_edge = bool(bt.get("sos")) and not u.prev_sos
        u.prev_cancel, u.prev_sos = bool(bt.get("cancel")), bool(bt.get("sos"))
        now = self.clock()
        result = None
        if cancel_edge or events & {"cancel", "cancelled"}:
            if self.cancel_unit(u, "occupant: CANCEL button (LIVE HARDWARE)"):
                result = "cancelled"
        if "window" in body and not u.incident_id:
            w = dict(body["window"])
            w.setdefault("source", X.LIVE)
            self._hw_context(u, w)
            result = self.create_incident(u, w, body.get("trigger", "auto"), X.LIVE)["id"]
        elif (sos_edge or "sos" in events) and not u.incident_id:
            result = self.create_incident(u, self._hw_window(u, fs), "manual", X.LIVE)["id"]
            u.cooldown_until = now + HW_COOLDOWN_S
        elif samples and not u.incident_id and u.pending is None and now >= u.cooldown_until:
            peak = max(math.sqrt(s[0] ** 2 + s[1] ** 2 + s[2] ** 2) for s in samples)
            if peak >= SHAKE_G or "pre_alert" in events:
                u.pending = {"at": now, "need": u.buf_total + int(1.2 * fs), "fs": fs}
        if u.pending and (u.buf_total >= u.pending["need"] or now - u.pending["at"] > 2.5):
            fs_p = u.pending["fs"]
            u.pending = None
            u.cooldown_until = now + HW_COOLDOWN_S
            if not u.incident_id:
                result = self.create_incident(u, self._hw_window(u, fs_p), "auto", X.LIVE)["id"]
        self._unit_full(u)
        if not was_live:
            self.emit({"type": "unit_status", "units": [u.compact()], "data_mode": self.data_mode()})
        return {"ok": True, "unit": u.id, "incident": u.incident_id, "result": result,
                "phase": u.phase, "buzzer": u.phase == "cancel_window", "led": u.phase != "idle"}

    def _vboard_telemetry(self, u: Unit, body: dict, was_live: bool) -> dict:
        """A virtual board runs the detector itself: follow its events instead of guessing from shakes."""
        samples = [[float(v) for v in s[:6]] for s in (body.get("samples") or []) if len(s) >= 6]
        u.buf.extend(samples)
        u.buf_total += len(samples)
        u.move(0, self.clock())
        events = list(body.get("events") or [])
        result = None
        for ev in events:
            if ev in ("pre_alert", "sos") and not u.incident_id:
                w = dict(body.get("window") or self._hw_window(u, int(body.get("fs") or 100)))
                src = X.VBOARD if u.kind == "vboard" else X.LIVE
                w["source"] = src
                self._hw_context(u, w)
                inc = self.create_incident(u, w, "manual" if ev == "sos" else "auto", src,
                                           truth=body.get("scenario"), board_cancel_s=15.0)
                inc["vehicle_type"] = body.get("profile")
                if ev == "sos" and inc["status"] == "alert" and not inc.get("ambulance_id"):
                    self._dispatch(inc)
                result = inc["id"]
            elif ev == "cancelled" and u.incident_id:
                if self.cancel_unit(u, "occupant: CANCEL on the virtual board" if u.kind == "vboard"
                                    else "occupant: CANCEL button (LIVE HARDWARE, virtual board protocol)"):
                    result = "cancelled"
            elif ev == "alert" and u.incident_id:
                inc = self.incidents.get(u.incident_id)
                if inc and inc["status"] == "cancel_window":
                    self._alert(inc, "virtual board: cancel window expired, nobody cancelled")
                    result = inc["id"]
        self._unit_full(u)
        if not was_live:
            self.emit({"type": "unit_status", "units": [u.compact()], "data_mode": self.data_mode()})
        return {"ok": True, "unit": u.id, "incident": u.incident_id, "result": result, "phase": u.phase}

    def _hw_context(self, u, w):
        w.setdefault("speed_before_kmh", round(max(u.speed_kmh, 30.0), 1))   # SIMULATED context: no GPS on v0
        w.setdefault("speed_after_kmh", 0.0)
        w.setdefault("belts_frac", u.seats.belts_frac)
        w.setdefault("occupants", u.seats.occupants)

    def _hw_window(self, u, fs):
        """Last 2 s of LIVE MPU6050 samples, resampled to 100 Hz; padded at the start if fewer arrived."""
        buf = np.array(list(u.buf), float) if u.buf else np.array([[0, 0, 1, 0, 0, 0]], float)
        need_src = int(2.0 * fs)
        buf = buf[-need_src:]
        if len(buf) < need_src:
            buf = np.vstack([np.repeat(buf[:1], need_src - len(buf), axis=0), buf])
        if fs != 100:
            xs = np.linspace(0, len(buf) - 1, 200)
            buf = np.stack([np.interp(xs, np.arange(len(buf)), buf[:, k]) for k in range(6)], axis=1)
        w = {"fs": 100, "accel_g": buf[:, :3].tolist(), "gyro_dps": buf[:, 3:6].tolist(), "source": X.LIVE}
        self._hw_context(u, w)
        return w

    def sos(self, unit_id: str, by: str = "user page (SIMULATED button)") -> dict | None:
        u = self.units.get(unit_id)
        if not u or u.incident_id:
            return None
        if u.kind == "vboard" and self.vboard_press:
            self.vboard_press(unit_id, "sos")
            return self.incidents.get(u.incident_id) if u.incident_id else {"id": None, "forwarded_to_board": unit_id}
        w = S.make_window("normal_driving", self.rng, belts_frac=u.seats.belts_frac, occupants=u.seats.occupants,
                          speed_before=u.speed_kmh)
        if u.kind == "hardware" and len(u.buf):
            w = self._hw_window(u, 100)
        return self.create_incident(u, w, "manual", by if u.kind != "hardware" else X.SIM)

    # ------------------------------------------------------------------ the tick
    def _unit_full(self, u):
        self.emit({"type": "unit_status", "id": u.id, "full": u.snapshot()})

    def tick(self, now: float | None = None):
        now = self.clock() if now is None else now
        dt_s = max(0.0, min(5.0, now - self._last))
        self._last = now
        # units
        for u in self.units.values():
            u.move(dt_s, now)
            if u.kind == "virtual" and not u.incident_id:
                self.hazards.observe(u, now)
            reset_at = getattr(u, "_reset_at", None)
            if reset_at and now >= reset_at and not u.incident_id:
                u._reset_at = None
                u.airbag.reset()
                u.vehicle.reset()
                u.seats.randomise()
                u.last_window = None
                self._unit_full(u)
            if u.airbag.step() or (u.kind == "hardware"):
                self._unit_full(u)
        self.emit({"type": "unit_status", "units": [u.compact() for u in self.units.values()]})
        # incidents: cancel windows, driver cancels, waiting dispatch
        for inc in list(self.incidents.values()):
            if inc["status"] == "cancel_window":
                if inc["_driver_cancel"] is not None and now >= inc["_driver_cancel"]:
                    self.cancel(inc["id"], "occupant (SIMULATED): pressed CANCEL")
                elif inc["_deadline"] is not None and now >= inc["_deadline"]:
                    if inc["p_crash"] < 0.5 and inc["unit_kind"] == "virtual":
                        self.stats["false_alarms"] += 1
                        if inc["event_class"] in HAZARD_KINDS and inc["location"].get("lat") is not None:
                            self.hazards.add(inc["event_class"], inc["city"], inc["location"]["lat"],
                                             inc["location"]["lon"], now, inc["unit_id"], "false trigger, classified")
                        self._set_status(inc, "false_alarm", f"Classifier: {inc['event_class']} (p_crash "
                                         f"{inc['p_crash']:.2f}): treated as false alarm, no dispatch")
                        self._finish_unit(inc, 3.0)
                    else:
                        self._alert(inc, "cancel window expired, nobody cancelled")
            elif inc["status"] == "alert" and inc.get("waiting"):
                self._dispatch(inc)
        # ambulances
        moved = []
        for a in self.ambulances.values():
            if a["_until"] and now >= a["_until"]:
                a["_until"] = None
                if a["status"] == "dispatched":
                    a.update(status="en_route", _dirty=True)
                    inc = self.incidents.get(a["incident"])
                    if inc:
                        self._set_status(inc, "en_route", f"{a['id']} en route, ETA {a['eta_min']} min real-time")
                elif a["status"] == "on_scene":
                    self._after_scene(a, now)
            m = a["_mover"]
            if m and a["status"] in ("en_route", "to_hospital", "available"):
                m.advance(self._amb_speed(a["city"]) * SPEEDUP * dt_s / 3600)
                p = m.position()
                if p:
                    a["lat"], a["lon"] = p
                    a["heading"] = m.heading
                if a["status"] != "available":
                    a["eta_min"] = round(m.remaining_km / self._amb_speed(a["city"]) * 60, 1)
                a["_dirty"] = True
                if m.done:
                    self._amb_arrive(a, now)
            if a["_dirty"]:
                a["_dirty"] = False
                moved.append(self._amb_move(a))
        if moved:
            self.emit({"type": "ambulance_moved", "moves": moved})
        # hospital beds free up slowly (discharges)
        if now >= self._next_beds:
            self._next_beds = now + 15
            c = list(CITIES)[int(self.rng.integers(0, len(CITIES)))]
            h = self.hospitals[c][int(self.rng.integers(0, 5))]
            if h["beds_free"] < h["beds_total"]:
                h["beds_free"] += 1
                self.emit({"type": "hospital_updated", "id": h["id"], "beds_free": h["beds_free"]})
        # hardware capture that timed out without more packets
        for u in self.units.values():
            if u.pending and now - u.pending["at"] > 2.5 and not u.incident_id:
                fs = u.pending["fs"]
                u.pending = None
                u.cooldown_until = now + HW_COOLDOWN_S
                self.create_incident(u, self._hw_window(u, fs), "auto", X.LIVE)
        # one crash at a time (Poisson arrivals); never more than one per tick
        if not self.settings["paused"] and now >= self._next_crash:
            self.simulate_crash()
            self._next_crash = now + self._exp()

    def set_interval(self, seconds: float):
        self.settings["crash_interval_s"] = float(min(120.0, max(2.0, seconds)))
        self._next_crash = min(self._next_crash, self.clock() + self._exp())

    def set_paused(self, paused: bool):
        self.settings["paused"] = bool(paused)
        if not paused:
            self._next_crash = self.clock() + self._exp()
