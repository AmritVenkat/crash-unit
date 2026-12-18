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
