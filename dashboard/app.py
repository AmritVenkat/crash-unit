"""Dispatcher + ambulance dashboard (FastAPI). No driver app.

Run:  uvicorn dashboard.app:app --port 8000      (from the repo root)
  /            dispatcher view
  /ambulance   read-only ambulance crew view
Incidents are held in memory (demo). Restarting the server clears them.
"""
from __future__ import annotations

import datetime as dt
import pathlib
import sys
from typing import Callable

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT / "sim") not in sys.path:
    sys.path.insert(0, str(ROOT / "sim"))

from crashsense.sms import decode_sms  # noqa: E402

from . import routing  # noqa: E402
from .hospitals import load_hospitals  # noqa: E402
from .rules import recommend  # noqa: E402

STATIC = pathlib.Path(__file__).resolve().parent / "static"
DEFAULT_CSV = ROOT / "data" / "hospitals.csv"


def _now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def create_app(hospitals_csv=DEFAULT_CSV, router: Callable = routing.route) -> FastAPI:
    app = FastAPI(title="Crash unit dispatcher dashboard (demo)")
    hospitals = load_hospitals(hospitals_csv)
    incidents: dict[str, dict] = {}

    def upsert(data: dict, channel: str) -> dict:
        eid = data["event_id"]
        inc = incidents.get(eid)
        if inc is None:
            inc = {"channels": [], "received": [], "callbacks": [], "status": "new"}
            incidents[eid] = inc
        full = channel == "http"
        had_full = "http" in inc["channels"]
        if full or not had_full:  # the JSON payload wins over the integer-rounded SMS fields
            for k, v in data.items():
                if k != "channel":
                    inc[k] = v
        if channel not in inc["channels"]:
            inc["channels"].append(channel)
        inc["received"].append({"channel": channel, "at": _now()})
        if not had_full or full:
            inc["recommendation"] = recommend(inc, hospitals)
            inc["route"] = None
            if inc.get("lat") is not None and inc.get("lon") is not None:
                base = routing.nearest_base(inc["lat"], inc["lon"])
                pts = [(base["lat"], base["lon"]), (inc["lat"], inc["lon"])]
                h = inc["recommendation"]["hospital"]
                if h:
                    pts.append((h["lat"], h["lon"]))
                inc["route"] = router(pts)
                inc["route"]["base"] = base
        return inc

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

    @app.get("/api/incidents")
    async def list_incidents():
        return sorted(incidents.values(), key=lambda i: i.get("epoch", 0), reverse=True)

    @app.get("/api/incidents/{eid}")
    async def get_incident(eid: str):
        if eid not in incidents:
            raise HTTPException(404, "unknown incident")
        return incidents[eid]

    @app.post("/api/incidents/{eid}/callback")
    async def callback(eid: str):
        if eid not in incidents:
            raise HTTPException(404, "unknown incident")
        entry = {"at": _now(), "note": "SIMULATED: call-back requested (no telephony connected in this demo)"}
        incidents[eid]["callbacks"].append(entry)
        incidents[eid]["status"] = "call-back requested"
        return entry

    @app.delete("/api/incidents")
    async def clear():
        """Demo reset."""
        incidents.clear()
        return {"cleared": True}

    @app.get("/api/hospitals")
    async def list_hospitals():
        return [h.to_dict() for h in hospitals]

    @app.get("/api/meta")
    async def meta():
        return {"hospital_count": len(hospitals),
                "hospital_source": hospitals[0].source if hospitals else None,
                "hospital_retrieved_on": hospitals[0].retrieved_on if hospitals else None,
                "ambulance_bases": routing.AMBULANCE_BASES}

    @app.get("/")
    async def dispatcher():
        return FileResponse(STATIC / "dispatcher.html")

    @app.get("/ambulance")
    async def ambulance():
        return FileResponse(STATIC / "ambulance.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


app = create_app()
