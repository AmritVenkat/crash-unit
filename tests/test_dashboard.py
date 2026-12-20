import csv

import pytest
from fastapi.testclient import TestClient

from crashsense.payload import event_id
from crashsense.sms import encode_sms
from dashboard import routing
from dashboard.app import create_app
from dashboard.hospitals import haversine_km, load_hospitals, nearest
from dashboard.rules import recommend

CRASH = (12.9600, 79.9490)


@pytest.fixture
def hosp_csv(tmp_path):
    p = tmp_path / "h.csv"
    rows = [
        # name, lat, lon, emergency, trauma_capable, trauma_hint
        ("Near Clinic", 12.9610, 79.9500, "unknown", "unverified", ""),
        ("Emergency Hospital", 12.9800, 79.9700, "yes", "unverified", ""),
        ("Medical College", 13.0500, 80.1000, "unknown", "unverified", "likely"),
        ("Verified Trauma Centre", 13.0800, 80.2700, "yes", "yes", "likely"),
    ]
    with open(p, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["osm_id", "name", "lat", "lon", "emergency", "trauma_capable", "trauma_hint",
                    "operator_type", "beds", "source", "retrieved_on"])
        for i, r in enumerate(rows):
            w.writerow([f"node/{i}", *r, "", "", "test", "2026-12-19"])
    return p


def payload(**over):
    p = {"v": 1, "event_id": event_id("CU-0001", 1797000031), "device_id": "CU-0001", "ts_utc": "2026-12-11T09:20:31Z",
         "epoch": 1797000031, "trigger": "auto", "vehicle_type": "car", "lat": CRASH[0], "lon": CRASH[1],
         "fix_age_s": 0.2, "severity": "RED", "severity_note": "heuristic", "delta_v_kmh": 38.9, "peak_g": 25.3,
         "direction": "F", "impacts": 1, "rollover": False, "flags": [], "speed_before_kmh": 48.0, "channel": "http"}
    p.update(over)
    return p


def no_net_router(points, fetch=None):
    return routing.straight_line(points)


@pytest.fixture
def client(hosp_csv):
    return TestClient(create_app(hosp_csv, router=no_net_router))


def test_haversine_known():
    # Chennai Central to Vellore is ~125 km straight line
    assert haversine_km(13.0827, 80.2707, 12.9165, 79.1325) == pytest.approx(124.5, abs=3)


def test_nearest_filters_by_capability(hosp_csv):
    hs = load_hospitals(hosp_csv)
    assert nearest(*CRASH, hs)[0].name == "Near Clinic"
    assert nearest(*CRASH, hs, lambda h: h.emergency == "yes")[0].name == "Emergency Hospital"
    assert nearest(*CRASH, hs, lambda h: h.trauma_capable == "yes")[0].name == "Verified Trauma Centre"


def test_rule_red_prefers_verified_trauma(hosp_csv):
    r = recommend(payload(severity="RED"), load_hospitals(hosp_csv))
    assert r["hospital"]["name"] == "Verified Trauma Centre"
    assert not r["advisory_only"]


def test_rule_red_falls_back_to_hint_with_label(hosp_csv):
    hs = [h for h in load_hospitals(hosp_csv) if h.trauma_capable != "yes"]
    r = recommend(payload(severity="RED"), hs)
    assert r["hospital"]["name"] == "Medical College"
    assert any("trauma capability unverified" in n for n in r["notes"])


def test_rule_yellow_nearest_emergency(hosp_csv):
    r = recommend(payload(severity="YELLOW"), load_hospitals(hosp_csv))
    assert r["hospital"]["name"] == "Emergency Hospital"


def test_rule_green_advisory_only(hosp_csv):
    r = recommend(payload(severity="GREEN"), load_hospitals(hosp_csv))
    assert r["advisory_only"] is True and r["hospital"] is None


def test_rule_two_wheeler_als(hosp_csv):
    r = recommend(payload(vehicle_type="two_wheeler", severity="YELLOW"), load_hospitals(hosp_csv))
    assert "ALS" in r["resources"]


