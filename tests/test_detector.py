import pytest

from crashsense.config import PROFILES
from crashsense.detector import CANCEL_WINDOW_S, Detector, run_trace
from synth import crash, hard_brake, pothole, speed_bump, unit_drop

FS = 200.0


def kinds(events):
    return [e.kind for e in events]


def only(events, kind):
    found = [e for e in events if e.kind == kind]
    assert len(found) == 1, f"expected one {kind}, got {kinds(events)}"
    return found[0]


CRASHES = {
    "two_wheeler": dict(dv_kmh=25, peak_g=12, fall=True, expected="YELLOW"),
    "car": dict(dv_kmh=40, peak_g=25, fall=False, expected="RED"),
    "truck": dict(dv_kmh=20, peak_g=9, fall=False, expected="YELLOW"),
}


@pytest.mark.parametrize("profile", list(PROFILES))
def test_profile_crash_alerts_after_cancel_window(profile):
    c = CRASHES[profile]
    tr = crash(profile, dv_kmh=c["dv_kmh"], peak_g=c["peak_g"], fall=c["fall"], seed=1)
    ev = run_trace(Detector(profile), tr)
    pre, alert = only(ev, "PRE_ALERT"), only(ev, "ALERT")
    assert alert.severity == c["expected"]
    assert alert.t - pre.t == pytest.approx(CANCEL_WINDOW_S, abs=1.5 / FS)
    assert alert.data["direction"] == "F"
    assert alert.data["impacts"] >= 1


@pytest.mark.parametrize("profile", list(PROFILES))
@pytest.mark.parametrize("maker", [pothole, speed_bump, hard_brake, unit_drop])
def test_non_crash_events_do_not_trigger(profile, maker):
    for seed in range(3):
        tr = maker(profile, seed=seed)
        ev = run_trace(Detector(profile), tr)
        assert "PRE_ALERT" not in kinds(ev) and "ALERT" not in kinds(ev), (maker.__name__, seed)


@pytest.mark.parametrize("profile", list(PROFILES))
def test_deep_pothole_rejected_by_dv_or_roll_chain(profile):
    for seed in range(3):
        det = Detector(profile)
        ev = run_trace(det, pothole(profile, seed=seed, deep=True))
        assert "PRE_ALERT" not in kinds(ev)
        reason = "no fall" if profile == "two_wheeler" else "impact ignored: dV"
        assert any(reason in line for line in det.log), det.log


def test_two_wheeler_needs_roll_and_inactivity():
    tr = crash("two_wheeler", dv_kmh=20, peak_g=10, fall=False, seed=2)
    ev = run_trace(Detector("two_wheeler"), tr)
    assert "ALERT" not in kinds(ev)


def test_two_wheeler_fall_without_spike_still_alerts():
    # low-side slide: no big impact spike, bike ends on its side and rider does not move
    tr = crash("two_wheeler", dv_kmh=4, peak_g=2.5, fall=True, seed=3)
    ev = run_trace(Detector("two_wheeler"), tr)
    a = only(ev, "ALERT")
    assert a.severity == "YELLOW"  # rider-down floor
    assert "rider_down" in a.data["flags"]


def test_two_wheeler_bike_picked_up_no_alert():
    # after the fall the bike keeps rotating (rider lifting / pushing it): no rider-down alert
    tr = crash("two_wheeler", dv_kmh=25, peak_g=12, fall=True, seed=1)
    for s in tr.samples:
        if 17.5 < s.t < 40.0:
            s.gx += 25.0 * (1 if int(s.t * 2) % 2 else -1)
    ev = run_trace(Detector("two_wheeler"), tr)
    assert "PRE_ALERT" not in kinds(ev)


def test_inactivity_ignores_gravity_error():
    # accelerometer misreads gravity while lying (as in the Boubezoul dataset), gyro shows stillness
    tr = crash("two_wheeler", dv_kmh=25, peak_g=12, fall=True, seed=1)
    for s in tr.samples:
        if s.t > 17.2:
            s.ay *= 0.1
            s.hay *= 0.1
    ev = run_trace(Detector("two_wheeler"), tr)
    assert "ALERT" in kinds(ev)


