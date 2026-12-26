"""Digital-twin endpoints, mounted on the dashboard app.

  WS   /ws                     live events: hello (initial state), then incident_created | incident_updated |
                               ambulance_moved | unit_status | hospital_updated. No polling, no full re-sends.
                               Client may send {"type":"watch","units":[ids]} (full sensor state for those units)
                               or {"type":"telemetry", ...} (an ESP32 can stream over the WebSocket too).
  POST /api/telemetry          ESP32 telemetry (LIVE HARDWARE): IMU samples, buttons, LED/buzzer, events
  POST /api/simulate/crash     one simulated crash now ({city?, unit_id?, kind?})
  GET  /api/metrics            ML metrics (data/ml/metrics.json) + live operations metrics
  GET  /api/units              every crash unit with all sensor groups and source badges, plus ambulances
  POST /api/twin/incidents/{id}/false_alarm   dispatcher closes an open incident as a false alarm
  POST /api/twin/incidents/{id}/assign        dispatcher override: {ambulance_id?, hospital_id?}
  /admin  digital-twin control room          /unit  user (in-vehicle) view
"""
from __future__ import annotations

import asyncio
import json
import pathlib
import sys

from fastapi import Body, FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT / "sim") not in sys.path:
    sys.path.insert(0, str(ROOT / "sim"))

from ml.imu_synth import CLASSES  # noqa: E402
from ml.model import Scorer  # noqa: E402
from twin.geo import CITIES  # noqa: E402
from twin.world import TICK_S, World  # noqa: E402

STATIC = pathlib.Path(__file__).resolve().parent / "static"
METRICS = ROOT / "data" / "ml" / "metrics.json"
MAX_QUEUE = 3000

_scorer: Scorer | None = None


def shared_scorer() -> Scorer:
    global _scorer
    if _scorer is None:
        _scorer = Scorer()
    return _scorer


class Twin:
    def __init__(self, world: World, notifier=None):
        self.world = world
        self.notifier = notifier
        self.clients: dict[WebSocket, dict] = {}
        self.requested: set[str] = set()     # crashes a person started: only these ring phones with the app
        world.on(self._fanout)
        if notifier is not None:
            world.on(self._family)

    def _family(self, ev: dict):
        """Family push when an alert leaves the cancel window; CANCELLED if the dispatcher later marks it false."""
        if ev.get("type") != "incident_updated":
            return
        status = (ev.get("changes") or {}).get("status")
        if status not in ("alert", "false_alarm"):
            return
        inc = self.world.incidents.get(ev["id"])
        if inc is None:
            return
        if status == "alert":
            self.notifier.alert({"event_id": inc["id"], "vehicle_id": inc["unit_id"],
                                 "severity": inc["severity_class"], "lat": inc["location"]["lat"],
                                 "lon": inc["location"]["lon"], "gps_fix": inc.get("gps_fix"),
                                 "vehicle_label": f"{inc['unit_id']} in {inc['city']}"})
            if inc["id"] in self.requested:
                self.notifier.app_alert(inc["id"], inc["severity_class"], simulated=True)
        else:
            self.notifier.cancelled(inc["id"], inc["unit_id"])
            self.notifier.app_cancelled(inc["id"])

    def _fanout(self, ev: dict):
        full_id = ev.get("id") if ev.get("type") == "unit_status" and "full" in ev else None
        hw = full_id is not None and ev["full"]["kind"] == "hardware"
        for ws, c in list(self.clients.items()):
            if full_id is not None and not hw and full_id not in c["watch"]:
                continue
            if c["q"].qsize() > MAX_QUEUE:      # a stuck client: drop it, it reconnects and gets a fresh hello
                c["dead"] = True
                continue
            c["q"].put_nowait(ev)

    async def run(self):
        while True:
            await asyncio.sleep(TICK_S)
            try:
                self.world.tick()
                self._push_watched()
            except Exception as e:  # noqa: BLE001 - never let the twin loop die
                print(f"twin tick error: {e!r}", flush=True)

    def _push_watched(self):
        """Stream the full sensor state of every watched unit once per tick, so the pages can draw
        live gauges and sparklines (the world itself only emits a full snapshot when something changes)."""
        snaps = {}
        for c in self.clients.values():
            if c["dead"] or c["q"].qsize() > MAX_QUEUE:
                continue
            for uid in c["watch"]:
                u = self.world.units.get(uid)
                if u is None:
                    continue
                if uid not in snaps:
                    snaps[uid] = {"type": "unit_status", "id": uid, "full": u.snapshot()}
                c["q"].put_nowait(snaps[uid])


