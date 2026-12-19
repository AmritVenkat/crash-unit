// Detector constants and vehicle profiles.
// MUST match sim/crashsense/config.py, filters.py and severity.py.
// tests/test_config_parity.py parses this file and fails if any value differs.
// Every value is an ASSUMPTION (starting value, not validated) - see docs/ASSUMPTIONS.md.
#pragma once

namespace cs {

// config.py
constexpr double FS = 200.0;
constexpr double LPF_HZ = 50.0;
constexpr double ARM_G = 1.5;
constexpr double CANCEL_WINDOW_S = 15.0;
constexpr double PREBUFFER_S = 10.0;
constexpr double MOVING_KMH = 5.0;
constexpr double MOVING_RECENT_S = 5.0;
constexpr double MULTI_IMPACT_S = 5.0;
constexpr double ROLL_CHECK_S = 2.0;
constexpr double INACTIVITY_S = 3.0;
constexpr double INACTIVITY_DPS = 10.0;
constexpr double INACTIVITY_TIMEOUT_S = 10.0;
constexpr double STALE_FIX_S = 10.0;
constexpr double COOLDOWN_S = 30.0;

// filters.py
constexpr double STATIONARY_KMH = 0.5;
constexpr double STATIONARY_WAIT_S = 3.0;
constexpr double AVERAGE_S = 2.0;
constexpr double COMP_ALPHA = 0.98;
constexpr double ACC_TRUST_LO = 0.85;
constexpr double ACC_TRUST_HI = 1.15;
constexpr double STILL_ACC_G = 0.03;
constexpr double STILL_GYRO_DPS = 3.0;

// severity.py
constexpr double G = 9.80665;
constexpr double CLOSE_G = 1.5;
constexpr double CLOSE_HOLD_S = 0.05;
constexpr double MAX_WINDOW_S = 0.30;
constexpr double MPU_CLIP_G = 15.5;
constexpr double RED_DV_KMH = 30.0;
constexpr double RED_PEAK_G = 20.0;
constexpr double RED_MULTI_DV_KMH = 20.0;
constexpr double YELLOW_DV_KMH = 15.0;
constexpr double YELLOW_PEAK_G = 8.0;

struct Profile {
  const char* name;
  double impact_g;
  double min_duration_ms;
  double rollover_deg;
  bool needs_fall;
  double min_dv_kmh;
};

enum ProfileId { TWO_WHEELER = 0, CAR = 1, TRUCK = 2 };

// PROFILE name impact_g min_duration_ms rollover_deg needs_fall min_dv_kmh
constexpr Profile PROFILES[3] = {
    {"two_wheeler", 3.5, 20.0, 60.0, true, 0.0},
    {"car", 4.0, 30.0, 90.0, false, 6.0},
    {"truck", 3.0, 30.0, 40.0, false, 5.0},
};

// Alert flag bits. MUST match FLAG_BITS in sim/crashsense/payload.py.
enum Flag : unsigned {
  F_MANUAL_SOS = 1u << 0,
  F_ROLLOVER = 1u << 1,
  F_RIDER_DOWN = 1u << 2,
  F_HIGH_G_USED = 1u << 3,
  F_POWER_CUT = 1u << 4,
  F_SPEED_UNKNOWN = 1u << 5,
  F_NO_FIX = 1u << 6,
  F_STALE_FIX = 1u << 7,
};

}  // namespace cs
