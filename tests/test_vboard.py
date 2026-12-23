"""Virtual board: physics sanity, scenario outcomes per hardware preset, and the dashboard round trip.
All SIMULATED. Outcomes for the starter kit include its known gaps on purpose (see sim/vboard/board.py)."""
import numpy as np
import pytest
from fastapi.testclient import TestClient

from dashboard.app import create_app
from twin.world import World
from vboard import physics as P
from vboard.board import VirtualBoard
from vboard.scenarios import SCENARIOS


def test_crash_pulse_integral_matches_delta_v():
    rng = np.random.default_rng(0)
    for dv in (10, 30, 60):
        p = P._crash_pulse(200.0, dv, 0.1, rng)
        assert abs(p.sum() / 200.0 * P.G * 3.6 - dv) < 0.02 * dv


def test_ride_at_rest_reads_one_g_up():
    r = P.Ride("car", "city", seed=1, parked=True, mount=(0, 0, 0))
    d = r.step(400)
    assert abs(d["acc"][:, 2].mean() - 1.0) < 0.05
    assert abs(d["acc"][:, 0].mean()) < 0.05


def test_mpu6050_clips_a_head_on_but_adxl375_does_not():
    r = P.Ride("two_wheeler", "rural", seed=2, cruise_kmh=60, hw=P.HwConfig.preset("pro"))
    r.step(200)
    r.add(P.ev_crash(r, 55, "front"))
    d = r.step(200)
    assert d["clipped"]
    assert np.abs(d["high_g"]).max() > 16.0


def test_every_scenario_builds_and_runs_a_little():
    for sid in SCENARIOS:
        b = VirtualBoard(sid, "standalone", seed=0)
        for _ in range(5):
            b.step()
        assert b.t == pytest.approx(0.5)


@pytest.mark.parametrize("sid,hw,result", [
    ("bike_lowside_night", "starter", "alert"),
    ("car_frontal_highway", "starter", "alert"),
    ("bike_potholes", "starter", "none"),
    ("car_emergency_brake", "starter", "none"),
    ("bike_minor_skid", "starter", "cancelled"),
    ("manual_sos", "starter", "alert"),
    # starter-kit gaps, kept visible on purpose
    ("bike_kickstand", "starter", "alert"),          # no speed source: the gate fails open
    ("car_crash_power_cut", "starter", "dead"),      # no backup cell
    # the same scenarios with the upgrades
    ("bike_kickstand", "standalone", "none"),
    ("car_crash_power_cut", "standalone", "alert"),
])
def test_scenario_outcomes(sid, hw, result):
    o = VirtualBoard(sid, hw, seed=0).run()
    assert o.result == result, (o.result, o.flags, o.notes)


def test_no_network_needs_a_real_sms_path():
    starter = VirtualBoard("car_crash_no_network", "starter", seed=0).run()
    assert starter.result == "alert" and starter.delivered_t is None
    standalone = VirtualBoard("car_crash_no_network", "standalone", seed=0).run()
    assert standalone.channel == "sms"


def test_no_gps_alert_has_no_location_and_uptime_event_id():
    o = VirtualBoard("car_frontal_highway", "starter", seed=0).run()
    assert {"no_fix", "speed_unknown"} <= set(o.flags)
    o2 = VirtualBoard("car_frontal_highway", "tethered", seed=0).run()
    assert "no_fix" not in o2.flags and "speed_unknown" not in o2.flags


def test_dashboard_round_trip(tmp_path):
    w = World(seed=3)
    w.set_paused(True)
    app = create_app(background=False, twin_world=w, router=lambda pts, fetch=None: {"source": "none", "points": pts})
    with TestClient(app) as c:
        sc = c.get("/api/vboard/scenarios").json()
        assert len(sc["scenarios"]) == len(SCENARIOS)
        b = c.post("/api/vboard/launch", json={"scenario": "car_frontal_highway", "hw": "standalone", "seed": 1}).json()
        assert b["status"] == "running"
        for sid in ("bike_potholes", "car_tbone"):
            c.post("/api/vboard/launch", json={"scenario": sid})
        assert c.post("/api/vboard/launch", json={"scenario": "car_tbone"}).status_code == 409
        m = app.state.vboards
        for _ in range(int(60 / 0.1)):
            m.tick()
        rec = m.boards[b["id"]]
        assert rec["status"] == "finished" and rec["board"].out.passed
        incs = [i for i in w.incidents.values() if i["unit_id"] == b["id"]]
        assert incs and incs[0]["unit_kind"] == "vboard" and incs[0]["status"] not in ("cancel_window", "detected")
        assert incs[0]["trigger_source"] == "VIRTUAL BOARD"
        assert any(i.get("device_id") == b["id"] for i in c.get("/api/incidents").json())


def _app_world():
    w = World(seed=3)
    w.set_paused(True)
    app = create_app(background=False, twin_world=w, router=lambda pts, fetch=None: {"source": "none", "points": pts})
    return app, w


def _run(m, seconds):
    for _ in range(int(seconds / 0.1)):
        m.tick()


def test_board_without_location_is_not_dispatched_and_bike_gets_als():
    app, w = _app_world()
    with TestClient(app) as c:
        nb = c.post("/api/vboard/launch", json={"scenario": "bike_lowside_night", "hw": "starter", "seed": 2}).json()
        tb = c.post("/api/vboard/launch", json={"scenario": "bike_lowside_night", "hw": "tethered", "seed": 2}).json()
        _run(app.state.vboards, 45)
        inc = {i["unit_id"]: i for i in w.incidents.values()}
        blind, seen = inc[nb["id"]], inc[tb["id"]]
        assert blind["location"]["lat"] is None and blind.get("needs_location") and not blind["ambulance_id"]
        assert seen["location"]["lat"] is not None and seen["ambulance_type"] == "ALS"
        assert c.get(f"/api/twin/incidents/{blind['id']}").status_code == 200


def test_cancel_from_the_twin_page_reaches_the_board():
    app, w = _app_world()
    with TestClient(app) as c:
        b = c.post("/api/vboard/launch", json={"scenario": "car_frontal_highway", "hw": "standalone", "seed": 4}).json()
        m = app.state.vboards
        for _ in range(400):
            m.tick()
            if m.boards[b["id"]]["board"].det.state == "CANCEL_WINDOW":
                break
        inc = next(i for i in w.incidents.values() if i["unit_id"] == b["id"])
        assert c.post(f"/api/twin/incidents/{inc['id']}/cancel", json={"by": "test"}).status_code == 200
        _run(m, 2)
        assert m.boards[b["id"]]["board"].out.result == "cancelled"
        assert w.incidents[inc["id"]]["status"] == "false_alarm"
