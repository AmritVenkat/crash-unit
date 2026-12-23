"""Sensor layer. Every sensor has one interface: read() -> {"source": ..., "fields": {...}}.

  LIVE HARDWARE  values come from the ESP32 (POST /api/telemetry or WebSocket)
  SIMULATED      values come from a virtual sensor in this file

To swap a virtual sensor for real hardware later, replace it in Unit.sensors with a TelemetrySensor
(or wrap both in Fallback): the UI reads the same fields and only the badge changes. When the firmware
starts sending a "gps" block in its telemetry, Fallback(TelemetrySensor("gps"), VirtualGps) turns LIVE by itself.
"""
from __future__ import annotations

import datetime as dt
import math
import time

import numpy as np

LIVE = "LIVE HARDWARE"
SIM = "SIMULATED"
VBOARD = "VIRTUAL BOARD"   # SIMULATED ESP32 (sim/vboard) speaking the real telemetry protocol
TELEMETRY_FRESH_S = 3.0


def iso(t: float | None = None) -> str:
    t = time.time() if t is None else t
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


class Sensor:
    name = "sensor"
    source = SIM

    def read(self) -> dict:
        raise NotImplementedError

    def out(self, fields: dict, field_sources: dict | None = None) -> dict:
        d = {"source": self.source, "fields": fields}
        if field_sources:
            d["field_sources"] = field_sources
        return d


# ---------------------------------------------------------------- live (ESP32) sensors
class Telemetry:
    """Latest telemetry from one ESP32. Shared by its TelemetrySensors."""

    def __init__(self, device_id: str, clock=time.monotonic):
        self.device_id = device_id
        self.clock = clock
        self.last = {}
        self.at = None          # monotonic time of the last packet
        self.wall = None
        self.packets = 0

    def update(self, body: dict):
        self.last = body
        self.at = self.clock()
        self.wall = time.time()
        self.packets += 1

    def fresh(self) -> bool:
        return self.at is not None and self.clock() - self.at <= TELEMETRY_FRESH_S

    def age_s(self):
        return None if self.at is None else round(self.clock() - self.at, 1)


class TelemetrySensor(Sensor):
    @property
    def source(self):
        return VBOARD if self.tel.last.get("source") == VBOARD else LIVE

    def __init__(self, name: str, tel: Telemetry, extract):
        self.name, self.tel, self.extract = name, tel, extract

    def available(self) -> bool:
        return self.tel.fresh() and self.extract(self.tel.last) is not None

    def read(self) -> dict:
        return self.out(self.extract(self.tel.last) or {})


class Fallback(Sensor):
    """LIVE when the hardware provides it, else the virtual sensor (badge follows)."""

    def __init__(self, live: TelemetrySensor, sim: Sensor):
        self.live, self.sim, self.name = live, sim, sim.name

    @property
    def source(self):
        return self.live.source if self.live.available() else SIM

    def read(self) -> dict:
        return self.live.read() if self.live.available() else self.sim.read()


def tel_imu(b):
    if "accel_g" in b and "gyro_dps" in b:
        a, g = b["accel_g"], b["gyro_dps"]
    elif b.get("samples"):
        s = b["samples"][-1]
        a, g = s[:3], s[3:6]
    else:
        return None
    mag = math.sqrt(sum(float(x) ** 2 for x in a))
    return {"accel_x_g": round(float(a[0]), 3), "accel_y_g": round(float(a[1]), 3), "accel_z_g": round(float(a[2]), 3),
            "accel_mag_g": round(mag, 3), "gyro_x_dps": round(float(g[0]), 1), "gyro_y_dps": round(float(g[1]), 1),
            "gyro_z_dps": round(float(g[2]), 1), "sensor": "MPU6050 (+-16 g, +-2000 deg/s)",
            "mpu_ok": bool(b.get("mpu_ok", True))}


