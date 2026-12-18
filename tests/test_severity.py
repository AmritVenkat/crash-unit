import math

import pytest

from crashsense.severity import ImpactWindow, classify, pick_accel

G = 9.80665
FS = 200.0


@pytest.mark.parametrize(
    "peak,dv,roll,n,sos,down,expected",
    [
        (5.0, 10.0, False, 1, False, False, "GREEN"),
        (7.99, 14.99, False, 1, False, False, "GREEN"),
        (8.0, 5.0, False, 1, False, False, "YELLOW"),
        (5.0, 15.0, False, 1, False, False, "YELLOW"),
        (19.9, 29.9, False, 1, False, False, "YELLOW"),
        (20.0, 5.0, False, 1, False, False, "RED"),
        (5.0, 30.0, False, 1, False, False, "RED"),
        (5.0, 5.0, True, 1, False, False, "RED"),
        (5.0, 20.0, False, 2, False, False, "RED"),
        (5.0, 19.9, False, 2, False, False, "YELLOW"),
        (0.0, 0.0, False, 0, True, False, "GREEN"),
        (3.0, 2.0, False, 1, False, True, "YELLOW"),  # rider down floors at YELLOW
    ],
)
def test_classify_boundaries(peak, dv, roll, n, sos, down, expected):
    assert classify(peak, dv, roll, n, sos, down) == expected


def _run_pulse(ax_peak_g, ay_peak_g, dur_s, tail_s=0.0, tail_g=0.0):
    w = ImpactWindow(FS)
    n = int(dur_s * FS)
    for i in range(n):
        s = math.sin(math.pi * (i + 0.5) / n)
        w.add((ax_peak_g * s, ay_peak_g * s, 0.0), filtered_smv=abs(ax_peak_g * s) + abs(ay_peak_g * s) + 2.0)
    for _ in range(int(tail_s * FS)):
        if w.closed:
            break
        w.add((tail_g, 0.0, 0.0), filtered_smv=0.5)
    return w


def test_delta_v_half_sine_matches_theory():
    peak, dur = 20.0, 0.08
    w = _run_pulse(-peak, 0.0, dur, tail_s=1.0)
    expected = 2 / math.pi * peak * G * dur * 3.6
    assert w.closed
    assert abs(w.delta_v_kmh - expected) / expected < 0.03
    assert w.peak_g == pytest.approx(peak, rel=0.02)


def test_delta_v_only_over_window():
    w1 = _run_pulse(-20.0, 0.0, 0.08, tail_s=0.5, tail_g=0.0)
    w2 = _run_pulse(-20.0, 0.0, 0.08, tail_s=0.5, tail_g=1.0)  # 1 g bias after pulse
    # window closes 50 ms after pulse; bias may add at most 50 ms * 1 g
    assert abs(w2.delta_v_kmh - w1.delta_v_kmh) < 0.05 * G * 3.6 + 1e-6


def test_window_max_length_300ms():
    w = ImpactWindow(FS)
    for _ in range(200):
        if w.closed:
            break
        w.add((-5.0, 0.0, 0.0), filtered_smv=5.0)
    assert w.closed
    assert w.n_samples == int(0.3 * FS)


def test_direction_bins():
    # frontal impact: vehicle decelerates -> -x
    assert _run_pulse(-15, 0, 0.05, 0.2).direction == "F"
    assert _run_pulse(15, 0, 0.05, 0.2).direction == "B"
    # struck on the right side -> pushed left -> +y
    assert _run_pulse(0, 15, 0.05, 0.2).direction == "R"
    assert _run_pulse(0, -15, 0.05, 0.2).direction == "L"


def test_severity_uses_highg_when_mpu_clips():
    acc, used = pick_accel(mpu=(16.0, 0.3, 1.0), highg=(42.0, 0.4, 1.1))
    assert used is True and acc == (42.0, 0.4, 1.1)
    acc, used = pick_accel(mpu=(3.0, 0.3, 1.0), highg=(3.2, 0.4, 1.1))
    assert used is False and acc == (3.0, 0.3, 1.0)
