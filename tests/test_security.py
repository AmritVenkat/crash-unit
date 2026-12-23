"""Trust layer: device signatures, operator login, crew links, public relative links."""
import json
import time

from fastapi.testclient import TestClient

from crashsense.payload import event_id
from dashboard import security
from dashboard.app import create_app

KEY = "11" * 32


def _alert(dev="CU-0001", epoch=1797000031):
    return {"v": 1, "event_id": event_id(dev, epoch), "device_id": dev, "ts_utc": "2026-12-11T09:20:31Z",
            "epoch": epoch, "trigger": "auto", "vehicle_type": "car", "lat": 13.08, "lon": 80.27, "gps_fix": True,
            "severity": "RED", "delta_v_kmh": 30.0, "peak_g": 20.0, "direction": "F", "impacts": 1,
            "rollover": False, "flags": [], "channel": "http"}


def _signed(body: dict, dev="CU-0001", key=KEY, ts=None):
    raw = json.dumps(body).encode()
    ts = int(time.time()) if ts is None else ts
    return raw, {"Content-Type": "application/json", "X-CG-Device": dev, "X-CG-Ts": str(ts),
                 "X-CG-Sig": security.device_signature(key, ts, raw)}


def _straight(pts):
    return {"coords": [list(p) for p in pts], "source": "straight_line", "distance_km": 1, "duration_min": None,
            "label": "test"}


def _app(**kw):
    pol = security.Policy(device_keys={"CU-0001": bytes.fromhex(KEY)}, secret=b"s" * 32, **kw)
    return TestClient(create_app(router=_straight, background=False, policy=pol)), pol


def test_open_mode_keeps_the_demo_working():
    c, _ = _app(admin_token="", device_mode="warn")
    assert c.post("/api/incidents", json=_alert()).json()["device_auth"] == "unsigned"
    assert c.delete("/api/incidents").status_code == 200
    assert c.get("/api/meta").json()["auth"]["operators"] == "open (demo)"


def test_signed_alert_is_verified_and_replay_refused():
    c, _ = _app(admin_token="t0k3n", device_mode="enforce")
    raw, h = _signed(_alert())
    r = c.post("/api/incidents", content=raw, headers=h)
    assert r.status_code == 200 and r.json()["device_auth"] == "verified"
    assert c.post("/api/incidents", content=raw, headers=h).status_code == 401      # same signature again


def test_enforce_refuses_unsigned_bad_mismatched_and_stale():
    c, _ = _app(admin_token="t0k3n", device_mode="enforce")
    assert c.post("/api/incidents", json=_alert()).status_code == 401
    raw, h = _signed(_alert(), key="22" * 32)
    assert c.post("/api/incidents", content=raw, headers=h).status_code == 401
    raw, h = _signed(_alert(dev="CU-9999"))                                          # body claims another device
    assert c.post("/api/incidents", content=raw, headers=h).status_code == 401
    raw, h = _signed(_alert(), ts=int(time.time()) - 3600)
    assert c.post("/api/incidents", content=raw, headers=h).status_code == 401


def test_warn_mode_still_refuses_a_wrong_signature():
    c, _ = _app(admin_token="", device_mode="warn")
    raw, h = _signed(_alert(), key="33" * 32)
    assert c.post("/api/incidents", content=raw, headers=h).status_code == 401


def test_operator_token_does_not_excuse_a_wrong_device_signature():
    c, _ = _app(admin_token="t0k3n", device_mode="enforce")
    raw, h = _signed(_alert(), key="44" * 32)
    h["Authorization"] = "Bearer t0k3n"
    assert c.post("/api/incidents", content=raw, headers=h).status_code == 401


def test_operator_routes_need_login_and_pii_is_hidden():
    c, _ = _app(admin_token="t0k3n", device_mode="warn")
    assert c.delete("/api/incidents").status_code == 401
    assert c.get("/api/ice").status_code == 401
    assert c.get("/api/incidents").status_code == 401
    r = c.get("/control", headers={"accept": "text/html"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/login")
    assert c.get("/api/hospitals").status_code == 200
    assert c.get("/static/style.css").status_code == 200
    assert c.get("/api/incidents", headers={"Authorization": "Bearer t0k3n"}).status_code == 200


def test_login_sets_a_strict_cookie_and_never_redirects_off_site():
    c, _ = _app(admin_token="t0k3n", device_mode="warn")
    assert c.post("/login", data={"token": "nope", "next": "/admin"}, follow_redirects=False).status_code == 401
    r = c.post("/login", data={"token": "t0k3n", "next": "//evil.example/x"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/admin"
    sc = r.headers["set-cookie"]
    assert "HttpOnly" in sc and "SameSite=Strict" in sc
    assert c.get("/api/incidents").status_code == 200                                 # cookie kept by the client
    c.cookies.clear()
    assert c.get("/api/incidents").status_code == 401


def test_crew_key_opens_only_its_own_unit():
    c, pol = _app(admin_token="t0k3n", device_mode="warn")
    units = c.get("/api/fleet", headers={"Authorization": "Bearer t0k3n"}).json()
    a, b = units[0]["id"], units[1]["id"]
    ck = pol.crew_key(a)
    assert c.get(f"/api/fleet?ck={ck}").status_code == 200
    assert c.post(f"/api/units/{a}/status?ck={ck}", json={"status": "available"}).status_code != 401
    assert c.post(f"/api/units/{b}/status?ck={ck}", json={"status": "available"}).status_code == 401
    assert c.delete(f"/api/incidents?ck={ck}").status_code == 401


def test_relative_track_link_stays_public_but_needs_its_token():
    c, _ = _app(admin_token="t0k3n", device_mode="warn")
    eid = c.post("/api/incidents", json=_alert()).json()["event_id"]
    assert c.get(f"/api/track/{eid}?k=wrong").status_code == 404                       # not 401: no login hint


def test_incidents_survive_a_restart_and_retention_purges_closed_ones(tmp_path):
    from dashboard.store import IncidentStore
    db = tmp_path / "cg.db"
    pol = security.Policy(admin_token="", device_mode="warn", device_keys={}, secret=b"s" * 32)
    c = TestClient(create_app(router=_straight, background=False, policy=pol, store=IncidentStore(db)))
    eid = c.post("/api/incidents", json=_alert()).json()["event_id"]
    c2 = TestClient(create_app(router=_straight, background=False, policy=pol, store=IncidentStore(db)))
    inc = c2.get(f"/api/incidents/{eid}").json()
    assert inc["restored"] is True and inc["unit"] is None
    st = IncidentStore(db, retention_days=30)
    old = dict(inc, status="closed")
    st.save(old)
    assert st.purge(now=__import__("time").time() + 31 * 86400) == 1 and st.count() == 0