def tel_buttons(b):
    if "buttons" not in b and "led" not in b:
        return None
    bt = b.get("buttons") or {}
    return {"cancel_pressed": bool(bt.get("cancel", False)), "sos_pressed": bool(bt.get("sos", False)),
            "led_on": bool(b.get("led", False)), "buzzer_on": bool(b.get("buzzer", False)),
            "firmware_state": b.get("state", "?")}


def tel_gps(b):
    g = b.get("gps")
    if not g or g.get("lat") is None:
        return None
    return {"lat": g["lat"], "lon": g["lon"], "heading_deg": g.get("heading"), "speed_kmh": g.get("speed_kmh"),
            "altitude_m": g.get("alt_m"), "satellites": g.get("sats"), "fix": g.get("fix", "3D"),
            "hdop": g.get("hdop"), "tunnel": False}


# ---------------------------------------------------------------- virtual sensors
class VirtualGps(Sensor):
    name = "gps"

    def __init__(self, unit, alt_m: float, rng):
        self.unit, self.alt0, self.rng = unit, alt_m, rng
        self.last_fix = None

    def read(self):
        u = self.unit
        lat, lon = u.lat, u.lon
        if u.in_tunnel:
            lk = self.last_fix or {"lat": lat, "lon": lon, "at": time.time()}
            return self.out({"lat": None, "lon": None, "last_known_lat": round(lk["lat"], 6),
                             "last_known_lon": round(lk["lon"], 6), "last_fix_age_s": round(time.time() - lk["at"], 1),
                             "heading_deg": None, "speed_kmh": None, "altitude_m": None,
                             "satellites": int(self.rng.integers(0, 3)), "fix": "none", "hdop": None, "tunnel": True})
        self.last_fix = {"lat": lat, "lon": lon, "at": time.time()}
        return self.out({"lat": round(lat, 6), "lon": round(lon, 6), "heading_deg": round(u.heading, 1),
                         "speed_kmh": round(u.speed_kmh, 1), "altitude_m": round(self.alt0 + 3 * math.sin(lat * 900), 1),
                         "satellites": int(u.sats), "fix": "3D" if u.sats >= 6 else "2D",
                         "hdop": round(0.7 + 6.0 / max(u.sats, 1), 1), "tunnel": False})


class VirtualImu(Sensor):
    name = "imu"

    def __init__(self, unit, rng):
        self.unit, self.rng = unit, rng

    def read(self):
        u, r = self.unit, self.rng
        if u.last_window is not None and u.incident_id:
            w = u.last_window
            a = np.asarray(w["accel_g"])[-1]
            g = np.asarray(w["gyro_dps"])[-1]
        else:
            a = np.array([r.normal(0, 0.05), r.normal(0, 0.04), 1 + r.normal(0, 0.05)])
            g = r.normal(0, 1.5, 3)
        return self.out({"accel_x_g": round(float(a[0]), 3), "accel_y_g": round(float(a[1]), 3),
                         "accel_z_g": round(float(a[2]), 3), "accel_mag_g": round(float(np.linalg.norm(a)), 3),
                         "gyro_x_dps": round(float(g[0]), 1), "gyro_y_dps": round(float(g[1]), 1),
                         "gyro_z_dps": round(float(g[2]), 1), "sensor": "virtual MPU6050", "mpu_ok": True})


class VirtualButtons(Sensor):
    name = "io"

    def __init__(self, unit):
        self.unit = unit

    def read(self):
        st = self.unit.io_state()
        return self.out({"cancel_pressed": False, "sos_pressed": False, **st})


class SafingAccelerometer(Sensor):
    """SIMULATED second, independent accelerometer (a real ECU uses a separate safing sensor).
    It must agree that an impact happened before the airbag may fire."""
    name = "safing"
    THRESHOLD_G = 2.0

    def __init__(self, rng):
        self.rng = rng
        self.healthy = rng.random() > 0.02
        self.last_peak = 0.0

    def measure(self, main_peak_g: float) -> float:
        if not self.healthy:
            self.last_peak = float(abs(self.rng.normal(0, 0.1)))
        else:
            self.last_peak = float(main_peak_g * self.rng.uniform(0.7, 1.1) + abs(self.rng.normal(0, 0.1)))
        return self.last_peak

    def read(self):
        return self.out({"peak_g": round(self.last_peak, 2), "threshold_g": self.THRESHOLD_G,
                         "healthy": self.healthy, "part": "virtual 2nd accelerometer (safing)"})


