"""Crash alert dashboard (FastAPI).

Run:  uvicorn dashboard.app:app --port 8000      (from the repo root)
  /admin        DIGITAL TWIN control room (dashboard/twin.py): 5 cities, 100 ambulances, live crashes, ML metrics
  /unit         user (in-vehicle) view of one crash unit, real ESP32 signals marked LIVE HARDWARE
  /control      original control room: every incident and field, live fleet map, dispatch, full live log
  /crew/<id>    ambulance crew phone page: gets the job offer, accept/decline, shares live GPS
  /             dispatcher view (map first);  /ambulance  read-only crew view (older)
  /api/stream   Server-Sent Events: log entries (default event) and fleet positions (event: fleet)
  /api/fleet    the original 5-unit demo fleet (the crew pages use it); /api/units is the twin's (see twin.py)
  /track/<event_id>?k=<token>   read-only page for relatives (no controls); the token comes from the ntfy alert
  /api/ice/<vehicle_id>         emergency-contact (ICE) profile per vehicle; family alerts go out over ntfy (notify.py)

How an alert reaches an ambulance:
  1. A RED or YELLOW alert with a location arrives (HTTP or SMS).
  2. The nearest FREE unit (straight-line from its current position) is notified on its crew page.
  3. The crew accepts within OFFER_TIMEOUT_S, or declines; on decline or timeout the next nearest is notified.
     The dispatcher can assign any free unit by hand at any time (overrides the offer).
  4. The unit drives to the crash, then the hospital, then back to base. A unit with a crew phone sharing GPS
     moves with that phone and arrives by geofence; a unit without one is SIMULATED along the OSRM route.
GREEN alerts and alerts without a location are never auto-dispatched: call back first.
Everything is held in memory (demo). Every log entry is also printed to the server terminal.
"""
from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import json
import os
import pathlib
import sys
import time
from typing import Callable
from urllib.parse import urlencode

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT / "sim") not in sys.path:
    sys.path.insert(0, str(ROOT / "sim"))

from crashsense.sms import decode_sms  # noqa: E402

from . import fleet, routing  # noqa: E402
from . import notify as notify_mod  # noqa: E402
from . import pages as pages_mod  # noqa: E402
from . import security  # noqa: E402
from .recordings import RecordingStore  # noqa: E402
from .store import IncidentStore  # noqa: E402
from . import twin as twin_mod  # noqa: E402
from . import vboard as vboard_mod  # noqa: E402
from .hospitals import apply_demo_levels, haversine_km, load_hospitals  # noqa: E402
from .rules import recommend  # noqa: E402

STATIC = pathlib.Path(__file__).resolve().parent / "static"
DEFAULT_CSV = ROOT / "data" / "hospitals.csv"
DEMO_LEVELS_CSV = ROOT / "data" / "trauma_levels_demo.csv"

STATUSES = ["new", "acknowledged", "dispatched", "on_scene", "transporting", "at_hospital", "closed", "false_alarm"]
DONE = ("closed", "false_alarm")
UNIT_STATE = {"dispatched": "en route", "on_scene": "on scene", "transporting": "transporting",
              "at_hospital": "at hospital"}

_COLOURS = {"alert": "\033[91m", "merge": "\033[95m", "duplicate": "\033[90m", "suggest": "\033[96m",
            "route": "\033[94m", "offer": "\033[33m", "assign": "\033[93m", "status": "\033[92m",
            "unit": "\033[36m", "callback": "\033[93m", "note": "\033[97m", "reset": "\033[90m",
            "family": "\033[35m"}


def _now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _fmt_num(v, unit):
    return "?" if v is None else f"{v:g} {unit}"


def _short(base: str) -> str:
    return base.replace("Demo base - ", "")