@pytest.mark.parametrize("veh", ["car", "truck"])
def test_rule_rollover_extrication_and_fire(hosp_csv, veh):
    r = recommend(payload(vehicle_type=veh, rollover=True, flags=["rollover"]), load_hospitals(hosp_csv))
    assert "EXTRICATION" in r["resources"] and "FIRE/CARGO RESCUE" in r["resources"]
    r2 = recommend(payload(vehicle_type=veh), load_hospitals(hosp_csv))
    assert "EXTRICATION" not in r2["resources"]


def test_post_incident_and_list(client):
    r = client.post("/api/incidents", json=payload())
    assert r.status_code == 200
    inc = r.json()
    assert inc["recommendation"]["hospital"]["name"] == "Verified Trauma Centre"
    assert inc["route"]["label"] == "estimate, dispatcher decides"
    assert client.get("/api/incidents").json()[0]["event_id"] == inc["event_id"]


def test_dashboard_dedup_http_and_sms(client):
    p = payload()
    client.post("/api/sms", content=encode_sms(p), headers={"content-type": "text/plain"})
    client.post("/api/incidents", json=p)
    client.post("/api/sms", content=encode_sms(p), headers={"content-type": "text/plain"})  # retry
    lst = client.get("/api/incidents").json()
    assert len(lst) == 1
    assert set(lst[0]["channels"]) == {"sms", "http"}
    assert lst[0]["peak_g"] == pytest.approx(25.3)  # full JSON value wins over SMS integer


def test_bad_sms_rejected(client):
    r = client.post("/api/sms", content="CS1;garbage", headers={"content-type": "text/plain"})
    assert r.status_code == 400


def test_dashboard_no_fix(client):
    inc = client.post("/api/incidents", json=payload(lat=None, lon=None, flags=["no_fix"])).json()
    assert inc["route"] is None
    assert inc["recommendation"]["hospital"] is None
    assert any("location unknown" in n for n in inc["recommendation"]["notes"])


def test_callback_logged_and_marked_simulated(client):
    eid = client.post("/api/incidents", json=payload()).json()["event_id"]
    r = client.post(f"/api/incidents/{eid}/callback")
    assert r.status_code == 200
    assert "SIMULATED" in r.json()["note"]
    assert client.get(f"/api/incidents/{eid}").json()["callbacks"]


def test_osrm_timeout_falls_back_to_straight_line():
    def boom(url, timeout):
        raise TimeoutError("no network")
    r = routing.route([(12.9, 79.9), CRASH, (13.08, 80.27)], fetch=boom)
    assert r["source"] == "straight_line"
    assert r["label"] == "estimate, dispatcher decides"
    assert len(r["coords"]) == 3 and r["duration_min"] is None


def test_osrm_success_parsed():
    def ok(url, timeout):
        return {"code": "Ok", "routes": [{"distance": 12345.0, "duration": 900.0,
                                          "geometry": {"coordinates": [[79.9, 12.9], [79.95, 12.96]]}}]}
    r = routing.route([(12.9, 79.9), (12.96, 79.95)], fetch=ok)
    assert r["source"] == "osrm" and r["distance_km"] == pytest.approx(12.3, abs=0.1)
    assert r["coords"][0] == [12.9, 79.9] and r["duration_min"] == pytest.approx(15.0)


def test_ambulance_view_is_read_only(client):
    html = client.get("/ambulance").text
    assert "read-only" in html.lower()
    assert "<button" not in html.lower() and "<form" not in html.lower()


def test_dispatcher_view_has_callback_and_labels(client):
    html = client.get("/").text.lower()
    assert "call-back to verify" in html
    assert "static data" in html and "estimate, dispatcher decides" in html