class AirbagController(Sensor):
    """SIMULATED dual-stage airbag ECU logic. It fires nothing: no real airbag is connected or fired."""
    name = "airbag"
    STAGE1_SCORE = 45.0
    STAGE2_SCORE = 70.0
    STATES = ("armed", "safing_ok", "deploying", "deployed", "fault")

    def __init__(self, safing: SafingAccelerometer, rng):
        self.safing, self.rng = safing, rng
        self.squib_ohm = [round(float(rng.uniform(1.8, 2.6)), 2), round(float(rng.uniform(1.8, 2.6)), 2)]
        if rng.random() < 0.02:
            self.squib_ohm[int(rng.integers(0, 2))] = 99.0     # open circuit
        self.reset()

    def reset(self):
        self.state = "fault" if self.squib_fault() else "armed"
        self.decision = None
        self.state_since = time.time()
        self._next = []          # (wall time, state) staged transitions for the animation

    def squib_fault(self):
        return any(r > 10 for r in self.squib_ohm)

    def decide(self, severity: float, main_peak_g: float) -> dict:
        safing_g = self.safing.measure(main_peak_g)
        safing_ok = safing_g >= SafingAccelerometer.THRESHOLD_G
        stage1 = severity >= self.STAGE1_SCORE
        stage2 = severity >= self.STAGE2_SCORE
        fault = self.squib_fault()
        deploy = stage1 and safing_ok and not fault
        tff = round(float(12 + (1 - min(severity, 100) / 100) * 18 + self.rng.uniform(-2, 2)), 1) if deploy else None
        if fault:
            reason = "squib circuit fault: deployment blocked, fault logged"
        elif not stage1:
            reason = f"severity {severity:.0f} below stage-1 threshold {self.STAGE1_SCORE:.0f}"
        elif not safing_ok:
            reason = f"safing sensor did not confirm ({safing_g:.1f} g < {SafingAccelerometer.THRESHOLD_G} g)"
        else:
            reason = "severity over threshold AND safing sensor agrees"
        now = time.time()
        self.decision = {"deploy": deploy, "stage1": deploy, "stage2": deploy and stage2,
                         "stage2_delay_ms": round(float(self.rng.uniform(10, 30)), 1) if deploy and stage2 else None,
                         "time_to_fire_ms": tff, "decision_at": iso(now), "severity_used": round(severity, 1),
                         "main_peak_g": round(main_peak_g, 2), "safing_peak_g": round(safing_g, 2),
                         "safing_agrees": safing_ok, "reason": reason,
                         "note": "SIMULATED controller: no real airbag is connected or fired"}
        if deploy:   # slowed down on screen so the inflation is visible; the real timing is time_to_fire_ms
            self._set("safing_ok", now)
            self._next = [(now + 0.6, "deploying"), (now + 1.6, "deployed")]
        elif safing_ok and not fault:
            self._set("safing_ok", now)
            self._next = [(now + 1.5, "armed")]
        return self.decision

    def _set(self, state, t):
        self.state, self.state_since = state, t

    def step(self) -> bool:
        now = time.time()
        changed = False
        while self._next and now >= self._next[0][0]:
            self._set(self._next.pop(0)[1], now)
            changed = True
        return changed

    def read(self):
        return self.out({"state": self.state, "state_since": iso(self.state_since),
                         "inflator": "2-stage", "stage1_fired": bool(self.decision and self.decision["stage1"]
                                                                    and self.state in ("deploying", "deployed")),
                         "stage2_fired": bool(self.decision and self.decision["stage2"] and self.state == "deployed"),
                         "squib_stage1": "OPEN (fault)" if self.squib_ohm[0] > 10 else f"OK {self.squib_ohm[0]} ohm",
                         "squib_stage2": "OPEN (fault)" if self.squib_ohm[1] > 10 else f"OK {self.squib_ohm[1]} ohm",
                         "deploy_threshold": self.STAGE1_SCORE, "stage2_threshold": self.STAGE2_SCORE,
                         "decision": self.decision,
                         "disclaimer": "SIMULATED: no real airbag is connected or fired"})


