"""Family alerts (ntfy), ICE profiles, tracking page, dispatcher override and false alarm, GPS flag, trauma labels.

ntfy is never contacted: a fake sender records what would be sent.
"""
import json
import threading
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient

from crashsense.sms import encode_sms
from dashboard.app import create_app
from dashboard.hospitals import load_hospitals
from dashboard.notify import IceStore, Notifier, clean_profile, jitsi_url, track_token
from ml import imu_synth as S
from test_dashboard import hosp_csv, no_net_router, payload  # noqa: F401 - fixture reuse
from twin.world import CANCEL_S, World

VEH = "CU-0001"
PROFILE = {"name": "Asha", "relation": "sister", "phone": "+91 90000 00000", "ntfy_topic": "cg-test-topic-x7",
           "blood_group": "O+"}


class FakeSender:
    def __init__(self, delay=0.0, fail=False):
        self.calls, self.delay, self.fail = [], delay, fail
        self.lock = threading.Lock()

    def __call__(self, server, topic, msg, headers, token=None):
        time.sleep(self.delay)
        with self.lock:
            self.calls.append({"topic": topic, "msg": msg, "headers": headers})
        if self.fail:
            raise OSError("network down")
        return 200

    def kinds(self):
        return [("CANCELLED" if c["headers"]["Title"].startswith("CANCELLED") else "ALERT") for c in self.calls]


@pytest.fixture
def sender():
    return FakeSender()


@pytest.fixture
def notifier(tmp_path, sender):
    ice = IceStore(tmp_path / "ice.json")
    ice.put(VEH, PROFILE)
    # "full" detail: these tests cover the self-hosted, access-controlled ntfy setup (map link in the push)
    return Notifier(ice, sender=sender, secret=b"k" * 32, public_url="https://cg.example", retry_wait_s=0,
                    detail="full")


@pytest.fixture
def client(hosp_csv, notifier):  # noqa: F811
    return TestClient(create_app(hosp_csv, router=no_net_router, notifier=notifier))


# ------------------------------------------------------------------ profiles and links
def test_profile_validation_and_storage(tmp_path):
    with pytest.raises(ValueError):
        clean_profile({"relation": "no name"})
    with pytest.raises(ValueError):
        clean_profile({"name": "x", "ntfy_topic": "bad topic/with slash"})
    with pytest.raises(ValueError):
        clean_profile({"name": "x", "phone": "call me"})
    ice = IceStore(tmp_path / "ice.json")
    ice.put("V1", PROFILE)
    assert IceStore(tmp_path / "ice.json").get("V1")["name"] == "Asha"   # survives a restart
    assert ice.delete("V1") and IceStore(tmp_path / "ice.json").get("V1") is None


def test_track_token_and_jitsi_are_unguessable_from_the_event_id():
    t1, t2 = track_token("INC-00001", b"a" * 32), track_token("INC-00001", b"b" * 32)
    assert t1 != t2 and len(t1) == 20
    assert jitsi_url("INC-00001", t1).startswith("https://meet.jit.si/crash-inc00001-")
    assert t1[:8] in jitsi_url("INC-00001", t1)


# ------------------------------------------------------------------ alert intake (real device path)
def test_alert_notifies_family_once_across_4g_sms_and_retries(client, notifier, sender):
    p = payload()
    assert client.post("/api/incidents", json=p).status_code == 200
    assert client.post("/api/incidents", json=p).status_code == 200            # 4G retry
    assert client.post("/api/sms", content=encode_sms(p)).status_code == 200   # SMS copy, same event_id
    assert client.post("/api/sms", content=encode_sms(p)).status_code == 200   # SMS retry
    assert notifier.flush()
    assert sender.kinds() == ["ALERT"]
    c = sender.calls[0]
    assert c["topic"] == PROFILE["ntfy_topic"]
    assert c["headers"]["Priority"] == "urgent"
    assert c["headers"]["Click"].startswith("https://www.google.com/maps/search/?api=1&query=12.960000,79.949000")
    assert f"https://cg.example/track/{p['event_id']}?k=" in c["msg"]
    # one ambulance offer, not one per copy
    offers = [e for e in client.get("/api/log").json() if e["kind"] == "offer" and e["text"].startswith("Notified")]
    assert len(offers) == 1