# ---- admin workflow: assignment, status, log ----
def _post_red(client, auto=False):
    client.post("/api/settings", json={"auto_dispatch": auto})
    p = {"event_id": "a1b2c3d4", "severity": "RED", "vehicle_type": "car", "lat": CRASH[0], "lon": CRASH[1],
         "epoch": 1797000000, "flags": [], "delta_v_kmh": 40.0, "peak_g": 25.0}
    return client.post("/api/incidents", json=p).json()


def test_control_page_served(client):
    r = client.get("/control")  # the original control room moved here; /admin is the digital twin
    assert r.status_code == 200 and "Control room" in r.text


def test_new_alert_is_logged_with_suggestion_route_and_unit(client):
    inc = _post_red(client)
    kinds = [e["kind"] for e in client.get("/api/log").json() if e["event_id"]]
    assert kinds[:2] == ["alert", "suggest"]
    assert inc["suggested_unit"] == "AMB-01"  # demo base Sriperumbudur is nearest to CRASH
    assert [e["kind"] for e in inc["timeline"]][:2] == ["alert", "suggest"]


def test_assign_status_close_frees_unit(client):
    _post_red(client)
    inc = client.post("/api/incidents/a1b2c3d4/assign", json={"unit_id": "AMB-01"}).json()
    assert inc["status"] == "dispatched" and inc["unit"] == "AMB-01"
    units = {u["id"]: u for u in client.get("/api/fleet").json()}
    assert units["AMB-01"]["status"] == "en route"
    client.post("/api/incidents/a1b2c3d4/status", json={"status": "on_scene"})
    assert {u["id"]: u for u in client.get("/api/fleet").json()}["AMB-01"]["status"] == "on scene"
    client.post("/api/incidents/a1b2c3d4/status", json={"status": "closed", "note": "patient handed over"})
    units = {u["id"]: u for u in client.get("/api/fleet").json()}
    assert units["AMB-01"]["status"] == "available" and units["AMB-01"]["incident"] is None
    texts = [e["text"] for e in client.get("/api/log").json()]
    assert any("patient handed over" in t for t in texts)


def test_busy_unit_and_bad_status_rejected(client):
    _post_red(client)
    client.post("/api/incidents/a1b2c3d4/assign", json={"unit_id": "AMB-01"})
    other = {"event_id": "ffff0000", "severity": "YELLOW", "vehicle_type": "truck", "lat": CRASH[0],
             "lon": CRASH[1], "epoch": 1797000100, "flags": []}
    client.post("/api/incidents", json=other)
    assert client.post("/api/incidents/ffff0000/assign", json={"unit_id": "AMB-01"}).status_code == 409
    assert client.post("/api/incidents/ffff0000/status", json={"status": "on_scene"}).status_code == 409
    assert client.post("/api/incidents/ffff0000/status", json={"status": "flying"}).status_code == 400
    assert client.post("/api/incidents/nope/assign", json={"unit_id": "AMB-02"}).status_code == 404


def test_repeat_and_merge_are_logged(client):
    _post_red(client)
    _post_red(client)
    kinds = [e["kind"] for e in client.get("/api/log").json()]
    assert "duplicate" in kinds


def test_reset_clears_log_and_fleet(client):
    _post_red(client)
    client.post("/api/incidents/a1b2c3d4/assign", json={"unit_id": "AMB-01"})
    client.delete("/api/incidents")
    assert [e["kind"] for e in client.get("/api/log").json()] == ["reset"]
    client.post("/api/settings", json={"auto_dispatch": False})
    assert all(u["status"] == "available" for u in client.get("/api/fleet").json())


def test_suggestion_updates_when_unit_taken(client):
    _post_red(client)
    other = {"event_id": "ffff0000", "severity": "YELLOW", "vehicle_type": "truck", "lat": CRASH[0],
             "lon": CRASH[1], "epoch": 1797000100, "flags": []}
    client.post("/api/incidents", json=other)
    assert client.get("/api/incidents/ffff0000").json()["suggested_unit"] == "AMB-01"
    client.post("/api/incidents/a1b2c3d4/assign", json={"unit_id": "AMB-01"})
    assert client.get("/api/incidents/ffff0000").json()["suggested_unit"] != "AMB-01"



