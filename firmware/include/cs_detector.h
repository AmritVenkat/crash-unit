// Crash detection state machine. Mirrors sim/crashsense/detector.py.
// Hardware-free: builds for the ESP32 and for the PC (PlatformIO "native" env).
#pragma once
#include <cmath>
#include <cstdint>

#include "cs_config.h"
#include "cs_filters.h"
#include "cs_severity.h"

namespace cs {

struct Sample {
  double t;
  double ax, ay, az;     // MPU6050 accel, g
  double gx, gy, gz;     // MPU6050 gyro, deg/s
  double hax, hay, haz;  // ADXL375 accel, g
  double speed_kmh;      // NAN = no GPS fix
  double lat, lon;       // NAN = no fix
  double fix_age_s;
  bool ext_power;
};

// Compact pre-crash record: 10 s of these is uploaded after the alert.
struct PreSample {
  int16_t a_10mg[3];   // accel in 10 mg units (MPU or ADXL, whichever was used)
  int16_t g_dps10[3];  // gyro, 0.1 deg/s
  float speed_kmh;     // NAN = unknown
};

enum class State { IDLE, ROLL_CHECK, INACTIVITY_CHECK, CANCEL_WINDOW, ALERT_SENT, CANCELLED };
enum class Kind { PRE_ALERT, ALERT, CANCELLED };

struct AlertData {
  bool manual_trigger = false;
  double peak_g = 0, delta_v_kmh = 0;
  char direction = '-';
  int impacts = 0;
  bool rollover = false;
  unsigned flags = 0;
  double t_impact = 0, t_alert = 0;
  double lat = NAN, lon = NAN, fix_age_s = NAN;
  double speed_before_kmh = NAN;
  int prebuffer_len = 0;
};

struct Event {
  Kind kind;
  double t;
  Severity severity;
  AlertData data;
};

class Detector {
 public:
  static constexpr int PRE_N = (int)(PREBUFFER_S * FS);  // 2000
  static constexpr int RING_N = PRE_N + 100;             // headroom for the 300 ms impact window

  explicit Detector(ProfileId profile);
  // Each returns the number of events written to out (max 2).
  int step(const Sample& s, Event* out);
  int pressCancel(double t, Event* out);
  int pressSos(double t, Event* out);

  State state = State::IDLE;
  double tilt = 0, f_smv = 0;
  const char* last_log = "";
  const PreSample* prebuffer() const { return pre_; }

 private:
  struct Incident {
    bool active = false;
    double t_impact = 0;
    bool manual = false;
    double peak_g = 0, dv = 0;
    char direction = '-';
    int impacts = 0;
    double last_impact_t = -1e9;
    bool rollover = false, rider_down = false, high_g = false, power_cut = false, speed_unknown = false;
  };

  bool speedGate() const;
  void startIncident(double t_impact, bool from_arm);
  void addImpact(const ImpactWindow& w, bool high_g);
  int enterCancelWindow(Event* out);
  int alert(bool manual, Event* out);
  void reset(const char* why);
  void toInactivity();
  int windowClosed(const ImpactWindow& w, Event* out);
  void copyPrebuffer(long end_count);

  const Profile& p_;
  double fs_, dt_;
  AutoZero az_;
  Orientation ori_;
  Biquad lp_;
  bool init_ = false;
  bool win_active_ = false;
  ImpactWindow win_;
  long win_arm_count_ = 0;
  bool win_high_g_ = false;
  Incident inc_;
  double t_ = 0, deadline_ = 0, still_since_ = 0, cw_start_ = 0, done_t_ = 0;
  bool speed_seen_ = false;
  double last_moving_t_ = -1e9;
  bool has_fix_ = false;
  double fix_lat_ = NAN, fix_lon_ = NAN, fix_t_ = 0;
  PreSample ring_[RING_N];
  long pushed_ = 0;  // total samples pushed
  PreSample pre_[PRE_N];
  int pre_len_ = 0;
};

}  // namespace cs
