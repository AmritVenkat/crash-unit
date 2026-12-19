"""Crash alert dashboard (FastAPI). No driver app.

Run:  uvicorn dashboard.app:app --port 8000      (from the repo root)
  /admin       control-room admin view: every incident, every field, unit assignment, full live log
  /            dispatcher view (map first)
  /ambulance   read-only ambulance crew view
  /api/stream  Server-Sent Events: one message per log entry, pushed the moment it happens
Incidents, the log and the demo fleet are held in memory (demo). Restarting the server clears them.
Every log entry is also printed to the server terminal.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import os
import pathlib
import sys
from typing import Callable

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT / "sim") not in sys.path:
    sys.path.insert(0, str(ROOT / "sim"))

from crashsense.sms import decode_sms  # noqa: E402

from . import routing  # noqa: E402
from .hospitals import haversine_km, load_hospitals  # noqa: E402
from .rules import recommend  # noqa: E402

STATIC = pathlib.Path(__file__).resolve().parent / "static"
DEFAULT_CSV = ROOT / "data" / "hospitals.csv"

# Incident workflow. Statuses after "new" are entered by the dispatcher by hand: there is no crew app
# or ambulance GPS in this demo.
STATUSES = ["new", "acknowledged", "dispatched", "on_scene", "transporting", "at_hospital", "closed"]
UNIT_STATE = {"dispatched": "en route", "on_scene": "on scene", "transporting": "transporting",
              "at_hospital": "at hospital"}

_COLOURS = {"alert": "\033[91m", "merge": "\033[95m", "duplicate": "\033[90m", "suggest": "\033[96m",
            "route": "\033[94m", "assign": "\033[93m", "status": "\033[92m", "callback": "\033[93m",
            "note": "\033[97m", "reset": "\033[90m"}


def _now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _demo_fleet():
    # ASSUMPTION: one demo ambulance per demo base. NOT a real 108 fleet.
    return [{"id": f"AMB-{i + 1:02d}", "base": b["name"], "lat": b["lat"], "lon": b["lon"],
             "status": "available", "incident": None} for i, b in enumerate(routing.AMBULANCE_BASES)]


def _fmt_num(v, unit):
    return "?" if v is None else f"{v:g} {unit}"


def create_app(hospitals_csv=DEFAULT_CSV, router: Callable = routing.route, echo: bool | None = None) -> FastAPI:
    app = FastAPI(title="Crash unit dashboard (demo)")
    hospitals = load_hospitals(hospitals_csv)
    incidents: dict[str, dict] = {}
    log: list[dict] = []
    units = _demo_fleet()
    subscribers: set[asyncio.Queue] = set()
    if echo is None:
        echo = os.environ.get("CS_LOG_QUIET") != "1" and "pytest" not in sys.modules

    def emit(kind: str, text: str, eid: str | None = None) -> dict:
        entry = {"seq": len(log) + 1, "at": _now(), "kind": kind, "event_id": eid, "text": text}
        log.append(entry)
        if eid in incidents:
            incidents[eid]["timeline"].append(entry)
        if echo:
            c = _COLOURS.get(kind, "")
            print(f"{c}[{entry['at'][11:19]}] {kind.upper():9} {eid or '-':8}  {text}\033[0m", flush=True)
        for q in list(subscribers):
            q.put_nowait(entry)
        return entry

    def unit_by_id(uid):
        return next((u for u in units if u["id"] == uid), None)

    def suggest_unit(inc):
        free = [u for u in units if u["status"] == "available"]
        if not free or inc.get("lat") is None:
            return None
        return min(free, key=lambda u: haversine_km(inc["lat"], inc["lon"], u["lat"], u["lon"]))["id"]

    def describe(inc):
        where = "location unknown" if inc.get("lat") is None else f"{inc['lat']:.5f}, {inc['lon']:.5f}"
        return (f"{inc.get('severity')} {inc.get('vehicle_type')} at {where}; "
                f"dV {_fmt_num(inc.get('delta_v_kmh'), 'km/h')}, peak {_fmt_num(inc.get('peak_g'), 'g')}, "
                f"flags: {', '.join(inc.get('flags') or []) or 'none'}")

    def upsert(data: dict, channel: str) -> dict:
        eid = data["event_id"]
        inc = incidents.get(eid)
        is_new = inc is None
        if is_new:
            inc = {"channels": [], "received": [], "callbacks": [], "status": "new", "timeline": [],
                   "unit": None, "first_seen": _now()}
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
        elif full:
            emit("merge", f"Same event also arrived via {label}: merged, full JSON values replace the SMS ones", eid)
        else:
            emit("merge", f"Same event also arrived via {label}: merged, kept the full JSON values", eid)

        if not had_full or full:
            inc["recommendation"] = recommend(inc, hospitals)
            rec = inc["recommendation"]
            h = rec["hospital"]
            dest = f"{h['name']} ({h['straight_km']} km straight-line)" if h else "no hospital (see notes)"
            emit("suggest", f"Suggested destination: {dest}; resources: {', '.join(rec['resources']) or 'standard'}"
                 + (f"; notes: {'; '.join(rec['notes'])}" if rec["notes"] else ""), eid)
            inc["route"] = None
            if inc.get("lat") is not None and inc.get("lon") is not None:
                base = routing.nearest_base(inc["lat"], inc["lon"])
                pts = [(base["lat"], base["lon"]), (inc["lat"], inc["lon"])]
                if h:
                    pts.append((h["lat"], h["lon"]))
                inc["route"] = router(pts)
                inc["route"]["base"] = base
                r = inc["route"]
                eta = f", about {r['duration_min']:g} min" if r.get("duration_min") else ""
                src = "OSRM road route" if r["source"] == "osrm" else "straight line (routing unavailable)"
                emit("route", f"Route estimate from {base['name']}: {r['distance_km']:g} km{eta}, {src}", eid)
            if inc["unit"] is None:
                inc["suggested_unit"] = suggest_unit(inc)
        return inc

    def need(eid):
        if eid not in incidents:
            raise HTTPException(404, "unknown incident")
        return incidents[eid]

    @app.post("/api/incidents")
    async def post_incident(payload: dict):
        for k in ("event_id", "severity", "vehicle_type"):
            if k not in payload:
                raise HTTPException(400, f"missing {k}")
        return upsert(payload, "http")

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
        return upsert(data, "sms")

    def fresh_suggestion(inc):  # the nearest free unit changes as units are dispatched and released
        if inc["unit"] is None and inc["status"] != "closed":
            inc["suggested_unit"] = suggest_unit(inc)
        return inc

    @app.get("/api/incidents")
    async def list_incidents():
        return sorted((fresh_suggestion(i) for i in incidents.values()), key=lambda i: i.get("epoch", 0), reverse=True)

    @app.get("/api/incidents/{eid}")
    async def get_incident(eid: str):
        return fresh_suggestion(need(eid))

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
        unit = unit_by_id(body.get("unit_id"))
        if unit is None:
            raise HTTPException(400, "unknown unit")
        if inc["status"] == "closed":
            raise HTTPException(409, "incident is closed")
        if unit["status"] != "available" and unit["incident"] != eid:
            raise HTTPException(409, f"{unit['id']} is busy on {unit['incident']}")
        if inc["unit"] and inc["unit"] != unit["id"]:  # re-assignment frees the previous unit
            old = unit_by_id(inc["unit"])
            old.update(status="available", incident=None)
            emit("assign", f"{old['id']} released (re-assigned)", eid)
        unit.update(status="en route", incident=eid)
        inc["unit"] = unit["id"]
        inc["status"] = "dispatched"
        inc.pop("suggested_unit", None)
        dist = "" if inc.get("lat") is None else \
            f", {haversine_km(unit['lat'], unit['lon'], inc['lat'], inc['lon']):.1f} km straight-line to the crash"
        emit("assign", f"{unit['id']} ({unit['base']}) dispatched{dist}", eid)
        return inc

    @app.post("/api/incidents/{eid}/status")
    async def set_status(eid: str, body: dict = Body(...)):
        inc = need(eid)
        status = body.get("status")
        if status not in STATUSES or status == "new":
            raise HTTPException(400, f"status must be one of {STATUSES[1:]}")
        if status in ("on_scene", "transporting", "at_hospital") and not inc["unit"]:
            raise HTTPException(409, "assign a unit first")
        old = inc["status"]
        inc["status"] = status
        unit = unit_by_id(inc["unit"]) if inc["unit"] else None
        if unit and status in UNIT_STATE:
            unit["status"] = UNIT_STATE[status]
        note = (body.get("note") or "").strip()
        emit("status", f"Status {old} -> {status}" + (f" ({unit['id']})" if unit else "")
             + (f": {note}" if note else ""), eid)
        if status == "closed" and unit:
            unit.update(status="available", incident=None)
            emit("assign", f"{unit['id']} back to available", eid)
        return inc

    @app.post("/api/incidents/{eid}/note")
    async def add_note(eid: str, body: dict = Body(...)):
        need(eid)
        text = (body.get("text") or "").strip()
        if not text:
            raise HTTPException(400, "empty note")
        return emit("note", text[:500], eid)

    @app.get("/api/units")
    async def list_units():
        return units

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
                while not await request.is_disconnected():
                    try:
                        entry = await asyncio.wait_for(q.get(), 10)
                        yield f"data: {json.dumps(entry)}\n\n"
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
        units[:] = _demo_fleet()
        emit("reset", "Demo reset: incidents, log and fleet cleared")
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

    @app.get("/admin")
    async def admin():
        return FileResponse(STATIC / "admin.html")

    @app.get("/ambulance")
    async def ambulance():
        return FileResponse(STATIC / "ambulance.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


app = create_app()
