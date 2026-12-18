// Mirrors sim/crashsense/filters.py. Units: g, deg/s, s.
#pragma once
#include <cmath>

namespace cs {

struct Vec3 {
  double x, y, z;
};

double smv(double ax, double ay, double az);
inline double smv(const Vec3& v) { return smv(v.x, v.y, v.z); }

class Biquad {
 public:
  static Biquad lowpass(double fc_hz, double fs_hz);
  double step(double x);

 private:
  double b0 = 0, b1 = 0, b2 = 0, a1 = 0, a2 = 0;
  double x1 = 0, x2 = 0, y1 = 0, y2 = 0;
};

class AutoZero {
 public:
  explicit AutoZero(double fs) : fs_(fs) {}
  // speed_kmh = NAN means no GPS fix. Returns true when a calibration completes.
  bool update(const Vec3& acc, const Vec3& gyro, double speed_kmh);
  bool calibrated = false;
  Vec3 gravity{0, 0, 1};
  Vec3 gyro_bias{0, 0, 0};

 private:
  void restart();
  double fs_;
  long still_n_ = 0;
  Vec3 acc_sum_{0, 0, 0};
  Vec3 gyr_sum_{0, 0, 0};
};

class Orientation {
 public:
  explicit Orientation(double fs) : dt_(1.0 / fs) {}
  void reset(const Vec3& g_ref);
  void reset(const Vec3& g_ref, const Vec3& g_now);
  void update(const Vec3& acc, const Vec3& gyro_dps);
  double tiltDeg() const;
  Vec3 removeGravity(const Vec3& acc) const;

 private:
  double dt_;
  Vec3 g_est_{0, 0, 1};
  Vec3 g_ref_{0, 0, 1};
  double g_mag_ = 1.0;
};

}  // namespace cs
