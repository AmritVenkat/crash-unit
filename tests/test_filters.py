import math

import numpy as np

from crashsense.filters import AutoZero, Biquad, Orientation, smv
from crashsense.ringbuffer import RingBuffer

FS = 200.0


def test_smv_known_values():
    assert smv(3.0, 4.0, 0.0) == 5.0
    assert smv(0.0, 0.0, 0.0) == 0.0


def test_butterworth_attenuates_100hz_passes_5hz():
    lp_hi = Biquad.lowpass(50.0, FS)
    lp_lo = Biquad.lowpass(50.0, FS)
    hi = [lp_hi.step(math.sin(2 * math.pi * 99.0 * n / FS)) for n in range(2000)]
    lo = [lp_lo.step(math.sin(2 * math.pi * 5.0 * n / FS)) for n in range(2000)]
    assert max(abs(x) for x in hi[1000:]) < 0.3
    assert max(abs(x) for x in lo[1000:]) > 0.95


def test_autozero_only_when_stationary():
    az = AutoZero(FS)
    acc, gyro = (0.0, 0.0, 1.0), (0.3, -0.2, 0.1)
    for _ in range(int(10 * FS)):
        assert az.update(acc, gyro, 10.0) is False
    assert not az.calibrated
    done = [az.update(acc, gyro, 0.0) for _ in range(int(5.1 * FS))]
    assert any(done)
    assert az.calibrated
    assert np.allclose(az.gravity, [0, 0, 1], atol=1e-6)
    assert np.allclose(az.gyro_bias, [0.3, -0.2, 0.1], atol=1e-6)


def test_autozero_interrupted_by_motion_restarts():
    az = AutoZero(FS)
    for _ in range(int(4 * FS)):
        az.update((0, 0, 1), (0, 0, 0), 0.0)
    az.update((0, 0, 1), (0, 0, 0), 20.0)
    assert not az.calibrated


def test_autozero_without_gps_uses_stillness():
    az = AutoZero(FS)
    done = [az.update((0.0, 0.01, 1.0), (0.9, -0.4, 0.2), None) for _ in range(int(5.1 * FS))]
    assert any(done) and az.calibrated
    assert np.allclose(az.gyro_bias, [0.9, -0.4, 0.2], atol=1e-6)


def test_autozero_without_gps_rejects_motion():
    az = AutoZero(FS)
    for i in range(int(10 * FS)):
        shake = 0.2 * math.sin(2 * math.pi * 3 * i / FS)  # vehicle moving: accel varies
        az.update((shake, 0.0, 1.0 + shake), (5.0, 0.0, 0.0), None)
    assert not az.calibrated


def _tilted_gravity(deg):
    r = math.radians(deg)
    return (0.0, math.sin(r), math.cos(r))


def test_gravity_removed_level_and_tilted():
    for deg in (0.0, 30.0):
        g = _tilted_gravity(deg)
        o = Orientation(FS)
        o.reset(g, g)
        for _ in range(400):
            o.update(g, (0, 0, 0))
        lin = o.remove_gravity(g)
        assert np.linalg.norm(lin) < 0.05
        assert abs(o.tilt_deg - 0.0) < 1.0


def test_tilt_tracks_roll_from_gyro():
    o = Orientation(FS)
    o.reset((0, 0, 1), (0, 0, 1))
    rate = 90.0  # deg/s about x, for 1 s -> 90 deg
    for n in range(int(FS)):
        phi = math.radians(rate * (n + 1) / FS)
        o.update((0.0, math.sin(phi), math.cos(phi)), (rate, 0, 0))
    assert abs(o.tilt_deg - 90.0) < 5.0


def test_ringbuffer_keeps_last_10s():
    rb = RingBuffer(seconds=10, fs=FS)
    for i in range(2500):
        rb.push(i)
    snap = rb.snapshot()
    assert len(snap) == 2000
    assert snap[0] == 500 and snap[-1] == 2499
