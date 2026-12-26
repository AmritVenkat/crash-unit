import json

import pytest

from crashsense.detector import Event
from crashsense.outbox import Outbox
from crashsense.payload import build_payload, event_id
from crashsense.sms import GSM7, decode_sms, encode_sms

EPOCH = 1797000000  # 2026-12-11T... UTC, fixed for tests


def alert(**over):
    d = dict(trigger="auto", profile="car", severity="RED", peak_g=25.34, delta_v_kmh=38.93, direction="F",
             impacts=1, rollover=False, flags=[], t_impact=16.0, t_alert=31.2, lat=12.96, lon=79.948992,
             fix_age_s=0.4, speed_before_kmh=48.0, prebuffer=[None] * 2000)
    d.update(over)
    return Event("ALERT", d["t_alert"], d["severity"], d)


def test_payload_fields_msd_inspired():
    p = build_payload(alert(), "CU-0001", EPOCH)
    for k in ("v", "event_id", "device_id", "ts_utc", "trigger", "vehicle_type", "lat", "lon", "fix_age_s",
              "severity", "delta_v_kmh", "peak_g", "direction", "impacts", "rollover", "flags", "speed_before_kmh"):
        assert k in p, k
    assert p["vehicle_type"] == "car" and p["severity"] == "RED"
    assert p["ts_utc"].endswith("Z")
    assert "prebuffer" not in p
    json.dumps(p)  # serialisable


def test_event_id_deterministic_and_unique():
    assert event_id("CU-0001", EPOCH) == event_id("CU-0001", EPOCH)
    assert event_id("CU-0001", EPOCH) != event_id("CU-0001", EPOCH + 1)
    assert len(event_id("CU-0001", EPOCH)) == 8


def test_payload_no_fix():
    p = build_payload(alert(lat=None, lon=None, fix_age_s=None, flags=["no_fix"]), "CU-0001", EPOCH)
    assert p["lat"] is None and p["lon"] is None and "no_fix" in p["flags"]
    s = encode_sms(p)
    assert "NOFIX" in s
    d = decode_sms(s)
    assert d["lat"] is None and "no_fix" in d["flags"]


def test_sms_round_trip():
    p = build_payload(alert(flags=["power_cut", "high_g_used"]), "CU-0001", EPOCH)
    d = decode_sms(encode_sms(p))
    assert d["event_id"] == p["event_id"]
    assert d["severity"] == "RED" and d["vehicle_type"] == "car"
    assert d["lat"] == pytest.approx(12.96, abs=1e-5) and d["lon"] == pytest.approx(79.94899, abs=1e-5)
    assert d["delta_v_kmh"] == 39 and d["peak_g"] == 25
    assert d["direction"] == "F" and d["impacts"] == 1
    assert set(d["flags"]) == {"power_cut", "high_g_used"}
    assert d["epoch"] == EPOCH


def test_sms_worst_case_fits_160_gsm7():
    p = build_payload(alert(lat=-89.999999, lon=-179.999999, peak_g=199.9, delta_v_kmh=250.0, impacts=99,
                            fix_age_s=99999.0, profile="two_wheeler",
                            flags=["manual_sos", "rollover", "rider_down", "high_g_used", "power_cut",
                                   "speed_unknown", "stale_fix"]), "CU-0001", EPOCH)
    s = encode_sms(p)
    assert len(s) <= 160
    assert all(c in GSM7 for c in s)


def test_sms_crc_failure_rejected():
    s = encode_sms(build_payload(alert(), "CU-0001", EPOCH))
    bad = s.replace(";R;", ";G;")
    with pytest.raises(ValueError):
        decode_sms(bad)
    with pytest.raises(ValueError):
        decode_sms("hello")


class FakeLink:
    def __init__(self, ok_after=0):
        self.calls, self.ok_after = [], ok_after

    def __call__(self, msg):
        self.calls.append(msg)
        return len(self.calls) > self.ok_after


def test_outbox_retry_schedule_and_sms_fallback():
    http, sms = FakeLink(ok_after=10**9), FakeLink()
    ob = Outbox()
    ob.enqueue(build_payload(alert(), "CU-0001", EPOCH))
    times = []
    for t in range(0, 200):
        before = len(http.calls)
        ob.tick(float(t), http, sms)
        if len(http.calls) > before:
            times.append(t)
    assert times[:6] == [0, 5, 15, 35, 75, 135]  # backoff 5, 10, 20, 40, 60 (cap)
    assert len(sms.calls) == 1  # SMS sent once, after the 2nd HTTP failure
    assert sms.calls[0].startswith("CS1;")


def test_outbox_http_success_stops_retries():
    http, sms = FakeLink(ok_after=0), FakeLink()
    ob = Outbox()
    ob.enqueue(build_payload(alert(), "CU-0001", EPOCH))
    for t in range(100):
        ob.tick(float(t), http, sms)
    assert len(http.calls) == 1 and sms.calls == []
    assert ob.pending == 0


def test_outbox_duplicate_suppressed():
    ob = Outbox()
    p = build_payload(alert(), "CU-0001", EPOCH)
    assert ob.enqueue(p) is True
    assert ob.enqueue(dict(p)) is False
    assert ob.pending == 1


def test_outbox_sms_retried_when_no_network():
    http, sms = FakeLink(ok_after=10**9), FakeLink(ok_after=2)
    ob = Outbox()
    ob.enqueue(build_payload(alert(), "CU-0001", EPOCH))
    for t in range(300):
        ob.tick(float(t), http, sms)
    assert len(sms.calls) == 3  # 2 failures, then success, then stop


def test_event_id_with_boot_and_seq_is_unique_without_a_clock():
    # firmware 0.4: uptime 12 s after two different power-ons must not collide
    a = event_id("CG-1A2B3C", 12, boot=7, seq=1)
    b = event_id("CG-1A2B3C", 12, boot=8, seq=1)
    c = event_id("CG-1A2B3C", 12, boot=7, seq=2)
    assert len({a, b, c}) == 3
    assert event_id("CG-1A2B3C", 12) == event_id("CG-1A2B3C", 12, boot=None)   # old form unchanged


# ---- power loss: same drill as test_outbox_saves_before_it_sends_and_recovers in the C++ suite
def test_outbox_saves_before_it_sends_and_recovers():
    order, flash = [], {}

    def save(ob):
        order.append("S")
        flash["blob"] = ob.dump()
        return True

    def http(ok):
        return lambda p: order.append("H") or ok

    a = Outbox()
    a.enqueue(build_payload(alert(), "CU-0001", EPOCH), 100.0)
    a.service(100.0, http(False), lambda t: True, save)
    assert order == ["S", "H"]
    b = Outbox()                       # power lost: only the flash copy is left
    b.restore(flash["blob"])
    assert b.pending == 1
    assert b.enqueue(build_payload(alert(), "CU-0001", EPOCH)) is False      # still de-duplicated
    b.service(0.0, http(True), lambda t: True, save)
    assert order == ["S", "H", "H", "S"]
    c = Outbox()
    c.restore(flash["blob"])
    assert c.pending == 0


def test_outbox_sends_even_if_flash_fails():
    order = []
    ob = Outbox()
    ob.enqueue(build_payload(alert(), "CU-0001", EPOCH))
    ob.service(0.0, lambda p: order.append("H") or False, lambda t: True, lambda o: order.append("x") or False)
    assert order == ["x", "H", "x"]