def test_no_profile_means_no_push(client, notifier, sender):
    client.post("/api/incidents", json=payload(device_id="CU-9999", event_id="abcd0001"))
    assert notifier.flush() and sender.calls == []


def test_false_alarm_sends_cancelled_with_same_event_id_and_frees_unit(client, notifier, sender):
    p = payload()
    inc = client.post("/api/incidents", json=p).json()
    client.post(f"/api/incidents/{p['event_id']}/assign", json={"unit_id": inc["offer_unit"] or inc["suggested_unit"]})
    r = client.post(f"/api/incidents/{p['event_id']}/status", json={"status": "false_alarm"})
    assert r.status_code == 200 and r.json()["status"] == "false_alarm"
    assert notifier.flush()
    assert sender.kinds() == ["ALERT", "CANCELLED"]
    assert p["event_id"] in sender.calls[1]["msg"]
    assert all(u["incident"] != p["event_id"] for u in client.get("/api/fleet").json())
    # marking it again sends nothing more; it cannot be reassigned
    client.post(f"/api/incidents/{p['event_id']}/status", json={"status": "false_alarm"})
    assert notifier.flush() and len(sender.calls) == 2
    uid = client.get("/api/fleet").json()[0]["id"]
    assert client.post(f"/api/incidents/{p['event_id']}/assign", json={"unit_id": uid}).status_code == 409


def test_slow_network_never_delays_dispatch(hosp_csv, tmp_path):  # noqa: F811
    slow = FakeSender(delay=1.5)
    ice = IceStore(tmp_path / "ice.json")
    ice.put(VEH, PROFILE)
    n = Notifier(ice, sender=slow, secret=b"k" * 32, retry_wait_s=0)
    c = TestClient(create_app(hosp_csv, router=no_net_router, notifier=n))
    t0 = time.perf_counter()
    inc = c.post("/api/incidents", json=payload()).json()
    assert time.perf_counter() - t0 < 1.0
    assert inc["offer_unit"]                      # the ambulance was already offered
    assert n.flush(5) and len(slow.calls) == 1


def test_failed_delivery_is_retried_then_logged(tmp_path):
    bad = FakeSender(fail=True)
    ice = IceStore(tmp_path / "ice.json")
    ice.put(VEH, PROFILE)
    n = Notifier(ice, sender=bad, secret=b"k" * 32, retry_wait_s=0)
    assert n.alert({"event_id": "e1", "vehicle_id": VEH, "severity": "RED", "lat": 1.0, "lon": 2.0})
    assert n.flush()
    assert len(bad.calls) == 3 and n.status("e1")[0]["state"] == "failed"


def test_gps_fix_flag_and_no_fix_alert_text(client, notifier, sender):
    p = payload(lat=None, lon=None, fix_age_s=None, flags=["no_fix", "speed_unknown"])
    inc = client.post("/api/incidents", json=p).json()
    assert inc["gps_fix"] is False
    assert any("GPS_FIX=false" in n for n in inc["recommendation"]["notes"])
    assert notifier.flush() and "NO GPS FIX" in sender.calls[0]["msg"] and "Click" not in sender.calls[0]["headers"]
    ok = client.post("/api/incidents", json=payload(event_id="feed0002", epoch=1797000099)).json()
    assert ok["gps_fix"] is True


# ------------------------------------------------------------------ tracking page and contact
def test_tracking_page_needs_the_token_and_hides_controls(client, notifier):
    p = payload()
    client.post("/api/incidents", json=p)
    eid = p["event_id"]
    tok = track_token(eid, notifier.secret)
    assert client.get(f"/track/{eid}").status_code == 404
    assert client.get(f"/track/{eid}?k=wrong").status_code == 404
    page = client.get(f"/track/{eid}?k={tok}")
    assert page.status_code == 200 and "live status" in page.text
    d = client.get(f"/api/track/{eid}?k={tok}").json()
    assert d["severity"] == "RED" and d["jitsi_url"].startswith("https://meet.jit.si/crash-")
    assert d["maps_url"] and "ice" not in d and "blood_group" not in str(d)   # medical details stay with the dispatcher
    c = client.get(f"/api/incidents/{eid}/contact").json()
    assert c["ice"]["blood_group"] == "O+" and c["ice_tel"] == "tel:+919000000000"
    assert c["track_url"].endswith(f"?k={tok}")