SEATS = ["driver", "front_passenger", "rear_left", "rear_centre", "rear_right"]


class VirtualSeats(Sensor):
    name = "seats"

    def __init__(self, rng):
        self.rng = rng
        self.randomise()

    def randomise(self):
        r = self.rng
        n = int(r.choice([1, 1, 1, 2, 2, 3, 4, 5]))
        order = ["driver", "front_passenger", "rear_left", "rear_right", "rear_centre"][:n]
        careless = r.random() < 0.2
        self.seats = {}
        for s in SEATS:
            occ = s in order
            child = occ and s.startswith("rear") and r.random() < 0.12
            belted = occ and (child or (r.random() > (0.5 if careless else 0.08)))
            self.seats[s] = {"occupied": occ, "belted": bool(belted), "child_seat": bool(child)}

    @property
    def occupants(self):
        return sum(1 for s in self.seats.values() if s["occupied"])

    @property
    def belts_frac(self):
        occ = [s for s in self.seats.values() if s["occupied"]]
        return round(sum(s["belted"] for s in occ) / len(occ), 2) if occ else 1.0

    def read(self):
        return self.out({"occupants": self.occupants, "belted": sum(s["belted"] for s in self.seats.values()
                                                                    if s["occupied"]),
                         "child_seat": any(s["child_seat"] for s in self.seats.values()), "seats": self.seats})


class VirtualVehicle(Sensor):
    name = "vehicle"

    def __init__(self, unit, rng):
        self.unit, self.rng = unit, rng
        r = rng
        self.fuel = str(r.choice(["petrol", "petrol", "diesel", "CNG", "EV"]))
        self.level = float(r.uniform(15, 95))
        self.odo = float(r.uniform(3000, 180000))
        self.cabin = float(r.uniform(24, 34))
        self.supercap = float(r.uniform(92, 100))
        self.rssi = float(r.uniform(-95, -60))
        self.fire = False
        self.doors = {d: "closed" for d in ("front_left", "front_right", "rear_left", "rear_right")}
        self.ignition = True

    def on_crash(self, severity, direction):
        r = self.rng
        self.fire = severity >= 75 and r.random() < 0.15
        side = {"left": ["front_left", "rear_left"], "right": ["front_right", "rear_right"],
                "front": ["front_left", "front_right"], "rear": ["rear_left", "rear_right"],
                "rollover": list(self.doors)}.get(direction, [])
        for d in side:
            if severity >= 55 and r.random() < 0.5:
                self.doors[d] = "jammed"
            elif severity >= 30 and r.random() < 0.3:
                self.doors[d] = "open"
        self.ignition = not (severity >= 45 and r.random() < 0.7)

    def reset(self):
        self.fire = False
        self.doors = {d: "closed" for d in self.doors}
        self.ignition = True

    def tick(self, dt_s):
        u = self.unit
        if u.speed_kmh > 1:
            self.odo += u.speed_kmh * dt_s / 3600
            self.level = max(5.0, self.level - dt_s * 0.0005)
        self.rssi = float(np.clip(self.rssi + self.rng.normal(0, 0.6), -110, -55))

    def read(self):
        u = self.unit
        no_svc = u.in_tunnel
        rssi = None if no_svc else round(self.rssi)
        bars = 0 if no_svc else int(np.clip((self.rssi + 110) / 12, 0, 5))
        f = {"ignition": "on" if self.ignition else "off",
             "battery_v": round((13.9 if self.ignition else 12.4) + float(self.rng.normal(0, 0.05)), 2),
             "backup_supercap_pct": round(self.supercap, 1),
             "gsm_rssi_dbm": rssi, "gsm_bars": bars,
             "network": "no service" if no_svc else ("4G LTE" if self.rssi > -100 else "2G (SMS only)"),
             "cabin_temp_c": round(self.cabin + (8 if self.fire else 0), 1), "fire_smoke": self.fire,
             "doors": self.doors, "energy": self.fuel,
             ("battery_soc_pct" if self.fuel == "EV" else "fuel_pct"): round(self.level, 1),
             "odometer_km": round(self.odo, 1)}
        if self.fuel == "EV":
            f["hv_isolation"] = "fault" if self.fire else "ok"
        return self.out(f)


