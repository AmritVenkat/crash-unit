"""Crash alert dashboard (FastAPI).

Run:  uvicorn dashboard.app:app --port 8000      (from the repo root)
  /admin        DIGITAL TWIN control room (dashboard/twin.py): 5 cities, 100 ambulances, live crashes, ML metrics
  /unit         user (in-vehicle) view of one crash unit, real ESP32 signals marked LIVE HARDWARE
  /control      original control room: every incident and field, live fleet map, dispatch, full live log
  /crew/<id>    ambulance crew phone page: gets the job offer, accept/decline, shares live GPS
  /             dispatcher view (map first);  /ambulance  read-only crew view (older)
  /api/stream   Server-Sent Events: log entries (default event) and fleet positions (event: fleet)
  /api/fleet    the original 5-unit demo fleet (the crew pages use it); /api/units is the twin's (see twin.py)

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

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT / "sim") not in sys.path:
    sys.path.insert(0, str(ROOT / "sim"))

from crashsense.sms import decode_sms  # noqa: E402

from . import fleet, routing  # noqa: E402
from . import twin as twin_mod  # noqa: E402
from .hospitals import haversine_km, load_hospitals  # noqa: E402
from .rules import recommend  # noqa: E402

STATIC = pathlib.Path(__file__).resolve().parent / "static"
DEFAULT_CSV = ROOT / "data" / "hospitals.csv"

STATUSES = ["new", "acknowledged", "dispatched", "on_scene", "transporting", "at_hospital", "closed"]
UNIT_STATE = {"dispatched": "en route", "on_scene": "on scene", "transporting": "transporting",
              "at_hospital": "at hospital"}

_COLOURS = {"alert": "\033[91m", "merge": "\033[95m", "duplicate": "\033[90m", "suggest": "\033[96m",
            "route": "\033[94m", "offer": "\033[33m", "assign": "\033[93m", "status": "\033[92m",
            "unit": "\033[36m", "callback": "\033[93m", "note": "\033[97m", "reset": "\033[90m"}


def _now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _fmt_num(v, unit):
    return "?" if v is None else f"{v:g} {unit}"


def _short(base: str) -> str:
    return base.replace("Demo base - ", "")


def create_app(hospitals_csv=DEFAULT_CSV, router: Callable = routing.route, echo: bool | None = None,
               clock: Callable[[], float] = time.monotonic, background: bool = True,
               twin_world=None) -> FastAPI:
    hospitals = load_hospitals(hospitals_csv)
    incidents: dict[str, dict] = {}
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

    def nearest_free(inc):
        free = free_units(inc)
        return min(free, key=lambda u: dist_km(u, inc)) if free and has_loc(inc) else None

    def describe(inc):
        where = "location unknown" if not has_loc(inc) else f"{inc['lat']:.5f}, {inc['lon']:.5f}"
        return (f"{inc.get('severity')} {inc.get('vehicle_type')} at {where}; "
                f"dV {_fmt_num(inc.get('delta_v_kmh'), 'km/h')}, peak {_fmt_num(inc.get('peak_g'), 'g')}, "
                f"flags: {', '.join(inc.get('flags') or []) or 'none'}")

    def hospital_of(inc):
        return (inc.get("recommendation") or {}).get("hospital")

    def route_unit(u, lat, lon, leg):
        """Route from the unit's position. A SIMULATED unit drives along it; a GPS unit uses it for map and ETA."""
        r = router([(u["lat"], u["lon"]), (lat, lon)])
        fleet.set_path(u, r, leg)
        return r

    # ------------------------------------------------------------------ offers
    def offer(inc, now):
        eid = inc["event_id"]
        u = nearest_free(inc)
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
        emit("offer", f"Notified {u['id']} ({_short(u['base'])}): nearest free unit, {dist_km(u, inc):.1f} km "
             f"straight-line. Waiting for {who} to accept ({fleet.OFFER_TIMEOUT_S} s)", eid)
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
        if inc["status"] != "closed" and not inc["unit"]:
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
        if status == "closed":
            for o in units:
                if o["offer"] and o["offer"]["incident"] == eid:
                    withdraw(o, "incident closed")
            if u:
                send_home(u, now)
                emit("unit", f"{u['id']} free again" + (", driving back to base (simulated)" if u["returning"] else ""), eid)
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

    def tick(now: float, dt_s: float) -> None:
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
                if inc.get("waiting") and not inc["unit"] and inc["status"] != "closed" and nearest_free(inc):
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
        if not repeat:
            inc["channels"].append(channel)
        inc["received"].append({"channel": channel, "at": _now()})

        label = "4G/HTTP (JSON)" if full else "SMS"
        if is_new:
            emit("alert", f"New alert via {label}: {describe(inc)}", eid)
        elif repeat:
            emit("duplicate", f"Repeat copy via {label} ignored (same event_id, retry from the unit)", eid)
            return inc
        else:
            emit("merge", f"Same event also arrived via {label}: merged, "
                 + ("full JSON values replace the SMS ones" if full else "kept the full JSON values"), eid)

        if not had_full or full:
            inc["recommendation"] = recommend(inc, hospitals)
            rec = inc["recommendation"]
            h = rec["hospital"]
            dest = f"{h['name']} ({h['straight_km']} km straight-line)" if h else "no hospital (see notes)"
            emit("suggest", f"Suggested destination: {dest}; resources: {', '.join(rec['resources']) or 'standard'}"
                 + (f"; notes: {'; '.join(rec['notes'])}" if rec["notes"] else ""), eid)
            inc["route"] = None
            if has_loc(inc):
                base = routing.nearest_base(inc["lat"], inc["lon"])
                pts = [(base["lat"], base["lon"]), (inc["lat"], inc["lon"])]
                if h:
                    pts.append((h["lat"], h["lon"]))
                inc["route"] = router(pts)
                inc["route"]["base"] = base
        if is_new:
            if not settings["auto_dispatch"]:
                emit("offer", "Auto-dispatch is off: dispatcher assigns a unit by hand", eid)
            elif inc.get("severity") == "GREEN":
                emit("offer", "GREEN: no automatic dispatch. Call back to verify first", eid)
            elif not has_loc(inc):
                emit("offer", "Location unknown: no automatic dispatch. Call back to get the location", eid)
            else:
                offer(inc, clock())
        return inc

    def view(inc):
        out = dict(inc)
        if not inc["unit"] and inc["status"] != "closed":
            u = nearest_free(inc)
            out["suggested_unit"] = u["id"] if u else None
        return out

    # ------------------------------------------------------------------ app
    @contextlib.asynccontextmanager
    async def lifespan(_app):
        task = twin_task = None
        if background:
            twin_task = asyncio.create_task(twin.run())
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
        for t in (task, twin_task):
            if t:
                t.cancel()

    app = FastAPI(title="Crash unit dashboard (demo)", lifespan=lifespan)
    app.state.tick = tick
    app.state.units = units
    twin = twin_mod.attach(app, twin_world)

    @app.post("/api/incidents")
    async def post_incident(payload: dict):
        for k in ("event_id", "severity", "vehicle_type"):
            if k not in payload:
                raise HTTPException(400, f"missing {k}")
        return view(upsert(payload, "http"))

    @app.post("/api/sms")
    async def post_sms(request: Request):
        body = (await request.body()).decode("utf-8", "replace")
        if body.lstrip().startswith("{"):
            body = (await request.json()).get("text", "")
        try:
            data = decode_sms(body)
        except (ValueError, KeyError) as e:
            raise HTTPException(400, f"bad SMS: {e}") from e
        data["ts_utc"] = dt.datetime.fromtimestamp(data["epoch"], dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        data["trigger"] = "manual" if "manual_sos" in data["flags"] else "auto"
        data["rollover"] = "rollover" in data["flags"]
        return view(upsert(data, "sms"))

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
        if inc["status"] == "closed":
            raise HTTPException(409, "incident is closed")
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
                "ambulance_bases": routing.AMBULANCE_BASES, "statuses": STATUSES}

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
