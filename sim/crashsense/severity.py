"""Impact window measurement and GREEN/YELLOW/RED severity.

HEURISTIC. Thresholds are calibrated to the idea behind the CDC field-triage / AACN
work (alert when the estimated risk of severe injury is about 20% or more). That work
used car crash data. It is NOT validated for two-wheelers or trucks. See docs/ASSUMPTIONS.md.
"""
from __future__ import annotations

import math

G = 9.80665
CLOSE_G = 1.5            # window closes when filtered SMV stays below this...
CLOSE_HOLD_S = 0.05      # ...for 50 ms
MAX_WINDOW_S = 0.30      # or after 300 ms
MPU_CLIP_G = 15.5        # MPU6050 full scale is +-16 g; treat >= 15.5 g as clipped

# ASSUMPTION: severity thresholds (km/h, g). Starting values, not validated.
RED_DV_KMH = 30.0        # stand-in for the AACN ~20% ISS15+ risk band in frontal car crashes
RED_PEAK_G = 20.0
RED_MULTI_DV_KMH = 20.0
YELLOW_DV_KMH = 15.0
YELLOW_PEAK_G = 8.0


def pick_accel(mpu, highg):
    """Use the ADXL375 (+-200 g) sample when any MPU6050 axis is clipped."""
    if any(abs(v) >= MPU_CLIP_G for v in mpu):
        return tuple(highg), True
    return tuple(mpu), False


class ImpactWindow:
    """Integrates horizontal acceleration only while the impact lasts (Delta-V)."""

    def __init__(self, fs: float):
        self.fs = fs
        self.dt = 1.0 / fs
        self.vx = self.vy = 0.0
        self.peak_g = 0.0
        self.peak_xy = (0.0, 0.0)
        self.n_samples = 0
        self.n_above = 0      # samples with filtered SMV above the profile threshold
        self._low_n = 0
        self.closed = False

    def add(self, lin_acc, filtered_smv: float, threshold_g: float | None = None) -> None:
        if self.closed:
            return
        ax, ay, az = lin_acc
        self.vx += ax * G * self.dt
        self.vy += ay * G * self.dt
        m = math.sqrt(ax * ax + ay * ay + az * az)
        if m > self.peak_g:
            self.peak_g = m
            self.peak_xy = (ax, ay)
        if threshold_g is not None and filtered_smv >= threshold_g:
            self.n_above += 1
        self.n_samples += 1
        self._low_n = self._low_n + 1 if filtered_smv < CLOSE_G else 0
        if self._low_n >= int(round(CLOSE_HOLD_S * self.fs)) or self.n_samples >= int(round(MAX_WINDOW_S * self.fs)):
            self.closed = True

    @property
    def delta_v_kmh(self) -> float:
        return math.hypot(self.vx, self.vy) * 3.6

    @property
    def direction(self) -> str:
        """Where the impact came from. Axes: x forward, y left.
        Frontal impact decelerates the vehicle (-x). A hit on the right pushes it left (+y)."""
        ax, ay = self.peak_xy
        if abs(ax) >= abs(ay):
            return "F" if ax < 0 else "B"
        return "R" if ay > 0 else "L"


def classify(peak_g: float, delta_v_kmh: float, rollover: bool, impacts: int,
             manual_sos: bool, rider_down: bool = False) -> str:
    if (delta_v_kmh >= RED_DV_KMH or peak_g >= RED_PEAK_G or rollover
            or (impacts >= 2 and delta_v_kmh >= RED_MULTI_DV_KMH)):
        return "RED"
    # ASSUMPTION: a two-wheeler rider who fell and is not moving needs care -> at least YELLOW
    if delta_v_kmh >= YELLOW_DV_KMH or peak_g >= YELLOW_PEAK_G or rider_down:
        return "YELLOW"
    return "GREEN"  # includes manual SOS with no impact data