def attach(app: FastAPI, world: World | None = None, notifier=None) -> Twin:
    twin = Twin(world or World(scorer=shared_scorer()), notifier)
    w = twin.world

    @app.websocket("/ws")
    async def ws(websocket: WebSocket):
        await websocket.accept()
        c = {"q": asyncio.Queue(), "watch": set(), "dead": False}
        twin.clients[websocket] = c
        await websocket.send_json(w.hello())

        async def reader():
            while True:
                msg = await websocket.receive_json()
                t = msg.get("type") if isinstance(msg, dict) else None
                if t == "watch":
                    c["watch"] = {str(x) for x in (msg.get("units") or [])[:12]}
                    for uid in c["watch"]:
                        u = w.units.get(uid)
                        if u:
                            c["q"].put_nowait({"type": "unit_status", "id": uid, "full": u.snapshot()})
                elif t == "telemetry":
                    c["q"].put_nowait({"type": "telemetry_ack", **w.telemetry(msg)})
                elif t == "ping":
                    c["q"].put_nowait({"type": "pong"})

        async def sender():
            while not c["dead"]:
                ev = await c["q"].get()
                await websocket.send_text(json.dumps(ev, separators=(",", ":")))

        tasks = [asyncio.create_task(reader()), asyncio.create_task(sender())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            for t in tasks:
                t.cancel()
            twin.clients.pop(websocket, None)

    @app.post("/api/telemetry")
    async def telemetry(body: dict = Body(...)):
        if not isinstance(body, dict):
            raise HTTPException(400, "JSON object expected")
        return w.telemetry(body)

    @app.post("/api/simulate/crash")
    async def simulate_crash(body: dict | None = Body(None)):
        body = body or {}
        city, unit_id, kind = body.get("city"), body.get("unit_id"), body.get("kind")
        if city and city not in CITIES:
            raise HTTPException(400, f"city must be one of {list(CITIES)}")
        if kind and kind not in CLASSES:
            raise HTTPException(400, f"kind must be one of {CLASSES}")
        inc = w.simulate_crash(city, unit_id, kind)
        if inc is None:
            raise HTTPException(409, "no free vehicle for that request")
        twin.requested.add(inc["id"])
        return w.inc_public(inc)

    @app.get("/api/metrics")
    async def metrics():
        ml = json.loads(METRICS.read_text()) if METRICS.exists() else \
            {"available": False, "how": "run: .venv/Scripts/python sim/ml/train.py"}
        return {"ml": ml, "live": w.live_metrics(), "model_in_use": w.scorer.kind}

    @app.get("/api/units")
    async def units():
        return {"data_mode": w.data_mode(), "units": [u.snapshot() for u in w.units.values()],
                "ambulances": [w.amb_public(a) for a in w.ambulances.values()]}

    @app.get("/api/units/{uid}")
    async def unit(uid: str):
        u = w.units.get(uid)
        if u is None:
            raise HTTPException(404, "unknown unit")
        return u.snapshot()

    @app.get("/api/twin/incidents")
    async def twin_incidents():
        return [w.inc_public(i, with_imu=False) for i in reversed(w.incidents.values())]

    @app.get("/api/twin/incidents/{iid}")
    async def twin_incident(iid: str):
        inc = w.incidents.get(iid)
        if inc is None:
            raise HTTPException(404, "unknown incident")
        return w.inc_public(inc)

    @app.post("/api/twin/incidents/{iid}/cancel")
    async def twin_cancel(iid: str, body: dict | None = Body(None)):
        by = ((body or {}).get("by") or "operator").strip()[:40]
        if not w.cancel(iid, f"{by} (screen button, SIMULATED)"):
            raise HTTPException(409, "not in the cancel window")
        return w.inc_public(w.incidents[iid], with_imu=False)

    @app.post("/api/twin/incidents/{iid}/false_alarm")
    async def twin_false_alarm(iid: str, body: dict | None = Body(None)):
        by = ((body or {}).get("by") or "dispatcher").strip()[:40]
        if iid not in w.incidents:
            raise HTTPException(404, "unknown incident")
        if not w.false_alarm(iid, by):
            raise HTTPException(409, "incident is already closed")
        return w.inc_public(w.incidents[iid], with_imu=False)

    @app.post("/api/twin/incidents/{iid}/assign")
    async def twin_assign(iid: str, body: dict = Body(...)):
        by = (body.get("by") or "dispatcher").strip()[:40]
        why = w.reassign(iid, by, body.get("ambulance_id") or None, body.get("hospital_id") or None)
        if why == "unknown incident":
            raise HTTPException(404, why)
        if why:
            raise HTTPException(409, why)
        return w.inc_public(w.incidents[iid], with_imu=False)

    @app.post("/api/twin/units/{uid}/cancel")
    async def twin_unit_cancel(uid: str):
        u = w.units.get(uid)
        if u is None:
            raise HTTPException(404, "unknown unit")
        if not w.cancel_unit(u, "occupant (screen CANCEL button, SIMULATED)"):
            raise HTTPException(409, "nothing to cancel")
        return {"ok": True}

    @app.post("/api/twin/units/{uid}/sos")
    async def twin_unit_sos(uid: str):
        if uid not in w.units:
            raise HTTPException(404, "unknown unit")
        inc = w.sos(uid)
        if inc is None:
            raise HTTPException(409, "unit already has an incident")
        return w.inc_public(inc, with_imu=False)

    @app.get("/api/twin/settings")
    async def twin_settings():
        return w.settings

    @app.post("/api/twin/settings")
    async def twin_set(body: dict = Body(...)):
        if "crash_interval_s" in body:
            w.set_interval(float(body["crash_interval_s"]))
        if "paused" in body:
            w.set_paused(bool(body["paused"]))
        twin._fanout({"type": "settings", "settings": w.settings})
        return w.settings

    @app.get("/admin")
    async def admin():
        return FileResponse(STATIC / "twin" / "admin.html")

    @app.get("/unit")
    async def unit_page():
        return FileResponse(STATIC / "twin" / "unit.html")

    app.state.twin = twin
    return twin
