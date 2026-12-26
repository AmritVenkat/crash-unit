"""Three more views of the same incidents: hospital pre-alert, bystander QR page, road-hazard map.

  /hospital/<id>?hk=<key>   emergency department screen: who is coming, how hurt, mechanism, ETA. No names.
  /b/<device_id>            what the QR sticker on the vehicle opens: call 112/108, share the scene location,
                            first aid. Public on purpose: a stranger at a crash must not need an account.
  /qr/<device_id>           printable sticker with that QR code (operators)
  /hazards                  potholes, unmarked speed breakers and harsh-braking spots pooled from the fleet;
                            /api/hazards.geojson for the city's road department
"""
from __future__ import annotations

import collections
import io
import pathlib
import time
import zlib

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response

STATIC = pathlib.Path(__file__).resolve().parent / "static"
RATE = {"ip": (4, 60.0), "device": (12, 600.0)}     # bystander reports: at most n per window


class _Limiter:
    def __init__(self):
        self.hits: dict[str, collections.deque] = {}

    def ok(self, key: str, n: int, window: float, now: float) -> bool:
        q = self.hits.setdefault(key, collections.deque())
        while q and now - q[0] > window:
            q.popleft()
        if len(q) >= n:
            return False
        q.append(now)
        return True


def attach(app: FastAPI, world, public_url: str) -> None:
    limiter = _Limiter()

    # ------------------------------------------------------------------ hazards
    @app.get("/api/hazards")
    async def hazards(city: str | None = None, kinds: str | None = None, since_min: float = 60.0):
        ks = tuple(k for k in (kinds or "pothole,speed_breaker,hard_braking").split(",") if k)
        cells = world.hazards.cells(world.clock(), city or None, ks, since_min * 60)
        centers = {c: [float(g.lat.mean()), float(g.lon.mean())] for c, g in world.grids.items()}
        return {"cells": cells, "cities": list(world.grids), "centers": centers, "since_min": since_min,
                "totals": {k: sum(c["kinds"].get(k, 0) for c in cells) for k in ks},
                "note": "SIMULATED fleet reports. A real unit sends the same record from its own classifier."}

    @app.get("/api/hazards.geojson")
    async def hazards_geojson(city: str | None = None, since_min: float = 1440.0):
        cells = world.hazards.cells(world.clock(), city or None, since_s=since_min * 60)
        feats = [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [c["lon"], c["lat"]]},
                  "properties": {k: v for k, v in c.items() if k not in ("lat", "lon")}} for c in cells]
        return JSONResponse({"type": "FeatureCollection", "features": feats,
                             "properties": {"source": "CrashGuard fleet (SIMULATED)", "since_min": since_min}},
                            media_type="application/geo+json")

    @app.get("/hazards")
    async def hazards_page():
        return FileResponse(STATIC / "pages" / "hazards.html")

    # ------------------------------------------------------------------ hospital pre-alert
    @app.get("/api/hospitals/twin")
    async def twin_hospitals(request: Request):
        pol = request.app.state.policy
        return [{"id": h["id"], "name": h["name"], "city": h["city"], "trauma_label": h["trauma_label"],
                 "link": f"/hospital/{h['id']}" + ("" if pol.open else f"?hk={pol.hospital_key(h['id'])}")}
                for hs in world.hospitals.values() for h in hs]

    @app.get("/api/hospital/{hid}/inbound")
    async def inbound(hid: str):
        out = world.hospital_inbound(hid)
        if out is None:
            raise HTTPException(404, "unknown hospital")
        return out

    @app.get("/hospital")
    async def hospital_picker():
        return FileResponse(STATIC / "pages" / "hospital.html")

    @app.get("/hospital/{hid}")
    async def hospital_page(hid: str):
        return FileResponse(STATIC / "pages" / "hospital.html")

    # ------------------------------------------------------------------ bystander
    @app.get("/b/{dev}")
    async def bystander_page(dev: str):
        return FileResponse(STATIC / "pages" / "bystander.html",
                            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})

    @app.post("/api/bystander/{dev}")
    async def bystander_report(dev: str, request: Request, body: dict = Body(...)):
        now = time.time()
        ip = request.client.host if request.client else "?"
        if not (limiter.ok("ip:" + ip, *RATE["ip"], now) and limiter.ok("dev:" + dev, *RATE["device"], now)):
            raise HTTPException(429, "Too many reports from here. Call 112 if someone needs help.")
        try:
            lat, lon = float(body["lat"]), float(body["lon"])
        except (KeyError, TypeError, ValueError) as e:
            raise HTTPException(400, "lat and lon are needed") from e
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise HTTPException(400, "lat/lon out of range")
        acc = body.get("accuracy")
        acc = float(acc) if isinstance(acc, (int, float)) else None
        dev = dev[:40]
        # 1) a crash unit in the twin (virtual board or ESP32) with an open incident and no location
        inc = world.bystander_location(dev, lat, lon, acc)
        if inc is not None:
            sent = bool(inc.get("ambulance_id"))
            return {"result": "attached", "incident": inc["id"], "dispatched": sent,
                    "message": "Thank you. Your location was added to the alert from this vehicle."
                    + (" An ambulance is on the way." if sent else " The control room has it.")}
        # 2) an alert-path incident (HTTP/SMS) for this device, or a new report
        res = request.app.state.bystander(dev, lat, lon, acc)
        return res

    # ------------------------------------------------------------------ QR sticker
    @app.get("/qr/{dev}.svg")
    async def qr_svg(dev: str):
        return qr_response(f"{public_url}/b/{dev}")

    @app.get("/qr/{dev}")
    async def qr_page(dev: str):
        return FileResponse(STATIC / "pages" / "sticker.html")


def qr_response(text: str) -> Response:
    import segno
    buf = io.BytesIO()
    segno.make(text, error="q").save(buf, kind="svg", scale=8, border=2, dark="#111", xmldecl=False, svgns=True)
    return Response(buf.getvalue(), media_type="image/svg+xml", headers={"Cache-Control": "no-store"})


def bystander_event_id(dev: str, now: float) -> str:
    """One id per device per 10 minutes, so several bystanders merge into one incident."""
    return f"{zlib.crc32(f'bystander:{dev}:{int(now // 600)}'.encode()):08x}"
