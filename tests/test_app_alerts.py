"""Crash alerts to the CrashGuard phone app: one shared topic, one push per crash, a follow-up when cancelled."""
import pytest
from fastapi.testclient import TestClient

from dashboard.app import create_app
from dashboard.notify import APP_SIM_PER_MIN, IceStore, Notifier
from test_dashboard import hosp_csv, no_net_router, payload  # noqa: F401
from test_family import FakeSender


@pytest.fixture
def sender():
    return FakeSender()


@pytest.fixture
def notifier(tmp_path, sender, monkeypatch):
    monkeypatch.setenv("CS_APP_ALERTS_FILE", str(tmp_path / "app.txt"))
    return Notifier(IceStore(tmp_path / "ice.json"), sender=sender, secret=b"k" * 32,
                    public_url="https://cg.example", retry_wait_s=0)


@pytest.fixture
def client(hosp_csv, notifier):  # noqa: F811
    return TestClient(create_app(hosp_csv, router=no_net_router, notifier=notifier, background=False))


def test_nothing_is_sent_until_a_phone_is_set_up(client, notifier, sender):
    client.post("/api/incidents", json=payload())
    assert notifier.flush() and sender.calls == []


def test_one_push_per_crash_then_a_cancel(client, notifier, sender):
    code = client.post("/api/app-alerts/code").json()["code"]
    assert notifier.app_code() == code and notifier.app_file.read_text() == code     # same code after a restart
    p = payload(severity="RED")
    client.post("/api/incidents", json=p)
    client.post("/api/incidents", json=p)                      # a retry from the unit
    assert notifier.flush() and len(sender.calls) == 1
    c = sender.calls[0]
    assert c["topic"] == code and c["headers"]["Title"] == "Crash: SEVERE"
    assert f"event_{p['event_id']}" in c["headers"]["Tags"]
    assert p["device_id"] not in c["msg"] + c["headers"]["Title"]       # public topic: no vehicle id
    client.post(f"/api/incidents/{p['event_id']}/status", json={"status": "false_alarm"})
    assert notifier.flush() and sender.calls[-1]["headers"]["Title"] == "Crash alert cancelled"


def test_no_dead_link_when_the_dashboard_is_only_on_this_pc(notifier, sender):
    notifier.app_code()
    notifier.app_alert("a", "RED", simulated=False)
    notifier.public_url = "http://localhost:8000"
    notifier.app_alert("b", "RED", simulated=False)
    assert notifier.flush()
    assert sender.calls[0]["headers"]["Click"].startswith("https://cg.example/track/a?k=")
    assert "Click" not in sender.calls[1]["headers"] and "on the dashboard" in sender.calls[1]["msg"]


def test_simulated_crashes_are_labelled_and_limited(notifier, sender):
    notifier.app_code()
    sent = [notifier.app_alert(f"sim{i}", "RED", simulated=True) for i in range(APP_SIM_PER_MIN + 3)]
    assert sum(sent) == APP_SIM_PER_MIN
    assert notifier.app_alert("real", "RED", simulated=False)           # a real unit is never limited
    assert notifier.flush() and sender.calls[0]["headers"]["Title"].startswith("SIMULATED")


def test_twin_rings_phones_only_for_crashes_a_person_started(client, notifier, sender):
    notifier.app_code()
    w = client.app.state.twin.world
    by_hand = client.post("/api/simulate/crash", json={"kind": "severe_crash"}).json()["id"]
    background = w.simulate_crash(kind="severe_crash")["id"]
    for eid in (by_hand, background):
        inc = w.incidents[eid]
        inc["status"] = "alert"
        w.emit({"type": "incident_updated", "id": eid, "changes": {"status": "alert"}, "timeline": []})
    assert notifier.flush() and len(sender.calls) == 1
    assert f"event_{by_hand}" in sender.calls[0]["headers"]["Tags"]


def test_phone_page_qr_and_test_alert(client, notifier, sender):
    assert "Alert code" in client.get("/phone").text
    assert client.get("/api/app-alerts/qr.svg").headers["content-type"] == "image/svg+xml"
    client.post("/api/app-alerts/test")
    assert notifier.flush() and sender.calls[0]["headers"]["Title"] == "Test alert"