def test_ice_api_roundtrip(client):
    assert client.put("/api/ice/VEH-CHN-01", json={"name": ""}).status_code == 400
    assert client.put("/api/ice/VEH-CHN-01", json={"name": "Ravi", "ntfy_topic": "cg-ravi-123"}).status_code == 400
    assert client.put("/api/ice/VEH-CHN-01", json={"name": "Ravi", "ntfy_topic": "cg-ravi-123",
                                                   "consent": True}).status_code == 200
    assert client.get("/api/ice/VEH-CHN-01").json()["consent_at"]
    assert client.get("/api/ice/VEH-CHN-01").json()["name"] == "Ravi"
    assert client.delete("/api/ice/VEH-CHN-01").json()["deleted"] is True
    assert client.get("/api/ice/VEH-CHN-01").status_code == 404


def test_trauma_labels_are_honest(hosp_csv):  # noqa: F811
    labels = {h.name: h.to_dict()["trauma_label"] for h in load_hospitals(hosp_csv)}
    assert labels["Verified Trauma Centre"] == "TRAUMA: VERIFIED"
    assert labels["Medical College"] == "TRAUMA: UNVERIFIED (name hint only)"
    assert labels["Near Clinic"] == "TRAUMA: UNVERIFIED"


# ------------------------------------------------------------------ digital twin
class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def world():
    clk = Clock()
    w = World(seed=3, clock=clk)
    w.set_paused(True)
    w.clk = clk
    return w


def step(w, seconds, dt=0.5):
    end = w.clk.t + seconds
    while w.clk.t < end:
        w.clk.t += dt
        w.tick()


def crash(w, kind):
    u = next(u for u in w.units.values() if u.city == "Chennai" and not u.incident_id)
    win = S.make_window(kind, np.random.default_rng(1), belts_frac=1.0, occupants=1, speed_before=50.0)
    return w.create_incident(u, win, "auto", truth=kind)


def twin_family(world, tmp_path, sender):
    from dashboard.twin import Twin
    ice = IceStore(tmp_path / "ice.json")
    n = Notifier(ice, sender=sender, secret=b"k" * 32, retry_wait_s=0)
    Twin(world, n)
    return ice, n


def test_twin_alert_cancel_and_false_alarm_family_messages(world, tmp_path, sender):
    ice, n = twin_family(world, tmp_path, sender)
    inc = crash(world, "severe_crash")
    ice.put(inc["unit_id"], PROFILE)
    assert inc["gps_fix"] in (True, False) and inc["peak_g"] > 0 and inc["delta_v_kmh"] >= 0
    step(world, CANCEL_S + 1)
    assert inc["status"] == "dispatched"
    a = world.ambulances[inc["ambulance_id"]]
    assert world.false_alarm(inc["id"], "dispatcher")
    assert inc["status"] == "false_alarm" and a["status"] == "available" and a["incident"] is None
    assert not world.false_alarm(inc["id"], "dispatcher")
    assert n.flush() and sender.kinds() == ["ALERT", "CANCELLED"]


def test_twin_cancel_during_window_sends_nothing(world, tmp_path, sender):
    ice, n = twin_family(world, tmp_path, sender)
    inc = crash(world, "severe_crash")
    ice.put(inc["unit_id"], PROFILE)
    step(world, 2)
    assert world.cancel(inc["id"], "occupant")
    step(world, CANCEL_S)
    assert n.flush() and sender.calls == []


