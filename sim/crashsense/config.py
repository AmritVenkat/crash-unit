"""Vehicle profiles and detector constants.

Every number here is an ASSUMPTION (a starting value chosen by reasoning, not by test).
firmware/include/profiles.h must hold the same values; tests/test_vectors_gen.py checks it.
"""
from __future__ import annotations

from dataclasses import dataclass

FS = 200.0                 # fused sample rate, Hz
LPF_HZ = 50.0              # SMV low-pass cut-off
ARM_G = 1.5                # filtered SMV that opens (arms) an impact window
CANCEL_WINDOW_S = 15.0     # occupant can cancel during this time (buzzer + LED)
PREBUFFER_S = 10.0         # pre-crash ring buffer length
MOVING_KMH = 5.0           # speed gate: vehicle must have moved at >= this...
MOVING_RECENT_S = 5.0      # ...within the last 5 s, else impacts/tilts are ignored (parked, unit dropped)
MULTI_IMPACT_S = 5.0       # a new impact within 5 s of the last one counts as another impact
ROLL_CHECK_S = 2.0         # two-wheeler: time allowed after impact for the bike to go down
INACTIVITY_S = 3.0         # two-wheeler: no movement for this long after the fall...
INACTIVITY_DPS = 10.0      # ...means every bias-corrected gyro axis below this. Gyro, not accel: it does
                           # not depend on gravity removal (see docs/RESULTS.md, Boubezoul dataset)
INACTIVITY_TIMEOUT_S = 10.0
STALE_FIX_S = 10.0         # GPS fix older than this is flagged stale
COOLDOWN_S = 30.0          # after ALERT/CANCEL, wait before re-arming


@dataclass(frozen=True)
class Profile:
    name: str
    impact_g: float          # filtered SMV threshold
    min_duration_ms: float   # time above threshold needed to confirm an impact
    rollover_deg: float      # tilt that counts as rollover (car/truck) or fall (two-wheeler)
    needs_fall: bool         # two-wheeler chain: impact -> roll -> inactivity
    min_dv_kmh: float        # impacts with less horizontal Delta-V are ignored (potholes)


PROFILES: dict[str, Profile] = {
    # Two-wheeler: pothole rejection comes from the roll + inactivity chain, so no Delta-V floor.
    "two_wheeler": Profile("two_wheeler", 3.5, 20.0, 60.0, True, 0.0),
    "car": Profile("car", 4.0, 30.0, 90.0, False, 6.0),
    # Trucks tip at lower angles (high centre of mass) and see lower peak g (more mass, longer pulse).
    "truck": Profile("truck", 3.0, 30.0, 40.0, False, 5.0),
}