def test_cancel_within_window():
    tr = crash("car", dv_kmh=40, peak_g=25, seed=1)
    pre_t = only(run_trace(Detector("car"), tr), "PRE_ALERT").t
    ev = run_trace(Detector("car"), tr, buttons=[(pre_t + 5.0, "cancel")])
    assert "CANCELLED" in kinds(ev)
    assert "ALERT" not in kinds(ev)


def test_cancel_after_timeout_ignored():
    tr = crash("car", dv_kmh=40, peak_g=25, seed=1)
    pre_t = only(run_trace(Detector("car"), tr), "PRE_ALERT").t
    det = Detector("car")
    ev = run_trace(det, tr, buttons=[(pre_t + CANCEL_WINDOW_S + 1.0, "cancel")])
    assert "ALERT" in kinds(ev) and "CANCELLED" not in kinds(ev)
    assert any("cancel ignored" in line for line in det.log)


def test_sos_during_window_sends_now():
    tr = crash("car", dv_kmh=40, peak_g=25, seed=1)
    pre_t = only(run_trace(Detector("car"), tr), "PRE_ALERT").t
    ev = run_trace(Detector("car"), tr, buttons=[(pre_t + 2.0, "sos")])
    a = only(ev, "ALERT")
    assert a.t == pytest.approx(pre_t + 2.0, abs=1.5 / FS)
    assert "manual_sos" in a.data["flags"]
    assert a.severity == "RED"  # impact data kept


def test_sos_when_idle_is_green_manual():
    tr = hard_brake("car", seed=0)
    ev = run_trace(Detector("car"), tr, buttons=[(20.0, "sos")])
    a = only(ev, "ALERT")
    assert a.severity == "GREEN"
    assert a.data["trigger"] == "manual"


def test_power_cut_flag():
    tr = crash("car", dv_kmh=40, peak_g=25, seed=1, power_cut_after_s=0.5)
    a = only(run_trace(Detector("car"), tr), "ALERT")
    assert "power_cut" in a.data["flags"]
    tr = crash("car", dv_kmh=40, peak_g=25, seed=1)
    a = only(run_trace(Detector("car"), tr), "ALERT")
    assert "power_cut" not in a.data["flags"]


def test_alert_includes_10s_prebuffer():
    tr = crash("car", dv_kmh=40, peak_g=25, seed=1)
    a = only(run_trace(Detector("car"), tr), "ALERT")
    assert len(a.data["prebuffer"]) == int(10 * FS)


def test_car_rollover_is_red_with_flag():
    tr = crash("car", dv_kmh=12, peak_g=6, rollover=True, seed=4)
    a = only(run_trace(Detector("car"), tr), "ALERT")
    assert a.data["rollover"] is True
    assert a.severity == "RED"


def test_truck_rollover_at_lower_angle():
    tr = crash("truck", dv_kmh=10, peak_g=5, rollover=True, seed=4)
    a = only(run_trace(Detector("truck"), tr), "ALERT")
    assert a.data["rollover"] is True


def test_multi_impact_count():
    tr = crash("car", dv_kmh=25, peak_g=15, seed=5, second_impact_after_s=1.5)
    a = only(run_trace(Detector("car"), tr), "ALERT")
    assert a.data["impacts"] == 2
    assert a.severity == "RED"  # 2 impacts and dv >= 20


def test_no_fix_flag():
    tr = crash("car", dv_kmh=40, peak_g=25, seed=1, gps_fix=False)
    a = only(run_trace(Detector("car"), tr), "ALERT")
    assert "no_fix" in a.data["flags"] and a.data["lat"] is None


def test_mpu_clipping_switches_to_highg():
    tr = crash("car", dv_kmh=60, peak_g=45, seed=6)
    a = only(run_trace(Detector("car"), tr), "ALERT")
    assert "high_g_used" in a.data["flags"]
    assert a.data["peak_g"] > 30