# ---- automatic nearest-unit offers, simulated drive, crew GPS ----
VELLORE_CRASH = (12.9300, 79.1500)      # near the Vellore demo base (AMB-03)
POONAMALLEE_CRASH = (13.0450, 80.0800)  # near the Poonamallee demo base (AMB-04)


@pytest.fixture
def live(hosp_csv):
    clk = {"t": 1000.0}
    app = create_app(hosp_csv, router=no_net_router, clock=lambda: clk["t"], background=False)
    c = TestClient(app)

    def advance(seconds, step=1.0):
        t_end = clk["t"] + seconds
        while clk["t"] < t_end:
            clk["t"] += step
            app.state.tick(clk["t"], step)
    return c, advance


def _crash(c, eid, where, sev="RED", veh="car"):
    return c.post("/api/incidents", json={"event_id": eid, "severity": sev, "vehicle_type": veh,
                                          "lat": where[0], "lon": where[1], "epoch": 1797000000, "flags": []}).json()


def _unit(c, uid):
    return next(u for u in c.get("/api/fleet").json() if u["id"] == uid)


def test_offer_goes_to_nearest_unit_for_each_place(live):
    c, _ = live
    a = _crash(c, "aaaa0001", VELLORE_CRASH)
    b = _crash(c, "bbbb0002", POONAMALLEE_CRASH, sev="YELLOW")
    assert a["offer_unit"] == "AMB-03"
    assert b["offer_unit"] == "AMB-04"          # YELLOW car: nearest unit of any type
    assert _unit(c, "AMB-03")["status"] == "notified"


def test_red_alert_gets_als_even_when_a_bls_unit_is_closer(live):
    c, _ = live
    inc = _crash(c, "cccc0003", POONAMALLEE_CRASH, sev="RED")
    assert _unit(c, "AMB-04")["type"] == "BLS"
    assert inc["offer_unit"] == "AMB-01" and _unit(c, "AMB-01")["type"] == "ALS"


def test_two_wheeler_gets_als_and_falls_back_to_bls_with_a_note(live):
    c, _ = live
    _crash(c, "dddd0001", VELLORE_CRASH, sev="YELLOW", veh="two_wheeler")        # takes AMB-03 (ALS)
    _crash(c, "dddd0002", POONAMALLEE_CRASH, sev="YELLOW", veh="two_wheeler")    # takes AMB-01 (ALS)
    inc = _crash(c, "dddd0003", POONAMALLEE_CRASH, sev="YELLOW", veh="two_wheeler")
    assert _unit(c, inc["offer_unit"])["type"] == "BLS"
    assert any("no ALS unit free" in e["text"] for e in c.get("/api/incidents/dddd0003").json()["timeline"])


def test_road_eta_picks_the_fastest_not_the_nearest():
    from dashboard.routing import eta_minutes
    origins = [(12.0, 79.0), (12.1, 79.1)]
    fake = lambda url, timeout: {"code": "Ok", "durations": [[25 * 60.0], [9 * 60.0]]}  # noqa: E731
    assert eta_minutes(origins, (12.2, 79.2), fetch=fake) == {"minutes": [25.0, 9.0], "source": "osrm"}

    def down(url, timeout):
        raise OSError("offline")
    out = eta_minutes(origins, (12.2, 79.2), fetch=down)
    assert out["source"] == "straight_line" and len(out["minutes"]) == 2


