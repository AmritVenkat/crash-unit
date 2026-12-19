// Mirrors sim/crashsense/filters.py line by line.
#include "cs_filters.h"

#include "cs_config.h"

namespace cs {

static constexpr double PI = 3.14159265358979323846;

double smv(double ax, double ay, double az) { return std::sqrt(ax * ax + ay * ay + az * az); }

Biquad Biquad::lowpass(double fc_hz, double fs_hz) {
  const double w0 = 2.0 * PI * fc_hz / fs_hz;
  const double cw = std::cos(w0), sw = std::sin(w0);
  const double alpha = sw / (2.0 * (1.0 / std::sqrt(2.0)));
  const double a0 = 1.0 + alpha;
  Biquad b;
  b.b0 = (1.0 - cw) / 2.0 / a0;
  b.b1 = (1.0 - cw) / a0;
  b.b2 = (1.0 - cw) / 2.0 / a0;
  b.a1 = -2.0 * cw / a0;
  b.a2 = (1.0 - alpha) / a0;
  return b;
}

double Biquad::step(double x) {
  const double y = b0 * x + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2;
  x2 = x1;
  x1 = x;
  y2 = y1;
  y1 = y;
  return y;
}

void AutoZero::restart() {
  still_n_ = 0;
  acc_sum_ = {0, 0, 0};
  gyr_sum_ = {0, 0, 0};
}

bool AutoZero::update(const Vec3& acc, const Vec3& gyro, double speed_kmh) {
  bool still;
  if (std::isnan(speed_kmh)) {
    still = std::fabs(smv(acc) - 1.0) < STILL_ACC_G && std::fabs(gyro.x) < STILL_GYRO_DPS &&
            std::fabs(gyro.y) < STILL_GYRO_DPS && std::fabs(gyro.z) < STILL_GYRO_DPS;
  } else {
    still = speed_kmh < STATIONARY_KMH;
  }
  if (!still) {
    restart();
    return false;
  }
  still_n_++;
  const long wait_n = (long)(STATIONARY_WAIT_S * fs_);
  const long avg_n = (long)(AVERAGE_S * fs_);
  if (still_n_ <= wait_n) return false;
  acc_sum_.x += acc.x; acc_sum_.y += acc.y; acc_sum_.z += acc.z;
  gyr_sum_.x += gyro.x; gyr_sum_.y += gyro.y; gyr_sum_.z += gyro.z;
  if (still_n_ == wait_n + avg_n) {
    gravity = {acc_sum_.x / avg_n, acc_sum_.y / avg_n, acc_sum_.z / avg_n};
    gyro_bias = {gyr_sum_.x / avg_n, gyr_sum_.y / avg_n, gyr_sum_.z / avg_n};
    calibrated = true;
    restart();
    return true;
  }
  return false;
}

static Vec3 norm3(const Vec3& v) {
  const double n = smv(v);
  if (n > 1e-9) return {v.x / n, v.y / n, v.z / n};
  return {0, 0, 1};
}

void Orientation::reset(const Vec3& g_ref) { reset(g_ref, g_ref); }

void Orientation::reset(const Vec3& g_ref, const Vec3& g_now) {
  const double m = smv(g_ref);
  g_mag_ = m != 0.0 ? m : 1.0;
  g_ref_ = norm3(g_ref);
  g_est_ = norm3(g_now);
}

void Orientation::update(const Vec3& acc, const Vec3& gyro_dps) {
  const double d2r = PI / 180.0;
  const Vec3 w{gyro_dps.x * d2r, gyro_dps.y * d2r, gyro_dps.z * d2r};
  const Vec3& g = g_est_;
  const double cx = w.y * g.z - w.z * g.y;
  const double cy = w.z * g.x - w.x * g.z;
  const double cz = w.x * g.y - w.y * g.x;
  Vec3 pred{g.x - cx * dt_, g.y - cy * dt_, g.z - cz * dt_};
  const double m = smv(acc);
  if (ACC_TRUST_LO <= m / g_mag_ && m / g_mag_ <= ACC_TRUST_HI) {
    const Vec3 a{acc.x / m, acc.y / m, acc.z / m};
    pred = {COMP_ALPHA * pred.x + (1.0 - COMP_ALPHA) * a.x,
            COMP_ALPHA * pred.y + (1.0 - COMP_ALPHA) * a.y,
            COMP_ALPHA * pred.z + (1.0 - COMP_ALPHA) * a.z};
  }
  g_est_ = norm3(pred);
}

double Orientation::tiltDeg() const {
  double d = g_est_.x * g_ref_.x + g_est_.y * g_ref_.y + g_est_.z * g_ref_.z;
  if (d > 1.0) d = 1.0;
  if (d < -1.0) d = -1.0;
  return std::acos(d) * 180.0 / PI;
}

Vec3 Orientation::removeGravity(const Vec3& acc) const {
  return {acc.x - g_est_.x * g_mag_, acc.y - g_est_.y * g_mag_, acc.z - g_est_.z * g_mag_};
}

}  // namespace cs
