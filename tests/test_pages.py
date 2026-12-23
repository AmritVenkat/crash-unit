"""Hospital pre-alert, bystander QR page, road-hazard map."""
import numpy as np
from fastapi.testclient import TestClient

from dashboard import security
from dashboard.app import create_app
from twin.hazards import HazardMap
from twin.world import World


def _straight(pts, fetch=None):
    return {"coords": [list(p) for p in pts], "source": "straight_line", "distance_km": 1, "duration_min": None,
            "label": "test"}


def _app(token=""):
    w = World(seed=3)
    w.set_paused(True)
    pol = security.Policy(admin_token=token, device_mode="warn", device_keys={}, secret=b"s" * 32)
    return create_app(background=False, twin_world=w, router=_straight, policy=pol), w


def _run(m, seconds):
    for _ in range(int(seconds / 0.1)):
        m.tick()


# ---------------------------------------------------------------- bystander
def test_bystander_fills_the_location_of_a_blind_board_and_dispatch_follows():
    app, w = _app()
    with TestClient(app) as c:
        b = c.post("/api/vboard/launch", json={"scenario": "bike_lowside_night", "hw": "starter", "seed": 2}).json()
        _run(app.state.vboards, 45)
        inc = next(i for i in w.incidents.values() if i["unit_id"] == b["id"])
        assert inc["location"]["lat"] is None and not inc["ambulance_id"]
        lat, lon = w.units[b["id"]].lat, w.units[b["id"]].lon
        r = c.post(f"/api/bystander/{b['id']}", json={"lat": lat, "lon": lon, "accuracy": 12})
        assert r.status_code == 200 and r.json()["result"] == "attached"
        assert inc["location"]["source"] == "BYSTANDER PHONE" and inc["ambulance_id"]


def test_bystander_report_without_an_alert_opens_one_with_a_location():
    app, _ = _app()
    with TestClient(app) as c:
        r = c.post("/api/bystander/CU-0042", json={"lat": 13.05, "lon": 80.25}).json()
        assert r["result"] == "new"
        inc = c.get(f"/api/incidents/{r['incident']}").json()
        assert inc["trigger"] == "bystander" and inc["lat"] == 13.05 and "bystander_report" in inc["flags"]
        again = c.post("/api/bystander/CU-0042", json={"lat": 13.0501, "lon": 80.2501}).json()
        assert again["incident"] == r["incident"]            # second bystander merges into the same incident


def test_bystander_is_public_validated_and_rate_limited():
    app, _ = _app(token="t0k3n")                              # logins on: the bystander still needs none
    with TestClient(app) as c:
        assert c.get("/b/CU-0042").status_code == 200
        assert c.post("/api/bystander/CU-0043", json={"lat": "x"}).status_code == 400
        assert c.post("/api/bystander/CU-0043", json={"lat": 123, "lon": 0}).status_code == 400
        codes = [c.post("/api/bystander/CU-0044", json={"lat": 13, "lon": 80}).status_code for _ in range(6)]
        assert 429 in codes


def test_qr_sticker_points_at_the_bystander_page():
    app, _ = _app()
    with TestClient(app) as c:
        svg = c.get("/qr/CU-0042.svg")
        assert svg.status_code == 200 and svg.headers["content-type"].startswith("image/svg")
        assert c.get("/qr/CU-0042").status_code == 200


# ---------------------------------------------------------------- hospital
def test_hospital_screen_lists_inbound_with_hints_and_no_names():
    app, w = _app()
    with TestClient(app) as c:
        b = c.post("/api/vboard/launch", json={"scenario": "car_frontal_highway", "hw": "standalone", "seed": 4}).json()
        _run(app.state.vboards, 45)
        inc = next(i for i in w.incidents.values() if i["unit_id"] == b["id"])
        assert inc["hospital_id"]
        d = c.get(f"/api/hospital/{inc['hospital_id']}/inbound").json()
        row = next(r for r in d["inbound"] if r["id"] == inc["id"])
        assert row["hints"] and row["ambulance"]["eta_min"] is not None
        text = str(d)
        assert "phone" not in text and "driver" not in text
        assert c.get("/api/hospital/NOPE/inbound").status_code == 404


def test_hospital_link_key_opens_only_that_hospital():
    app, w = _app(token="t0k3n")
    pol = app.state.policy
    h1, h2 = w.hospitals["Chennai"][0]["id"], w.hospitals["Chennai"][1]["id"]
    with TestClient(app) as c:
        assert c.get(f"/api/hospital/{h1}/inbound").status_code == 401
        assert c.get(f"/api/hospital/{h1}/inbound?hk={pol.hospital_key(h1)}").status_code == 200
        assert c.get(f"/api/hospital/{h2}/inbound?hk={pol.hospital_key(h1)}").status_code == 401


# ---------------------------------------------------------------- hazards
def test_vehicles_driving_over_bad_spots_report_them_and_cells_pool_reports():
    w = World(seed=5)
    hz = HazardMap(w.grids, np.random.default_rng(0), history_h=0)
    spot = next(s for s in hz.spots if s["kind"] == "pothole")
    spot["p"] = 1.0
    units = [u for u in w.units.values() if u.city == spot["city"] and u.kind == "virtual"][:3]
    for k, u in enumerate(units):
        u.lat, u.lon, u.speed_kmh = spot["lat"], spot["lon"], 40.0
        assert hz.observe(u, now=100.0 + k)
        assert not hz.observe(u, now=101.0 + k)               # same unit, same spot: once per REPEAT_S
    cells = hz.cells(now=200.0, city=spot["city"], kinds=("pothole",))
    top = cells[0]
    assert top["units"] == 3 and top["confidence"] == "confirmed" and top["kind"] == "pothole"


def test_hazard_api_and_geojson():
    app, w = _app()
    w.hazards.add("pothole", "Chennai", 13.05, 80.25, w.clock(), "u1", "test")
    with TestClient(app) as c:
        d = c.get("/api/hazards?city=Chennai").json()
        assert d["totals"]["pothole"] >= 1 and "Chennai" in d["centers"]
        g = c.get("/api/hazards.geojson?city=Chennai").json()
        assert g["type"] == "FeatureCollection" and g["features"][0]["geometry"]["type"] == "Point"
        assert c.get("/hazards").status_code == 200


def test_hazard_spots_sit_inside_their_city():
    w = World(seed=1)
    hz = HazardMap(w.grids, np.random.default_rng(0))
    assert hz.cells(now=0.0, since_s=86400)                    # a day of history from the start
    for s in hz.spots:
        g = w.grids[s["city"]]
        assert g.lat.min() - 0.01 <= s["lat"] <= g.lat.max() + 0.01
