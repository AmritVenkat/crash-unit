// Mirrors sim/crashsense/severity.py.
#include "cs_severity.h"

#include <cmath>

#include "cs_config.h"

namespace cs {

const char* severityName(Severity s) {
  switch (s) {
    case Severity::RED: return "RED";
    case Severity::YELLOW: return "YELLOW";
    default: return "GREEN";
  }
}

Vec3 pickAccel(const Vec3& mpu, const Vec3& highg, bool* used_highg) {
  const bool clip = std::fabs(mpu.x) >= MPU_CLIP_G || std::fabs(mpu.y) >= MPU_CLIP_G ||
                    std::fabs(mpu.z) >= MPU_CLIP_G;
  if (used_highg) *used_highg = clip;
  return clip ? highg : mpu;
}

void ImpactWindow::add(const Vec3& lin, double filtered_smv, double threshold_g) {
  if (closed) return;
  vx_ += lin.x * G * dt_;
  vy_ += lin.y * G * dt_;
  const double m = smv(lin);
  if (m > peak_g) {
    peak_g = m;
    peak_x_ = lin.x;
    peak_y_ = lin.y;
  }
  if (filtered_smv >= threshold_g) n_above++;
  n_samples++;
  low_n_ = filtered_smv < CLOSE_G ? low_n_ + 1 : 0;
  if (low_n_ >= std::lround(CLOSE_HOLD_S * fs_) || n_samples >= std::lround(MAX_WINDOW_S * fs_)) {
    closed = true;
  }
}

double ImpactWindow::deltaVKmh() const { return std::hypot(vx_, vy_) * 3.6; }

char ImpactWindow::direction() const {
  if (std::fabs(peak_x_) >= std::fabs(peak_y_)) return peak_x_ < 0 ? 'F' : 'B';
  return peak_y_ > 0 ? 'R' : 'L';
}

Severity classify(double peak_g, double dv, bool rollover, int impacts, bool manual_sos,
                  bool rider_down) {
  (void)manual_sos;
  if (dv >= RED_DV_KMH || peak_g >= RED_PEAK_G || rollover ||
      (impacts >= 2 && dv >= RED_MULTI_DV_KMH)) {
    return Severity::RED;
  }
  if (dv >= YELLOW_DV_KMH || peak_g >= YELLOW_PEAK_G || rider_down) return Severity::YELLOW;
  return Severity::GREEN;
}

}  // namespace cs