def create_app(hospitals_csv=DEFAULT_CSV, router: Callable = routing.route, echo: bool | None = None,
               clock: Callable[[], float] = time.monotonic, background: bool = True,
               twin_world=None, notifier: notify_mod.Notifier | None = None,
               eta: Callable | None = None, recordings: RecordingStore | None = None,
               policy: security.Policy | None = None, store: IncidentStore | None = None) -> FastAPI:
    hospitals = load_hospitals(hospitals_csv)
    if hospitals_csv == DEFAULT_CSV and os.environ.get("CS_TRAUMA_DEMO") != "0":
        hospitals = apply_demo_levels(hospitals, DEMO_LEVELS_CSV)
    policy = policy if policy is not None else security.Policy()
    notifier = notifier if notifier is not None else notify_mod.Notifier()
    recordings = recordings if recordings is not None else RecordingStore()
    if eta is None:  # road ETA only with the real router; tests and offline runs pass their own router
        eta = routing.eta_minutes if router is routing.route else routing.straight_eta
    hospital_eta = routing.eta_minutes_from if router is routing.route else routing.straight_eta_from
    incidents: dict[str, dict] = {}
    if store is None:
        store = IncidentStore(":memory:" if "pytest" in sys.modules and not os.environ.get("CS_DB") else None)
    dirty: set[str] = set()
    for _eid, _inc in store.load_all().items():          # restored after a restart
        if _inc.get("status") not in DONE:
            _inc.update(unit=None, offer_unit=None, waiting=False, restored=True)
            _inc.setdefault("timeline", []).append(
                {"seq": 0, "at": _now(), "kind": "restore", "event_id": _eid,
                 "text": "Restored after a dashboard restart: unit assignment cleared, assign again"})
        incidents[_eid] = _inc
    purged = store.purge()
    log: list[dict] = []
    units = fleet.new_fleet()
    settings = {"auto_dispatch": True}
    subscribers: set[asyncio.Queue] = set()
    if echo is None:
        echo = os.environ.get("CS_LOG_QUIET") != "1" and "pytest" not in sys.modules

    # ------------------------------------------------------------------ broadcast + log
    def broadcast(event: str, payload) -> None:
        for q in list(subscribers):
            q.put_nowait((event, payload))

    def emit(kind: str, text: str, eid: str | None = None) -> dict:
        entry = {"seq": len(log) + 1, "at": _now(), "kind": kind, "event_id": eid, "text": text}
        log.append(entry)
        if eid in incidents:
            incidents[eid]["timeline"].append(entry)
            dirty.add(eid)
        if echo:
            c = _COLOURS.get(kind, "")
            print(f"{c}[{entry['at'][11:19]}] {kind.upper():9} {eid or '-':8}  {text}\033[0m", flush=True)
        broadcast("log", entry)
        return entry

    def fleet_view(with_path=True):
        now = clock()
        return [fleet.public(u, now, with_path) for u in units]

    def push_fleet():
        broadcast("fleet", fleet_view(with_path=False))

    # ------------------------------------------------------------------ helpers
    def unit_by_id(uid):
        return next((u for u in units if u["id"] == uid), None)

    def need_unit(uid):
        u = unit_by_id(uid)
        if u is None:
            raise HTTPException(404, "unknown unit")
        return u

    def need(eid):
        if eid not in incidents:
            raise HTTPException(404, "unknown incident")
        return incidents[eid]

    def has_loc(inc):
        return inc.get("lat") is not None and inc.get("lon") is not None

    def dist_km(u, inc):
        return haversine_km(u["lat"], u["lon"], inc["lat"], inc["lon"])

    def free_units(inc=None):
        skip = set(inc.get("declined", [])) if inc else set()
        return [u for u in units if u["status"] == "available" and not u["offer"] and u["id"] not in skip]

    def needs_als(inc):
        return inc.get("severity") == "RED" or inc.get("vehicle_type") == "two_wheeler" or bool(inc.get("rollover"))

    def candidates(inc):
        """Free units that fit: ALS for RED, two-wheeler and rollover alerts when one is free, else any free unit."""
        free = free_units(inc)
        if needs_als(inc):
            als = [u for u in free if u.get("type") == "ALS"]
            if als:
                return als, None
            if free:
                return free, "no ALS unit free: nearest BLS offered, ALS still needed"
        return free, None

    def nearest_free(inc):
        """Cheap straight-line pick, for the dispatcher's 'suggested' hint on every page refresh."""
        free, _ = candidates(inc)
        return min(free, key=lambda u: dist_km(u, inc)) if free and has_loc(inc) else None

    def fastest_free(inc):
        """The unit that reaches the crash first by road: the 4 nearest by straight line, ranked by one OSRM
        table request. Returns (unit, eta_min, source, note)."""
        free, note = candidates(inc)
        if not free or not has_loc(inc):
            return None, None, None, note
        short = sorted(free, key=lambda u: dist_km(u, inc))[:4]
        t = eta([(u["lat"], u["lon"]) for u in short], (inc["lat"], inc["lon"]))
        ranked = [(m, u) for m, u in zip(t["minutes"], short) if m is not None]
        if not ranked:
            return short[0], None, "straight_line", note
        m, u = min(ranked, key=lambda x: x[0])
        return u, m, t["source"], note

    def describe(inc):
        where = "location unknown" if not has_loc(inc) else f"{inc['lat']:.5f}, {inc['lon']:.5f}"
        return (f"{inc.get('severity')} {inc.get('vehicle_type')} at {where}; "
                f"dV {_fmt_num(inc.get('delta_v_kmh'), 'km/h')}, peak {_fmt_num(inc.get('peak_g'), 'g')}, "
                f"flags: {', '.join(inc.get('flags') or []) or 'none'}")

    def hospital_of(inc):
        return (inc.get("recommendation") or {}).get("hospital")

    def road_route(pts, apply):
        """Straight line at once; with the real router the road route follows from a worker thread, so a slow or
        missing network never stalls the event loop. Test routers are called directly."""
        if router is not routing.route:
            r = router(pts)
            apply(r)
            return r
        first = routing.straight_line(pts)
        apply(first)
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            r = router(pts)
            apply(r)
            return r
        fut = loop.run_in_executor(None, router, pts)

        def done(f):
            if not f.cancelled() and f.exception() is None and f.result()["source"] == "osrm":
                apply(f.result())
        fut.add_done_callback(done)
        return first

    def route_unit(u, lat, lon, leg):
        """Route from the unit's position. A SIMULATED unit drives along it; a GPS unit uses it for map and ETA."""
        pts = [(u["lat"], u["lon"]), (lat, lon)]

        def apply(r):
            if u.get("leg") in (None, leg) and u.get("_travelled", 0.0) < 0.3:   # still at the start of this leg
                fleet.set_path(u, r, leg)
                push_fleet()
        return road_route(pts, apply)

    # ------------------------------------------------------------------ offers
    def offer(inc, now):
        eid = inc["event_id"]
        u, eta_min, src, note = fastest_free(inc)
        if u is None:
            if not inc.get("waiting"):
                inc["waiting"] = True
                emit("offer", "No free ambulance right now: will notify the first unit that becomes free "
                     "(dispatcher can re-assign)", eid)
            return
        inc["waiting"] = False
        u["status"] = "notified"
        u["offer"] = {"incident": eid, "created": now, "expires": now + fleet.OFFER_TIMEOUT_S}
        inc["offer_unit"] = u["id"]
        who = "simulated crew" if u["source"] == "sim" else "crew phone"
        how = (f"fastest by road, about {eta_min:g} min" if src == "osrm" else
               f"nearest, about {eta_min:g} min at {routing.FALLBACK_KMH:g} km/h straight-line" if eta_min is not None
               else "nearest")
        emit("offer", f"Notified {u['id']} {u.get('type', '')} ({_short(u['base'])}): {how}, "
             f"{dist_km(u, inc):.1f} km straight-line." + (f" {note}." if note else "")
             + f" Waiting for {who} to accept ({fleet.OFFER_TIMEOUT_S} s)", eid)
        push_fleet()

    def withdraw(u, why=None):
        o = u["offer"]
        if not o:
            return
        inc = incidents.get(o["incident"])
        u["offer"] = None
        u["status"] = "available"
        if inc and inc.get("offer_unit") == u["id"]:
            inc["offer_unit"] = None
        if why:
            emit("offer", f"Offer to {u['id']} withdrawn: {why}", o["incident"])

    def accept(u, now, who):
        eid = u["offer"]["incident"]
        inc = incidents[eid]
        withdraw(u)
        dispatch(inc, u, f"accepted by {who}", now)

    def decline(u, now, reason):
        eid = u["offer"]["incident"]
        inc = incidents[eid]
        inc.setdefault("declined", []).append(u["id"])
        withdraw(u)
        emit("offer", f"{u['id']} {reason}: notifying the next nearest unit", eid)
        if inc["status"] not in DONE and not inc["unit"]:
            offer(inc, now)

    # ------------------------------------------------------------------ dispatch and workflow
    def send_home(u, now):
        u.update(status="available", incident=None, offer=None, returning=True, _dwell_until=None)
        if u["source"] == "sim" and haversine_km(u["lat"], u["lon"], u["base_lat"], u["base_lon"]) > 0.05:
            route_unit(u, u["base_lat"], u["base_lon"], "to_base")
        else:
            fleet.clear_path(u)
            u["returning"] = False

    def dispatch(inc, u, how, now):
        eid = inc["event_id"]
        if inc["unit"] and inc["unit"] != u["id"]:
            old = unit_by_id(inc["unit"])
            send_home(old, now)
            emit("assign", f"{old['id']} released (re-assigned)", eid)
        for other in units:
            if other is not u and other["offer"] and other["offer"]["incident"] == eid:
                withdraw(other, "dispatcher assigned another unit")
        u.update(status="en route", incident=eid, offer=None, returning=False, _dwell_until=None)
        inc.update(unit=u["id"], status="dispatched", waiting=False, offer_unit=None)
        if has_loc(inc):
            r = route_unit(u, inc["lat"], inc["lon"], "to_scene")
            src = "road route" if r["source"] == "osrm" else "straight line"
            drive = f" Simulated drive at {fleet.SIM_SPEEDUP:g}x speed." if u["source"] == "sim" else " Live GPS."
            emit("assign", f"{u['id']} ({_short(u['base'])}) dispatched, {how}: {r['distance_km']:g} km, "
                 f"ETA about {u['eta_min']:g} min ({src}).{drive}", eid)
        else:
            emit("assign", f"{u['id']} dispatched, {how} (crash location unknown)", eid)
        push_fleet()

    def set_status(inc, status, note, by, now):
        eid = inc["event_id"]
        old = inc["status"]
        if old == status:
            return
        inc["status"] = status
        u = unit_by_id(inc["unit"]) if inc["unit"] else None
        emit("status", f"Status {old} -> {status}" + (f" ({u['id']})" if u else "") + f" by {by}"
             + (f": {note}" if note else ""), eid)
        if u and status in UNIT_STATE:
            u["status"] = UNIT_STATE[status]
        h = hospital_of(inc)
        if u and u["source"] == "sim":  # keep the simulated drive in step with the status
            if status == "on_scene":
                fleet.clear_path(u)
                u["_dwell_until"] = now + fleet.SCENE_DWELL_S / fleet.SIM_SPEEDUP
            elif status == "transporting":
                u["_dwell_until"] = None
                if h:
                    route_unit(u, h["lat"], h["lon"], "to_hospital")
            elif status == "at_hospital":
                fleet.clear_path(u)
                u["_dwell_until"] = now + fleet.HANDOVER_DWELL_S / fleet.SIM_SPEEDUP
        elif u:
            if status == "transporting" and h:
                route_unit(u, h["lat"], h["lon"], "to_hospital")
            elif status in ("on_scene", "at_hospital"):
                fleet.clear_path(u)
        if status in DONE:
            inc["waiting"] = False
            for o in units:
                if o["offer"] and o["offer"]["incident"] == eid:
                    withdraw(o, "incident closed" if status == "closed" else "marked false alarm")
            if u:
                send_home(u, now)
                emit("unit", f"{u['id']} free again" + (", driving back to base (simulated)" if u["returning"] else ""), eid)
        if status == "false_alarm":
            notifier.app_cancelled(eid)
        if status == "false_alarm" and notifier.cancelled(eid, inc.get("device_id")):
            emit("family", "CANCELLED follow-up queued to the emergency contact (ntfy)", eid)
        push_fleet()

    def on_arrive(u, now):
        leg = u["leg"]
        fleet.clear_path(u)
        inc = incidents.get(u["incident"]) if u["incident"] else None
        if leg == "to_scene" and inc and inc["status"] == "dispatched":
            set_status(inc, "on_scene", "", "arrival (simulated drive)", now)
        elif leg == "to_hospital" and inc and inc["status"] == "transporting":
            set_status(inc, "at_hospital", "", "arrival (simulated drive)", now)
        elif leg == "to_base":
            u["returning"] = False
            emit("unit", f"{u['id']} back at {_short(u['base'])} base")

    def after_dwell(u, now):
        inc = incidents.get(u["incident"]) if u["incident"] else None
        if not inc:
            return
        if inc["status"] == "on_scene":
            h = hospital_of(inc)
            if h:
                set_status(inc, "transporting", f"to {h['name']}", "simulated crew", now)
            else:
                set_status(inc, "closed", "treated on scene, no transport", "simulated crew", now)
        elif inc["status"] == "at_hospital":
            set_status(inc, "closed", "patient handed over", "simulated crew", now)

    def persist() -> None:
        for eid in list(dirty):
            dirty.discard(eid)
            if eid in incidents:
                store.save(incidents[eid])

    def tick(now: float, dt_s: float) -> None:
        persist()
        moved = False
        for u in units:
            if u["offer"]:
                if u["source"] == "sim" and now >= u["offer"]["created"] + fleet.SIM_ACCEPT_S:
                    accept(u, now, "simulated crew")
                elif now >= u["offer"]["expires"]:
                    decline(u, now, f"did not answer within {fleet.OFFER_TIMEOUT_S} s")
                moved = True
            if u["source"] == "sim" and u["path"]:
                moved = True
                if fleet.advance(u, dt_s):
                    on_arrive(u, now)
            if u["_dwell_until"] and now >= u["_dwell_until"]:
                u["_dwell_until"] = None
                after_dwell(u, now)
                moved = True
        if settings["auto_dispatch"]:
            for inc in incidents.values():
                if inc.get("waiting") and not inc["unit"] and inc["status"] not in DONE and nearest_free(inc):
                    offer(inc, now)
        if moved:
            push_fleet()

    # ------------------------------------------------------------------ alert intake
    def upsert(data: dict, channel: str) -> dict:
        eid = data["event_id"]
        inc = incidents.get(eid)
        is_new = inc is None
        if is_new:
            inc = {"channels": [], "received": [], "callbacks": [], "status": "new", "timeline": [],
                   "unit": None, "offer_unit": None, "declined": [], "waiting": False, "first_seen": _now()}
            incidents[eid] = inc
        full = channel == "http"
        had_full = "http" in inc["channels"]
        repeat = channel in inc["channels"]
        if full or not had_full:  # the JSON payload wins over the integer-rounded SMS fields
            for k, v in data.items():
                if k != "channel":
                    inc[k] = v
        flags = inc.get("flags") or []
        inc["gps_fix"] = inc.get("lat") is not None and "no_fix" not in flags
        if not repeat:
            inc["channels"].append(channel)
        inc["received"].append({"channel": channel, "at": _now()})

        label = "4G/HTTP (JSON)" if full else "SMS"
        if is_new:
            emit("alert", f"New alert via {label}: {describe(inc)}"
                 + (" [UNSIGNED: device not authenticated]" if full and inc.get("device_auth") == "unsigned" else ""), eid)
        elif repeat:
            emit("duplicate", f"Repeat copy via {label} ignored (same event_id, retry from the unit)", eid)
            return inc
        else:
            emit("merge", f"Same event also arrived via {label}: merged, "
                 + ("full JSON values replace the SMS ones" if full else "kept the full JSON values"), eid)

        if not had_full or full:
            inc["recommendation"] = recommend(inc, hospitals, hospital_eta)
            rec = inc["recommendation"]
            h = rec["hospital"]
            road = f", about {h['eta_min']:g} min by road" if h and h["eta_source"] == "osrm" else ""
            dest = f"{h['name']} ({h['straight_km']} km straight-line{road}; {h['trauma_label']})" if h else "no hospital (see notes)"
            emit("suggest", f"Suggested destination: {dest}; resources: {', '.join(rec['resources']) or 'standard'}"
                 + (f"; notes: {'; '.join(rec['notes'])}" if rec["notes"] else ""), eid)
            inc["route"] = None
            if has_loc(inc):
                base = routing.nearest_base(inc["lat"], inc["lon"])
                pts = [(base["lat"], base["lon"]), (inc["lat"], inc["lon"])]
                if h:
                    pts.append((h["lat"], h["lon"]))
                road_route(pts, lambda r, inc=inc, base=base: inc.update(route={**r, "base": base}))
        if is_new:
            # family push: queued on a background thread, so it never delays the dispatch below
            if notifier.alert({"event_id": eid, "vehicle_id": inc.get("device_id"), "severity": inc.get("severity"),
                               "lat": inc.get("lat"), "lon": inc.get("lon"), "gps_fix": inc["gps_fix"],
                               "vehicle_label": f"{inc.get('device_id')} ({inc.get('vehicle_type')})"}):
                emit("family", "Alert queued to the emergency contact (ntfy)", eid)
            if notifier.app_alert(eid, inc.get("severity"), "SIMULATED" in str(inc.get("source") or "").upper()
                                  or inc.get("source") == "VIRTUAL BOARD"):
                emit("family", "Alert queued to phones with the CrashGuard app", eid)
            if not settings["auto_dispatch"]:
                emit("offer", "Auto-dispatch is off: dispatcher assigns a unit by hand", eid)
            elif inc.get("severity") == "GREEN":
                emit("offer", "GREEN: no automatic dispatch. Call back to verify first", eid)
            elif not has_loc(inc):
                emit("offer", "Location unknown: no automatic dispatch. Call back to get the location", eid)
            else:
                offer(inc, clock())
        persist()
        return inc

    def view(inc):
        out = dict(inc)
        if not inc["unit"] and inc["status"] not in DONE:
            u = nearest_free(inc)
            out["suggested_unit"] = u["id"] if u else None
        return out

    # ------------------------------------------------------------------ app
    @contextlib.asynccontextmanager
    async def lifespan(_app):
        task = twin_task = vb_task = None
        if background:
            twin_task = asyncio.create_task(twin.run())
            vb_task = asyncio.create_task(vboards.run())
            async def loop():
                last = clock()
                while True:
                    await asyncio.sleep(1.0)
                    now = clock()
                    try:
                        tick(now, now - last)
                    except Exception as e:  # noqa: BLE001 - never let the fleet loop die
                        print(f"fleet tick error: {e!r}", flush=True)
                    last = now
            task = asyncio.create_task(loop())
        yield
        persist()
        for t in (task, twin_task, vb_task):
            if t:
                t.cancel()

    app = FastAPI(title="Crash unit dashboard (demo)", lifespan=lifespan)
    app.add_middleware(security.AuthMiddleware, policy=policy, units=lambda: [u["id"] for u in units])
    app.state.policy = policy
    app.state.store = store
    if echo and purged:
        print(f"[store] retention: removed {purged} closed incident(s) older than {store.retention_days:g} days", flush=True)
    if echo and policy.open:
        print("\033[33m[security] CS_ADMIN_TOKEN not set: the control room is OPEN (demo mode). "
              "Set it before you put this on a network.\033[0m", flush=True)
    app.state.tick = tick
    app.state.units = units
    app.state.notifier = notifier
    twin = twin_mod.attach(app, twin_world, notifier)
    # in-process delivery for virtual boards: the same handlers the HTTP routes use
    app.state.ingest = lambda payload: view(upsert(payload, "http"))
    app.state.ingest_sms = lambda text: ingest_sms(text)
    vboards = vboard_mod.attach(app, twin.world)

    def bystander(dev: str, lat: float, lon: float, acc: float | None) -> dict:
        """Alert-path side of a bystander report: fill a missing location, or open a new incident."""
        open_inc = [i for i in incidents.values() if i.get("device_id") == dev and i["status"] not in DONE]
        acc_txt = f"±{round(acc or 50)} m"
        if open_inc:
            inc = open_inc[-1]
            eid = inc["event_id"]
            if has_loc(inc):
                emit("bystander", f"Bystander at the scene confirmed the crash ({acc_txt})", eid)
                return {"result": "confirmed", "incident": eid, "dispatched": bool(inc["unit"]),
                        "message": "Thank you. The control room already has this crash and its location."}
            inc.update(lat=round(lat, 6), lon=round(lon, 6), gps_fix=True, location_source="bystander phone")
            emit("bystander", f"Bystander shared the scene location ({acc_txt}) from the QR sticker", eid)
            inc["recommendation"] = recommend(inc, hospitals, hospital_eta)
            if settings["auto_dispatch"] and inc.get("severity") != "GREEN" and not inc["unit"]:
                offer(inc, clock())
            persist()
            return {"result": "attached", "incident": eid, "dispatched": bool(inc["unit"] or inc["offer_unit"]),
                    "message": "Thank you. Your location was added to the alert from this vehicle. "
                               "An ambulance is being sent."}
        now = time.time()
        payload = {"v": 1, "event_id": pages_mod.bystander_event_id(dev, now), "device_id": dev,
                   "ts_utc": _now(), "epoch": int(now), "trigger": "bystander", "vehicle_type": "unknown",
                   "lat": round(lat, 6), "lon": round(lon, 6), "gps_fix": True, "severity": "YELLOW",
                   "flags": ["bystander_report"], "location_source": "bystander phone",
                   "severity_note": "reported by a bystander; no crash data from the unit"}
        inc = upsert(payload, "http")
        return {"result": "new", "incident": inc["event_id"], "dispatched": bool(inc["unit"] or inc["offer_unit"]),
                "message": "Thank you. The control room got your report and location. Call 112 as well if "
                           "anyone is badly hurt."}

    app.state.bystander = bystander
    pages_mod.attach(app, twin.world, notifier.public_url)

    @app.post("/api/incidents")
    async def post_incident(request: Request, payload: dict = Body(...)):
        for k in ("event_id", "severity", "vehicle_type"):
            if k not in payload:
                raise HTTPException(400, f"missing {k}")
        payload["device_auth"] = getattr(request.state, "device_auth", "unsigned")
        return view(upsert(payload, "http"))

    def ingest_sms(text: str) -> dict:
        data = decode_sms(text)
        data["ts_utc"] = dt.datetime.fromtimestamp(data["epoch"], dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        data["trigger"] = "manual" if "manual_sos" in data["flags"] else "auto"
        data["rollover"] = "rollover" in data["flags"]
        return view(upsert(data, "sms"))

    @app.post("/api/sms")
    async def post_sms(request: Request):
        body = (await request.body()).decode("utf-8", "replace")
        if body.lstrip().startswith("{"):
            body = (await request.json()).get("text", "")
        try:
            return ingest_sms(body)
        except (ValueError, KeyError) as e:
            raise HTTPException(400, f"bad SMS: {e}") from e

    @app.get("/api/incidents")
    async def list_incidents():
        return sorted((view(i) for i in incidents.values()), key=lambda i: i.get("epoch", 0), reverse=True)

    @app.get("/api/incidents/{eid}")
    async def get_incident(eid: str):
        return view(need(eid))

    @app.post("/api/incidents/{eid}/callback")
    async def callback(eid: str):
        inc = need(eid)
        entry = {"at": _now(), "note": "SIMULATED: call-back requested (no telephony connected in this demo)"}
        inc["callbacks"].append(entry)
        if inc["status"] == "new":
            inc["status"] = "acknowledged"
        emit("callback", "Call-back to the vehicle requested (SIMULATED: no telephony in this demo)", eid)
        return entry

    @app.post("/api/incidents/{eid}/assign")
    async def assign(eid: str, body: dict = Body(...)):
        inc = need(eid)
        u = unit_by_id(body.get("unit_id"))
        if u is None:
            raise HTTPException(400, "unknown unit")
        if inc["status"] in DONE:
            raise HTTPException(409, f"incident is {inc['status'].replace('_', ' ')}")
        mine = u["incident"] == eid or (u["offer"] and u["offer"]["incident"] == eid)
        if not mine and (u["status"] != "available" or u["offer"]):
            raise HTTPException(409, f"{u['id']} is busy ({u['status']})")
        if u["offer"]:
            withdraw(u)
        dispatch(inc, u, "assigned by dispatcher", clock())
        return view(inc)

    @app.post("/api/incidents/{eid}/status")
    async def post_status(eid: str, body: dict = Body(...)):
        inc = need(eid)
        status = body.get("status")
        if status not in STATUSES or status == "new":
            raise HTTPException(400, f"status must be one of {STATUSES[1:]}")
        if status in ("on_scene", "transporting", "at_hospital") and not inc["unit"]:
            raise HTTPException(409, "assign a unit first")
        set_status(inc, status, (body.get("note") or "").strip(), "dispatcher", clock())
        return view(inc)

    @app.post("/api/incidents/{eid}/note")
    async def add_note(eid: str, body: dict = Body(...)):
        need(eid)
        text = (body.get("text") or "").strip()
        if not text:
            raise HTTPException(400, "empty note")
        return emit("note", text[:500], eid)

    # ---- crew endpoints (the /crew/<id> phone page calls these)
    @app.get("/api/fleet")
    async def list_units():
        return fleet_view()

    @app.post("/api/units/{uid}/accept")
    async def unit_accept(uid: str):
        u = need_unit(uid)
        if not u["offer"]:
            raise HTTPException(409, "no pending job for this unit")
        accept(u, clock(), "crew")
        return fleet.public(u, clock())

    @app.post("/api/units/{uid}/decline")
    async def unit_decline(uid: str):
        u = need_unit(uid)
        if not u["offer"]:
            raise HTTPException(409, "no pending job for this unit")
        decline(u, clock(), "declined by crew")
        return fleet.public(u, clock())

    @app.post("/api/units/{uid}/position")
    async def unit_position(uid: str, body: dict = Body(...)):
        u = need_unit(uid)
        try:
            lat, lon = float(body["lat"]), float(body["lon"])
        except (KeyError, TypeError, ValueError) as e:
            raise HTTPException(400, "lat and lon required") from e
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise HTTPException(400, "lat/lon out of range")
        now = clock()
        first = u["source"] != "gps"
        u.update(source="gps", lat=lat, lon=lon, last_fix=_now(), _fix_mono=now, _dwell_until=None)
        if first:
            emit("unit", f"{u['id']} is now sharing live GPS from the crew phone (simulated drive stopped)")
        inc = incidents.get(u["incident"]) if u["incident"] else None
        if inc and has_loc(inc) and inc["status"] == "dispatched" and dist_km(u, inc) <= fleet.GEOFENCE_KM:
            set_status(inc, "on_scene", "", f"{u['id']} GPS (within {fleet.GEOFENCE_KM * 1000:.0f} m of the crash)", now)
        h = hospital_of(inc) if inc else None
        if inc and h and inc["status"] == "transporting" and \
                haversine_km(lat, lon, h["lat"], h["lon"]) <= fleet.GEOFENCE_KM:
            set_status(inc, "at_hospital", "", f"{u['id']} GPS (at {h['name']})", now)
        if u["path"]:
            u["eta_min"] = round(haversine_km(lat, lon, *u["path"][-1]) / fleet.DEFAULT_SPEED_KMH * 60, 1)
        push_fleet()
        return fleet.public(u, now, with_path=False)

    @app.post("/api/units/{uid}/status")
    async def unit_status(uid: str, body: dict = Body(...)):
        u = need_unit(uid)
        status = body.get("status")
        inc = incidents.get(u["incident"]) if u["incident"] else None
        if not inc:
            raise HTTPException(409, "unit has no active job")
        if status not in ("on_scene", "transporting", "at_hospital", "closed"):
            raise HTTPException(400, "status must be on_scene, transporting, at_hospital or closed")
        set_status(inc, status, (body.get("note") or "").strip(), f"{u['id']} crew", clock())
        return fleet.public(u, clock())

    @app.post("/api/units/{uid}/simulate")
    async def unit_simulate(uid: str):
        u = need_unit(uid)
        u.update(source="sim", last_fix=None, _fix_mono=None)
        emit("unit", f"{u['id']} stopped sharing GPS: back to simulated movement")
        push_fleet()
        return fleet.public(u, clock())

    @app.get("/api/settings")
    async def get_settings():
        return {**settings, "sim_speedup": fleet.SIM_SPEEDUP, "offer_timeout_s": fleet.OFFER_TIMEOUT_S}

    @app.post("/api/settings")
    async def post_settings(body: dict = Body(...)):
        if "auto_dispatch" in body:
            settings["auto_dispatch"] = bool(body["auto_dispatch"])
            emit("offer", f"Auto-dispatch to the nearest unit turned {'ON' if settings['auto_dispatch'] else 'OFF'}")
        return settings

    @app.get("/api/log")
    async def get_log(since: int = 0):
        return log[since:]

    @app.get("/api/stream")
    async def stream(request: Request):
        q: asyncio.Queue = asyncio.Queue()
        subscribers.add(q)

        async def gen():
            try:
                yield "retry: 2000\n\n"
                yield f"event: fleet\ndata: {json.dumps(fleet_view(with_path=False))}\n\n"
                while not await request.is_disconnected():
                    try:
                        event, payload = await asyncio.wait_for(q.get(), 10)
                        if event == "log":
                            yield f"data: {json.dumps(payload)}\n\n"
                        else:
                            yield f"event: {event}\ndata: {json.dumps(payload)}\n\n"
                    except asyncio.TimeoutError:
                        yield ": keep-alive\n\n"
            finally:
                subscribers.discard(q)

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.delete("/api/incidents")
    async def clear():
        """Demo reset."""
        incidents.clear()
        store.clear()
        log.clear()
        units[:] = fleet.new_fleet()
        emit("reset", "Demo reset: incidents, log and fleet cleared")
        push_fleet()
        return {"cleared": True}

    @app.get("/api/hospitals")
    async def list_hospitals():
        return [h.to_dict() for h in hospitals]

    @app.get("/api/meta")
    async def meta():
        return {"hospital_count": len(hospitals),
                "hospital_source": hospitals[0].source if hospitals else None,
                "hospital_retrieved_on": hospitals[0].retrieved_on if hospitals else None,
                "ambulance_bases": routing.AMBULANCE_BASES, "statuses": STATUSES,
                "auth": {"operators": "open (demo)" if policy.open else "login", "devices": policy.device_mode},
                "storage": {"incidents_saved": store.count(), "retention_days": store.retention_days}}

    @app.get("/api/auth")
    async def auth_state(request: Request):
        cookie = request.cookies.get(security.COOKIE)
        return {"open": policy.open, "device_mode": policy.device_mode,
                "signed_in": policy.open or policy.session_ok(cookie)}

    # ---- emergency contacts (ICE), family links and the read-only tracking page
    @app.get("/api/ice")
    async def ice_list():
        return notifier.ice.profiles

    @app.get("/api/ice/{vid}")
    async def ice_get(vid: str):
        p = notifier.ice.get(vid)
        if p is None:
            raise HTTPException(404, "no profile for this vehicle")
        return p

    @app.put("/api/ice/{vid}")
    async def ice_put(vid: str, body: dict = Body(...)):
        # DPDP Act 2023: personal data of the contact (and medical notes) only with recorded consent
        if body.get("consent") is not True:
            raise HTTPException(400, "consent: true is required (the contact agreed to be listed and to get alerts)")
        try:
            return notifier.ice.put(vid, {**body, "consent_at": _now()})
        except ValueError as e:
            raise HTTPException(400, str(e)) from e

    @app.delete("/api/ice/{vid}")
    async def ice_delete(vid: str):
        return {"deleted": notifier.ice.delete(vid)}

    # ---- real road data from a phone (/record)
    @app.post("/api/recordings")
    async def add_recordings(body: list = Body(...)):
        try:
            return recordings.add(body)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e

    @app.get("/api/recordings/summary")
    async def recordings_summary():
        return recordings.summary()

    @app.get("/record")
    async def record_page():
        return FileResponse(STATIC / "record.html")

    @app.get("/api/notify/log")
    async def notify_log():
        return notifier.log[-100:]

    # ---- alerts in the CrashGuard phone app
    @app.get("/phone")
    async def phone_page():
        return FileResponse(STATIC / "pages" / "phone.html")

    @app.post("/api/app-alerts/code")
    async def app_alerts_code():
        return {"code": notifier.app_code(), "server": notifier.server}

    @app.post("/api/app-alerts/test")
    async def app_alerts_test():
        return notifier.app_test()

    @app.get("/api/app-alerts/qr.svg")
    async def app_alerts_qr():
        link = "crashguard://alerts?" + urlencode({"code": notifier.app_code(), "server": notifier.server})
        return pages_mod.qr_response(link)

    def find_any(eid):
        """(kind, incident) from the alert intake or the digital twin."""
        if eid in incidents:
            return "alert", incidents[eid]
        inc = twin.world.incidents.get(eid)
        return ("twin", inc) if inc else (None, None)

    def contact_for(eid):
        kind, inc = find_any(eid)
        if inc is None:
            raise HTTPException(404, "unknown incident")
        if kind == "alert":
            vid, lat, lon = inc.get("device_id"), inc.get("lat"), inc.get("lon")
        else:
            vid, lat, lon = inc["unit_id"], inc["location"]["lat"], inc["location"]["lon"]
        ice = notifier.ice.get(vid)
        return {"vehicle_id": vid, "ice": ice, "ice_tel": notify_mod.tel_url((ice or {}).get("phone")),
                **notifier.links(eid, lat, lon), "notifications": notifier.status(eid)}

    @app.get("/api/incidents/{eid}/contact")
    async def incident_contact(eid: str):
        """Dispatcher only: relative's details, call links and family-notification delivery state."""
        return contact_for(eid)

    def track_view(eid, k):
        kind, inc = find_any(eid)
        if inc is None or not notifier.token_ok(eid, k):
            raise HTTPException(404, "unknown or expired link")
        links = contact_for(eid)
        if kind == "alert":
            u = unit_by_id(inc["unit"]) if inc.get("unit") else None
            h = hospital_of(inc)
            out = {"severity": inc.get("severity"), "status": inc["status"], "created_at": inc.get("ts_utc"),
                   "gps_fix": inc.get("gps_fix"), "ambulance": u and {"id": u["id"], "status": u["status"],
                                                                      "eta_min": u.get("eta_min")},
                   "hospital": h and {"name": h["name"], "trauma_label": h.get("trauma_label")}}
        else:
            a = twin.world.ambulances.get(inc["ambulance_id"]) if inc.get("ambulance_id") else None
            hs = twin.world.hospitals[inc["city"]]
            h = next((x for x in hs if x["id"] == inc.get("hospital_id")), None)
            out = {"severity": inc["severity_class"], "status": inc["status"], "created_at": inc["created_at"],
                   "gps_fix": inc.get("gps_fix"), "ambulance": a and {"id": a["id"], "status": a["status"],
                                                                      "eta_min": a.get("eta_min")},
                   "hospital": h and {"name": h["name"], "trauma_label": h.get("trauma_label")},
                   "simulated": True}
        return {"event_id": eid, **out, "maps_url": links["maps_url"], "jitsi_url": links["jitsi_url"],
                "control_phone": links["control_phone"], "control_tel": links["control_tel"]}

    @app.get("/api/track/{eid}")
    async def track_api(eid: str, k: str | None = None):
        return track_view(eid, k)

    @app.get("/track/{eid}")
    async def track_page(eid: str, k: str | None = None):
        track_view(eid, k)
        return FileResponse(STATIC / "track.html", headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})

    @app.get("/")
    async def dispatcher():
        return FileResponse(STATIC / "dispatcher.html")

    @app.get("/control")
    async def control():
        return FileResponse(STATIC / "admin.html")

    @app.get("/crew")
    async def crew_index():
        return FileResponse(STATIC / "crew.html")

    @app.get("/crew/{uid}")
    async def crew(uid: str):
        need_unit(uid)
        return FileResponse(STATIC / "crew.html")

    @app.get("/ambulance")
    async def ambulance():
        return FileResponse(STATIC / "ambulance.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


app = create_app()
