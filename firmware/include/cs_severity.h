// Mirrors sim/crashsense/severity.py. HEURISTIC severity - see docs/ASSUMPTIONS.md.
#pragma once
#include "cs_filters.h"

namespace cs {

enum class Severity { GREEN = 0, YELLOW = 1, RED = 2 };
const char* severityName(Severity s);

// Returns the ADXL375 sample when any MPU6050 axis is clipped (>= 15.5 g).
Vec3 pickAccel(const Vec3& mpu, const Vec3& highg, bool* used_highg);

class ImpactWindow {
 public:
  explicit ImpactWindow(double fs = 200.0) : fs_(fs), dt_(1.0 / fs) {}
  void add(const Vec3& lin, double filtered_smv, double threshold_g);
  double deltaVKmh() const;
  char direction() const;  // 'F' 'B' 'L' 'R'
  bool closed = false;
  double peak_g = 0.0;
  long n_samples = 0;
  long n_above = 0;

 private:
  double fs_, dt_;
  double vx_ = 0, vy_ = 0;
  double peak_x_ = 0, peak_y_ = 0;
  long low_n_ = 0;
};

Severity classify(double peak_g, double delta_v_kmh, bool rollover, int impacts, bool manual_sos,
                  bool rider_down);

}  // namespace cs