def test_simulated_crew_accepts_drives_and_completes(live):
    c, advance = live
    _crash(c, "aaaa0001", VELLORE_CRASH)
    advance(4)
    inc = c.get("/api/incidents/aaaa0001").json()
    assert inc["status"] == "dispatched" and inc["unit"] == "AMB-03"
    start = _unit(c, "AMB-03")
    assert start["status"] == "en route" and start["path"]
    advance(30)
    moved = _unit(c, "AMB-03")
    assert (moved["lat"], moved["lon"]) != (start["lat"], start["lon"]) or c.get("/api/incidents/aaaa0001").json()["status"] != "dispatched"
    advance(1200)
    assert c.get("/api/incidents/aaaa0001").json()["status"] == "closed"
    kinds = [e["text"] for e in c.get("/api/incidents/aaaa0001").json()["timeline"]]
    assert any("on_scene" in t for t in kinds) and any("transporting" in t for t in kinds)
    assert _unit(c, "AMB-03")["status"] == "available"


def test_decline_and_timeout_move_offer_to_next_nearest(live):
    c, advance = live
    # crews of AMB-03 and the next nearest share GPS, so they do not auto-accept
    for uid in ("AMB-03", "AMB-05", "AMB-02"):
        u = _unit(c, uid)
        c.post(f"/api/units/{uid}/position", json={"lat": u["lat"], "lon": u["lon"]})
    _crash(c, "aaaa0001", VELLORE_CRASH)
    assert c.get("/api/incidents/aaaa0001").json()["offer_unit"] == "AMB-03"
    c.post("/api/units/AMB-03/decline")
    second = c.get("/api/incidents/aaaa0001").json()["offer_unit"]
    assert second not in (None, "AMB-03")
    if _unit(c, second)["source"] == "gps":
        advance(61)
        third = c.get("/api/incidents/aaaa0001").json()
        assert third["offer_unit"] not in (second, "AMB-03") or third["unit"] not in (None, second, "AMB-03")
    assert any("did not answer" in e["text"] or "declined" in e["text"] for e in c.get("/api/log").json())


def test_crew_accepts_and_gps_geofence_marks_on_scene(live):
    c, _ = live
    u = _unit(c, "AMB-03")
    c.post("/api/units/AMB-03/position", json={"lat": u["lat"], "lon": u["lon"]})
    _crash(c, "aaaa0001", VELLORE_CRASH)
    assert c.post("/api/units/AMB-03/accept").status_code == 200
    assert c.get("/api/incidents/aaaa0001").json()["status"] == "dispatched"
    c.post("/api/units/AMB-03/position", json={"lat": VELLORE_CRASH[0] + 0.0005, "lon": VELLORE_CRASH[1]})
    assert c.get("/api/incidents/aaaa0001").json()["status"] == "on_scene"
    assert c.post("/api/units/AMB-03/position", json={"lat": 200, "lon": 0}).status_code == 400


def test_green_and_unknown_location_not_auto_dispatched(live):
    c, _ = live
    g = _crash(c, "cccc0003", VELLORE_CRASH, sev="GREEN")
    assert g["offer_unit"] is None
    nofix = c.post("/api/incidents", json={"event_id": "dddd0004", "severity": "RED", "vehicle_type": "car",
                                           "lat": None, "lon": None, "epoch": 1797000000, "flags": []}).json()
    assert nofix["offer_unit"] is None
    assert all(u["status"] == "available" for u in c.get("/api/fleet").json())


def test_dispatcher_override_withdraws_offer(live):
    c, _ = live
    _crash(c, "aaaa0001", VELLORE_CRASH)
    r = c.post("/api/incidents/aaaa0001/assign", json={"unit_id": "AMB-01"})
    assert r.status_code == 200 and r.json()["unit"] == "AMB-01"
    assert _unit(c, "AMB-03")["status"] == "available"


def test_busy_units_queue_incident_until_one_frees(live):
    c, advance = live
    for i in range(5):
        _crash(c, f"eeee000{i}", VELLORE_CRASH)
    _crash(c, "ffff0009", VELLORE_CRASH)
    assert c.get("/api/incidents/ffff0009").json()["waiting"] is True
    c.post("/api/incidents/eeee0000/status", json={"status": "closed"})
    advance(1)
    inc = c.get("/api/incidents/ffff0009").json()
    assert inc["offer_unit"] or inc["unit"]
