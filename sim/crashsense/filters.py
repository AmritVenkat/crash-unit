"""Signal conditioning: SMV, low-pass, stationary auto-zero, orientation / gravity removal.

Pure-Python floats on purpose: firmware/src/filters.cpp mirrors this file line by line,
and the shared test vectors (tests/vectors) check that both give the same events.
Units: acceleration in g, angular rate in deg/s, time in s.
"""
from __future__ import annotations

import math

STATIONARY_KMH = 0.5   # ASSUMPTION: GPS speed below this counts as "stopped"
STATIONARY_WAIT_S = 3.0  # wait before sampling, so the vehicle has settled
AVERAGE_S = 2.0          # averaging window for gravity + gyro bias
COMP_ALPHA = 0.98        # complementary filter weight on the gyro path
ACC_TRUST_LO, ACC_TRUST_HI = 0.85, 1.15  # use accel for tilt only when |a| is near 1 g
# Fallback when GPS speed is unknown (no fix yet, tunnel, dataset without GPS): treat a sample as
# "still" when |a| is within 0.03 g of 1 g and every gyro axis reads below 3 deg/s. ASSUMPTION.
STILL_ACC_G = 0.03
STILL_GYRO_DPS = 3.0


def smv(ax: float, ay: float, az: float) -> float:
    """Signal magnitude vector."""
    return math.sqrt(ax * ax + ay * ay + az * az)


class Biquad:
    """Direct-form-I biquad. lowpass() gives a 2nd-order Butterworth (Q = 1/sqrt 2),
    RBJ audio-EQ-cookbook coefficients. Stand-in for the SAE J211 CFC-60 idea, not CFC-compliant."""

    def __init__(self, b0, b1, b2, a1, a2):
        self.b0, self.b1, self.b2, self.a1, self.a2 = b0, b1, b2, a1, a2
        self.x1 = self.x2 = self.y1 = self.y2 = 0.0

    @classmethod
    def lowpass(cls, fc_hz: float, fs_hz: float) -> "Biquad":
        w0 = 2.0 * math.pi * fc_hz / fs_hz
        cw, sw = math.cos(w0), math.sin(w0)
        alpha = sw / (2.0 * (1.0 / math.sqrt(2.0)))
        a0 = 1.0 + alpha
        return cls((1.0 - cw) / 2.0 / a0, (1.0 - cw) / a0, (1.0 - cw) / 2.0 / a0,
                   -2.0 * cw / a0, (1.0 - alpha) / a0)

    def step(self, x: float) -> float:
        y = self.b0 * x + self.b1 * self.x1 + self.b2 * self.x2 - self.a1 * self.y1 - self.a2 * self.y2
        self.x2, self.x1 = self.x1, x
        self.y2, self.y1 = self.y1, y
        return y


class AutoZero:
    """Learns the gravity vector and gyro bias while GPS says the vehicle is stopped."""

    def __init__(self, fs: float):
        self.fs = fs
        self.calibrated = False
        self.gravity = (0.0, 0.0, 1.0)
        self.gyro_bias = (0.0, 0.0, 0.0)
        self._still_n = 0
        self._acc_sum = [0.0, 0.0, 0.0]
        self._gyr_sum = [0.0, 0.0, 0.0]

    def update(self, acc, gyro, gps_speed_kmh) -> bool:
        """Returns True on the sample where a calibration completes."""
        if gps_speed_kmh is None:
            still = (abs(smv(*acc) - 1.0) < STILL_ACC_G
                     and max(abs(gyro[0]), abs(gyro[1]), abs(gyro[2])) < STILL_GYRO_DPS)
        else:
            still = gps_speed_kmh < STATIONARY_KMH
        if not still:
            self._restart()
            return False
        self._still_n += 1
        wait_n = int(STATIONARY_WAIT_S * self.fs)
        avg_n = int(AVERAGE_S * self.fs)
        if self._still_n <= wait_n:
            return False
        for i in range(3):
            self._acc_sum[i] += acc[i]
            self._gyr_sum[i] += gyro[i]
        if self._still_n == wait_n + avg_n:
            self.gravity = tuple(s / avg_n for s in self._acc_sum)
            self.gyro_bias = tuple(s / avg_n for s in self._gyr_sum)
            self.calibrated = True
            self._restart()
            return True
        return False

    def _restart(self):
        self._still_n = 0
        self._acc_sum = [0.0, 0.0, 0.0]
        self._gyr_sum = [0.0, 0.0, 0.0]


def _norm(v):
    n = smv(*v)
    return (v[0] / n, v[1] / n, v[2] / n) if n > 1e-9 else (0.0, 0.0, 1.0)


class Orientation:
    """Tracks the gravity direction in the sensor frame (complementary filter).

    tilt_deg = angle between current gravity direction and the reference (upright)
    direction learned at auto-zero. Covers roll and pitch-over in one number.
    """

    def __init__(self, fs: float):
        self.dt = 1.0 / fs
        self.g_est = (0.0, 0.0, 1.0)
        self.g_ref = (0.0, 0.0, 1.0)
        self.g_mag = 1.0

    def reset(self, g_ref, g_now=None):
        self.g_mag = smv(*g_ref) or 1.0
        self.g_ref = _norm(g_ref)
        self.g_est = _norm(g_now if g_now is not None else g_ref)

    def update(self, acc, gyro_dps):
        # gravity is fixed in the world frame, so in the body frame dv/dt = -w x v
        w = tuple(math.radians(x) for x in gyro_dps)
        g = self.g_est
        cx = w[1] * g[2] - w[2] * g[1]
        cy = w[2] * g[0] - w[0] * g[2]
        cz = w[0] * g[1] - w[1] * g[0]
        pred = (g[0] - cx * self.dt, g[1] - cy * self.dt, g[2] - cz * self.dt)
        m = smv(*acc)
        if ACC_TRUST_LO <= m / self.g_mag <= ACC_TRUST_HI:
            a = (acc[0] / m, acc[1] / m, acc[2] / m)
            pred = tuple(COMP_ALPHA * p + (1.0 - COMP_ALPHA) * q for p, q in zip(pred, a))
        self.g_est = _norm(pred)

    @property
    def tilt_deg(self) -> float:
        d = sum(a * b for a, b in zip(self.g_est, self.g_ref))
        return math.degrees(math.acos(max(-1.0, min(1.0, d))))

    def remove_gravity(self, acc):
        return (acc[0] - self.g_est[0] * self.g_mag,
                acc[1] - self.g_est[1] * self.g_mag,
                acc[2] - self.g_est[2] * self.g_mag)