FIRST = ["Arjun", "Priya", "Rahul", "Ananya", "Vikram", "Meera", "Karthik", "Divya", "Rohan", "Sneha", "Imran",
         "Fatima", "Joseph", "Lakshmi", "Harpreet", "Aditi", "Suresh", "Kavya", "Nikhil", "Zara"]
LAST = ["Demo", "Testcase", "Sample", "Placeholder", "Example"]
MODELS = ["compact hatchback", "mid-size sedan", "compact SUV", "7-seat MPV", "electric hatchback", "pickup truck"]


class DriverProfile(Sensor):
    """FAKE driver profile for the demo. Not a real person."""
    name = "driver"

    def __init__(self, plate_state: str, rng, unit_id: str):
        r = rng
        self.fields = {
            "name": f"{r.choice(FIRST)} {r.choice(LAST)} (FAKE)",
            "blood_group": str(r.choice(["O+", "O+", "B+", "B+", "A+", "AB+", "O-", "A-", "B-"])),
            "emergency_contacts": [{"name": f"{r.choice(FIRST)} (FAKE)", "relation": str(r.choice(["spouse", "parent", "sibling", "friend"])),
                                    "phone": f"+91 90000 {int(r.integers(10000, 99999))}"} for _ in range(2)],
            "allergies": str(r.choice(["none known", "none known", "penicillin", "sulfa drugs", "latex", "peanuts"])),
            "vehicle_model": str(r.choice(MODELS)),
            "number_plate": f"{plate_state} {int(r.integers(1, 99)):02d} {chr(65 + int(r.integers(0, 26)))}{chr(65 + int(r.integers(0, 26)))} {int(r.integers(1000, 9999))}",
            "unit_id": unit_id,
        }

    def read(self):
        return self.out(self.fields)


class Diagnostics(Sensor):
    name = "diagnostics"

    def __init__(self, unit, rng, tel: Telemetry | None = None):
        self.unit, self.tel = unit, tel
        self.fw = "cs-fw 0.3.0 (virtual)"
        self.boot = time.time()

    def read(self):
        u = self.unit
        ab = u.airbag
        health = {"imu": "ok", "safing_accel": "ok" if u.safing.healthy else "FAULT",
                  "gps": "no fix (tunnel)" if u.in_tunnel else "ok",
                  "gsm": "no service" if u.in_tunnel else "ok", "airbag_squibs": "FAULT" if ab.squib_fault() else "ok"}
        fsrc = {}
        fw, hb = self.fw, iso()
        if self.tel is not None:
            last = self.tel.last
            if self.tel.fresh():
                fw = last.get("fw", "unknown")
                hb = iso(self.tel.wall)
                health["imu"] = "ok" if last.get("mpu_ok", True) else "FAULT (MPU6050 not found)"
                fsrc = {"firmware_version": LIVE, "last_heartbeat": LIVE, "imu_health": LIVE}
            else:
                fw = last.get("fw", "unknown") + " (offline)" if last else "never connected"
                hb = iso(self.tel.wall) if self.tel.wall else None
                health["imu"] = "OFFLINE"
        ok = all(v == "ok" or v.startswith("no ") for v in health.values())
        return self.out({"self_test": "PASS" if ok else "FAIL", "sensor_health": health, "firmware_version": fw,
                         "last_heartbeat": hb, "uptime_s": round(time.time() - self.boot)},
                        fsrc)
