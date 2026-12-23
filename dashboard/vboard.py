"""Virtual boards inside the dashboard: SIMULATED ESP32s that stream the real telemetry protocol.

  GET  /api/vboard/scenarios           the scenario library (sim/vboard/scenarios.py)
  GET  /api/vboard/boards              running and recently finished boards
  POST /api/vboard/launch              {scenario, hw?, city?, seed?, mount?} -> start one board (max MAX_RUNNING)
  POST /api/vboard/{id}/cancel         press CANCEL on that board
  POST /api/vboard/{id}/sos            hold SOS on that board
  POST /api/vboard/{id}/stop           switch the board off
  GET  /api/vboard/auto  POST {enabled, concurrent 1-3, hw?}   keep N random scenarios running
  WS   /ws/vboard                      every telemetry packet of every board, as the board sends it
  /lab                                 the bench page: launch scenarios, watch boards live

Each board runs in real time. Its packets go through the same handlers as the HTTP routes:
telemetry -> twin world (/admin, /unit), alert JSON -> /api/incidents logic, SMS -> /api/sms logic (/control).
"""
from __future__ import annotations

import asyncio
import collections
import itertools
import json
import pathlib
import sys
import time

import numpy as np
from fastapi import Body, FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT / "sim") not in sys.path:
    sys.path.insert(0, str(ROOT / "sim"))

from twin.geo import CITIES  # noqa: E402
from vboard.board import TICK_S, VirtualBoard  # noqa: E402
from vboard.scenarios import SCENARIOS  # noqa: E402

MAX_RUNNING = 3
LINGER_S = 25.0            # keep a finished board listed (and its unit on the map) this long
HW_PRESETS = ["starter", "tethered", "standalone", "pro"]
MAX_WS_QUEUE = 400


class Manager:
    def __init__(self, app: FastAPI, world):
        self.app, self.world = app, world
        self.boards: dict[str, dict] = collections.OrderedDict()
        self.auto = {"enabled": False, "concurrent": 2, "hw": "starter"}
        self.clients: dict[WebSocket, asyncio.Queue] = {}
        self._ids = itertools.count(1)
        self.rng = np.random.default_rng()
        world.vboard_press = self.press

    def press(self, bid: str, button: str) -> bool:
        """Button press coming from the twin's pages, delivered to the board itself."""
        rec = self.boards.get(bid)
        if rec is None or rec["status"] != "running":
            return False
        b: VirtualBoard = rec["board"]
        if button == "cancel":
            if b.det.state != "CANCEL_WINDOW":
                return False
            b.press_cancel()
        else:
            b.press_sos()
        # the board reports CANCELLED / ALERT in its next telemetry packet (within 0.1 s)
        return True

    # ------------------------------------------------------------------ boards
    def running(self) -> list[dict]:
        return [b for b in self.boards.values() if b["status"] == "running"]

    def launch(self, scenario: str, hw: str = "starter", city: str | None = None, seed: int | None = None,
               mount: str = "aligned", by: str = "operator") -> dict:
        if scenario not in SCENARIOS:
            raise ValueError(f"unknown scenario {scenario!r}")
        if hw not in HW_PRESETS:
            raise ValueError(f"hw must be one of {HW_PRESETS}")
        if len(self.running()) >= MAX_RUNNING:
            raise OverflowError(f"{MAX_RUNNING} boards already running")
        city = city if city in CITIES else "Chennai"
        lat0, lat1, lon0, lon1 = CITIES[city]["box"]
        start = (float(self.rng.uniform(lat0 + 0.02, lat1 - 0.02)), float(self.rng.uniform(lon0 + 0.01, lon1 - 0.03)))
        seed = int(self.rng.integers(0, 1_000_000)) if seed is None else int(seed)
        bid = f"VB-{next(self._ids):03d}"
        board = VirtualBoard(scenario, hw, seed=seed, device_id=bid, mount=mount, start=start, city=city)
        rec = {"id": bid, "scenario": scenario, "title": SCENARIOS[scenario].title, "hw": hw, "city": city,
               "seed": seed, "by": by, "status": "running", "started": time.time(), "ended": None,
               "board": board, "last": None}
        self.boards[bid] = rec
        return self.public(rec)

    def public(self, rec: dict) -> dict:
        b: VirtualBoard = rec["board"]
        o = b.out
        return {k: v for k, v in rec.items() if k not in ("board", "last")} | {
            "t": round(b.t, 1), "duration_s": round(b.plan.duration_s, 1), "state": b.det.state,
            "expected": o.expected, "result": o.result, "severity": o.severity, "flags": o.flags,
            "delivered_t": o.delivered_t, "channel": o.channel, "passed": o.passed if rec["status"] != "running" else None,
            "alive": b.alive, "faults": sorted(b._active), "hw_detail": b.hw.as_dict(), "mount_deg": b.ride.mount_deg,
            "events_planned": [{"t": round(t, 1), "event": e} for t, e, _ in b.plan.events][:40]}

    def get(self, bid: str) -> dict:
        rec = self.boards.get(bid)
        if rec is None:
            raise KeyError(bid)
        return rec

    def stop(self, bid: str, why: str = "stopped by operator"):
        rec = self.get(bid)
        if rec["status"] == "running":
            rec["status"], rec["ended"] = "stopped", time.time()
            rec["board"].out.notes.append(why)

    # ------------------------------------------------------------------ delivery
    def _deliver(self, rec: dict, packets: list[tuple[str, dict]]):
        for path, body in packets:
            try:
                if path == "/api/telemetry":
                    ack = self.world.telemetry(body)
                    rec["last"] = body
                    self._broadcast({"type": "vboard_packet", "board": rec["id"], "packet": body, "ack": ack})
                elif path == "/api/incidents":
                    self.app.state.ingest(body)
                elif path == "/api/sms":
                    self.app.state.ingest_sms(body["text"])
            except Exception as e:  # noqa: BLE001 - one bad packet must not stop the other boards
                print(f"vboard {rec['id']} delivery error on {path}: {e!r}", flush=True)

    def _broadcast(self, ev: dict):
        if not self.clients:
            return
        msg = json.dumps(ev, separators=(",", ":"), default=str)
        for ws, q in list(self.clients.items()):
            if q.qsize() < MAX_WS_QUEUE:
                q.put_nowait(msg)

    def tick(self):
        now = time.time()
        for rec in list(self.boards.values()):
            b: VirtualBoard = rec["board"]
            if rec["status"] == "running":
                self._deliver(rec, b.step(TICK_S))
                finished = (b.t >= b.plan.duration_s and not b.outbox.pending) or not b.alive \
                    or b.t >= b.plan.duration_s + 120
                if finished:
                    if b.out.result == "pre_alert":
                        b.out.result = "stuck_pre_alert"
                    rec["status"], rec["ended"] = ("finished" if b.alive else "dead"), now
                    self._broadcast({"type": "vboard_done", "board": self.public(rec)})
            elif rec["ended"] and now - rec["ended"] > LINGER_S:
                self.boards.pop(rec["id"], None)
                u = self.world.units.get(rec["id"])
                if u is not None and not u.incident_id:
                    self.world.units.pop(rec["id"], None)
        if self.auto["enabled"]:
            while len(self.running()) < min(MAX_RUNNING, self.auto["concurrent"]):
                pool = [s for s in SCENARIOS if "long" not in SCENARIOS[s].tags]
                sid = str(self.rng.choice(pool))
                city = str(self.rng.choice(list(CITIES)))
                self.launch(sid, self.auto["hw"], city, by="auto")

    async def run(self):
        while True:
            t0 = time.perf_counter()
            try:
                self.tick()
            except Exception as e:  # noqa: BLE001 - never let the loop die
                print(f"vboard tick error: {e!r}", flush=True)
            await asyncio.sleep(max(0.0, TICK_S - (time.perf_counter() - t0)))


