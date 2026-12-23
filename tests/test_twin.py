"""Digital twin: the full crash chain on a fake clock, plus the twin HTTP routes.

Everything here is SIMULATED data. These tests check the twin's logic (cancel window, nearest-ambulance
dispatch, SOS, queueing, MSD), not any claim about real-world accuracy.
"""
import numpy as np
import pytest
from fastapi.testclient import TestClient

from dashboard.app import create_app
from ml import imu_synth as S
from twin.world import CANCEL_S, World


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def world():
    clk = Clock()
    w = World(seed=3, clock=clk)
    w.set_paused(True)          # no scheduled crashes: each test makes its own
    w.clk = clk
    return w


def step(w, seconds, dt=0.5):
    end = w.clk.t + seconds
    while w.clk.t < end:
        w.clk.t += dt
        w.tick()


def crash(w, kind, city="Chennai"):
    u = next(u for u in w.units.values() if u.city == city and not u.incident_id)
    win = S.make_window(kind, np.random.default_rng(1), belts_frac=1.0, occupants=1, speed_before=50.0)
    return w.create_incident(u, win, "auto", truth=kind)


def test_severe_crash_dispatches_nearest_als_after_cancel_window(world):
    inc = crash(world, "severe_crash")
    assert inc["status"] == "cancel_window"
    assert inc["p_crash"] >= 0.5
    step(world, CANCEL_S - 1)
    assert inc["status"] == "cancel_window" and inc["ambulance_id"] is None

    # remember the free ALS units before the window closes, to check the choice was the nearest
    g = world.grids["Chennai"]
    scene = g.nearest_node(inc["location"]["lat"], inc["location"]["lon"])
    free_als = [a for a in world.ambulances.values()
                if a["city"] == "Chennai" and a["status"] == "available" and a["type"] == "ALS"]
    best = min(free_als, key=lambda a: g.manhattan_km(g.nearest_node(a["lat"], a["lon"]), scene))

    step(world, 1.5)
    assert inc["severity_class"] in ("severe", "critical")
    assert inc["status"] == "dispatched"
    assert inc["ambulance_id"] == best["id"]
    assert inc["msd"] is not None
    assert inc["msd"]["control"]["automaticActivation"] is True
    assert inc["msd"]["summary"]["vehicle_id"] == inc["unit_id"]


def test_cancel_in_window_is_false_alarm_without_dispatch(world):
    inc = crash(world, "minor_crash")
    assert world.cancel(inc["id"], "test")
    assert inc["status"] == "false_alarm"
    step(world, CANCEL_S + 2)
    assert inc["ambulance_id"] is None
    assert not world.cancel(inc["id"], "test")      # window is over


def test_pothole_is_dropped_as_false_alarm(world):
    inc = crash(world, "pothole")
    assert inc["p_crash"] < 0.5
    step(world, CANCEL_S + 1)
    assert inc["status"] == "false_alarm"
    assert inc["ambulance_id"] is None


def test_sos_skips_cancel_window(world):
    uid = next(u.id for u in world.units.values() if u.city == "Delhi")
    inc = world.sos(uid)
    assert inc["trigger"] == "manual"
    assert inc["status"] == "dispatched"
    assert world.sos(uid) is None                   # one incident per unit


def test_waits_when_no_ambulance_free_then_dispatches(world):
    for a in world.ambulances.values():
        if a["city"] == "Chennai":
            a["status"] = "on_scene"
    inc = crash(world, "moderate_crash")
    step(world, CANCEL_S + 1)
    assert inc["status"] == "alert" and inc["waiting"]
    freed = next(a for a in world.ambulances.values() if a["city"] == "Chennai")
    freed["status"] = "available"
    step(world, 1)
    assert inc["status"] == "dispatched" and inc["ambulance_id"] == freed["id"]


def test_ambulance_runs_full_chain_to_closed(world):
    inc = crash(world, "severe_crash")
    step(world, 600)
    assert inc["status"] == "closed"
    a = world.ambulances[inc["ambulance_id"]]
    assert a["status"] == "available" and a["incident"] is None


def test_twin_routes():
    with TestClient(create_app()) as c:
        for p in ("/admin", "/unit", "/api/metrics", "/api/units", "/api/twin/incidents"):
            assert c.get(p).status_code == 200, p
        assert c.post("/api/simulate/crash", json={"city": "Atlantis"}).status_code == 400
        assert c.post("/api/simulate/crash", json={"kind": "meteor"}).status_code == 400
        r = c.post("/api/simulate/crash", json={"city": "Chennai", "kind": "severe_crash"})
        assert r.status_code == 200
        iid = r.json()["id"]
        assert c.get(f"/api/twin/incidents/{iid}").json()["city"] == "Chennai"
        assert c.post(f"/api/twin/incidents/{iid}/cancel").status_code == 200
        assert c.post(f"/api/twin/incidents/{iid}/cancel").status_code == 409
        assert c.get("/api/twin/incidents/INC-99999").status_code == 404
        s = c.post("/api/twin/settings", json={"crash_interval_s": 1, "paused": True}).json()
        assert s["crash_interval_s"] == 2.0 and s["paused"] is True


def test_firmware_04_onboard_detector_drives_the_incident(world):
    body = {"device_id": "CG-ABC123", "detector": "onboard", "fs": 100,
            "samples": [[0, 0, 1, 0, 0, 0]] * 50, "state": "IDLE"}
    world.telemetry(body)
    win = {"fs": 100, "accel_g": [[0, 0, 1]] * 200, "gyro_dps": [[0, 0, 0]] * 200}
    r = world.telemetry({**body, "events": ["pre_alert"], "window": win, "profile": "car"})
    inc = world.incidents[r["incident"]]
    assert inc["status"] == "cancel_window" and inc["_deadline"] is None     # the board times the window
    assert inc["location"]["lat"] is None                                    # no GPS block: no invented fix
    world.telemetry({**body, "events": ["alert"]})
    assert inc["status"] not in ("cancel_window", "detected")