def test_twin_reassign_ambulance_and_hospital(world):
    inc = crash(world, "severe_crash")
    step(world, CANCEL_S + 1)
    old = inc["ambulance_id"]
    free = next(a for a in world.ambulances.values() if a["city"] == "Chennai" and a["status"] == "available")
    assert world.reassign(inc["id"], "dispatcher", ambulance_id=free["id"]) is None
    assert inc["ambulance_id"] == free["id"] and world.ambulances[old]["incident"] is None
    assert world.stats["dispatched"] == 1                         # an override is not a second dispatch
    inc2 = crash(world, "moderate_crash")
    step(world, CANCEL_S + 1)
    assert "busy" in world.reassign(inc["id"], "dispatcher", ambulance_id=inc2["ambulance_id"])
    other = next(h for h in world.hospitals["Chennai"] if h["id"] != inc["hospital_id"])
    assert world.reassign(inc["id"], "dispatcher", hospital_id=other["id"]) is None
    assert inc["hospital_id"] == other["id"]
    assert "not in" in world.reassign(inc["id"], "dispatcher", hospital_id="MUM-H1")


def test_twin_dispatcher_routes(tmp_path, sender):
    n = Notifier(IceStore(tmp_path / "ice.json"), sender=sender, secret=b"k" * 32)
    with TestClient(create_app(notifier=n)) as c:
        c.post("/api/twin/settings", json={"paused": True})
        iid = c.post("/api/simulate/crash", json={"city": "Chennai", "kind": "severe_crash"}).json()["id"]
        assert c.post(f"/api/twin/incidents/{iid}/assign", json={"hospital_id": "CHN-H1"}).status_code == 409  # still in window
        assert c.get(f"/api/incidents/{iid}/contact").json()["jitsi_url"].startswith("https://meet.jit.si/")
        tok = track_token(iid, n.secret)
        assert c.get(f"/api/track/{iid}?k={tok}").json()["simulated"] is True
        assert c.post(f"/api/twin/incidents/{iid}/false_alarm").status_code == 200
        assert c.post(f"/api/twin/incidents/{iid}/false_alarm").status_code == 409
        assert c.post("/api/twin/incidents/INC-99999/false_alarm").status_code == 404


def test_ntfy_payload_is_json_and_keeps_commas_in_urls(monkeypatch):
    import json as _json
    import urllib.request as ur

    from dashboard.notify import ntfy_post
    seen = {}

    class Resp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_open(req, timeout):
        seen["url"], seen["body"], seen["headers"] = req.full_url, _json.loads(req.data), dict(req.headers)
        return Resp()
    monkeypatch.setattr(ur, "urlopen", fake_open)
    maps = "https://www.google.com/maps/search/?api=1&query=12.970000,80.210000"
    assert ntfy_post("https://ntfy.sh", "t1", "hello", {"Title": "CRASH", "Priority": "urgent", "Tags": "a,b",
                     "Click": maps, "Actions": [("Track", "https://x/track/1?k=2"), ("Map", maps)]}) == 200
    b = seen["body"]
    assert seen["url"] == "https://ntfy.sh/" and b["topic"] == "t1" and b["priority"] == 5
    assert b["actions"][1]["url"] == maps and b["click"] == maps and b["tags"] == ["a", "b"]


def test_default_push_carries_no_personal_data(tmp_path):
    """Public ntfy.sh topics can be read by anyone who guesses the name: no name, vehicle or place in the push."""
    s = FakeSender()
    ice = IceStore(tmp_path / "ice.json")
    ice.put(VEH, PROFILE)
    n = Notifier(ice, sender=s, secret=b"k" * 32, public_url="https://cg.example", retry_wait_s=0)
    assert n.detail == "minimal"
    assert n.alert({"event_id": "e9", "vehicle_id": VEH, "severity": "RED", "lat": 12.96, "lon": 79.949,
                    "gps_fix": True, "vehicle_label": "CU-0001 (car)"})
    assert n.flush()
    c = s.calls[0]
    text = c["msg"] + json.dumps(c["headers"], default=str)
    for leak in ("Asha", VEH, "12.96", "79.94", "google.com/maps", "O+", "90000"):
        assert leak not in text
    assert "https://cg.example/track/e9?k=" in c["msg"] and c["headers"]["Click"].startswith("https://cg.example/track/")


def test_token_protected_ntfy_server_gets_full_detail(tmp_path):
    n = Notifier(IceStore(tmp_path / "ice.json"), sender=FakeSender(), secret=b"k" * 32, token="tk_x", start=False)
    assert n.detail == "full"