def attach(app: FastAPI, world) -> Manager:
    m = Manager(app, world)

    @app.get("/api/vboard/scenarios")
    async def scenarios():
        return {"scenarios": [s.public() for s in SCENARIOS.values()], "hw_presets": HW_PRESETS,
                "cities": list(CITIES), "max_running": MAX_RUNNING}

    @app.get("/api/vboard/boards")
    async def boards():
        return {"boards": [m.public(r) for r in m.boards.values()], "auto": m.auto}

    @app.post("/api/vboard/launch")
    async def launch(body: dict = Body(...)):
        try:
            return m.launch(str(body.get("scenario")), str(body.get("hw") or "starter"), body.get("city"),
                            body.get("seed"), str(body.get("mount") or "aligned"))
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        except OverflowError as e:
            raise HTTPException(409, str(e)) from e

    def _rec(bid):
        try:
            return m.get(bid)
        except KeyError as e:
            raise HTTPException(404, "unknown board") from e

    @app.post("/api/vboard/{bid}/cancel")
    async def cancel(bid: str):
        rec = _rec(bid)
        rec["board"].press_cancel()
        return m.public(rec)

    @app.post("/api/vboard/{bid}/sos")
    async def sos(bid: str):
        rec = _rec(bid)
        rec["board"].press_sos()
        return m.public(rec)

    @app.post("/api/vboard/{bid}/stop")
    async def stop(bid: str):
        _rec(bid)
        m.stop(bid)
        return m.public(m.boards[bid])

    @app.get("/api/vboard/auto")
    async def auto_get():
        return m.auto

    @app.post("/api/vboard/auto")
    async def auto_set(body: dict = Body(...)):
        if "enabled" in body:
            m.auto["enabled"] = bool(body["enabled"])
        if "concurrent" in body:
            m.auto["concurrent"] = int(min(MAX_RUNNING, max(1, int(body["concurrent"]))))
        if body.get("hw") in HW_PRESETS:
            m.auto["hw"] = body["hw"]
        return m.auto

    @app.websocket("/ws/vboard")
    async def ws(websocket: WebSocket):
        await websocket.accept()
        q: asyncio.Queue = asyncio.Queue()
        m.clients[websocket] = q
        await websocket.send_json({"type": "vboard_hello", "boards": [m.public(r) for r in m.boards.values()],
                                   "auto": m.auto})
        try:
            while True:
                await websocket.send_text(await q.get())
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            m.clients.pop(websocket, None)

    @app.get("/lab")
    async def lab():
        return FileResponse(ROOT / "dashboard" / "static" / "lab" / "index.html")

    app.state.vboards = m
    return m
