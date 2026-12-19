// Mirrors sim/crashsense/detector.py. Keep the two in step: tests/vectors checks they agree.
#include "cs_detector.h"

namespace cs {

static int16_t clamp16(double v) {
  if (v > 32767) return 32767;
  if (v < -32768) return -32768;
  return (int16_t)std::lround(v);
}

Detector::Detector(ProfileId profile)
    : p_(PROFILES[profile]),
      fs_(FS),
      dt_(1.0 / FS),
      az_(FS),
      ori_(FS),
      lp_(Biquad::lowpass(LPF_HZ, FS)),
      win_(FS) {}

bool Detector::speedGate() const {
  if (!speed_seen_) return true;  // fail-safe: no GPS speed -> do not block alerts
  return t_ - last_moving_t_ <= MOVING_RECENT_S;
}

void Detector::copyPrebuffer(long end_count) {
  // copy the PRE_N samples that end at sample number end_count (oldest first)
  long n = end_count < PRE_N ? end_count : PRE_N;
  long start = end_count - n;
  for (long i = 0; i < n; i++) pre_[i] = ring_[(start + i) % RING_N];
  pre_len_ = (int)n;
}

void Detector::startIncident(double t_impact, bool from_arm) {
  inc_ = Incident();
  inc_.active = true;
  inc_.t_impact = t_impact;
  inc_.speed_unknown = !speed_seen_;
  copyPrebuffer(from_arm ? win_arm_count_ : pushed_);
}

void Detector::addImpact(const ImpactWindow& w, bool high_g) {
  inc_.impacts++;
  inc_.last_impact_t = t_;
  if (w.peak_g > inc_.peak_g) {
    inc_.peak_g = w.peak_g;
    inc_.direction = w.direction();
  }
  const double dv = w.deltaVKmh();
  if (dv > inc_.dv) inc_.dv = dv;
  inc_.high_g = inc_.high_g || high_g;
}

int Detector::enterCancelWindow(Event* out) {
  state = State::CANCEL_WINDOW;
  cw_start_ = t_;
  out[0].kind = Kind::PRE_ALERT;
  out[0].t = t_;
  out[0].severity = classify(inc_.peak_g, inc_.dv, inc_.rollover, inc_.impacts, false, inc_.rider_down);
  out[0].data = AlertData();
  last_log = "PRE_ALERT: buzzer+LED on";
  return 1;
}

int Detector::alert(bool manual, Event* out) {
  Event& e = out[0];
  e.kind = Kind::ALERT;
  e.t = t_;
  e.severity = classify(inc_.peak_g, inc_.dv, inc_.rollover, inc_.impacts, manual, inc_.rider_down);
  AlertData& d = e.data;
  d = AlertData();
  unsigned f = 0;
  if (manual) f |= F_MANUAL_SOS;
  if (inc_.rollover) f |= F_ROLLOVER;
  if (inc_.rider_down) f |= F_RIDER_DOWN;
  if (inc_.high_g) f |= F_HIGH_G_USED;
  if (inc_.power_cut) f |= F_POWER_CUT;
  if (inc_.speed_unknown) f |= F_SPEED_UNKNOWN;
  if (!has_fix_) {
    f |= F_NO_FIX;
  } else {
    d.lat = fix_lat_;
    d.lon = fix_lon_;
    d.fix_age_s = t_ - fix_t_;
    if (d.fix_age_s > STALE_FIX_S) f |= F_STALE_FIX;
  }
  d.manual_trigger = manual && inc_.impacts == 0 && !inc_.rider_down && !inc_.rollover;
  d.peak_g = inc_.peak_g;
  d.delta_v_kmh = inc_.dv;
  d.direction = inc_.direction;
  d.impacts = inc_.impacts;
  d.rollover = inc_.rollover;
  d.flags = f;
  d.t_impact = inc_.t_impact;
  d.t_alert = t_;
  d.prebuffer_len = pre_len_;
  const int from = pre_len_ > (int)(5 * fs_) ? pre_len_ - (int)(5 * fs_) : 0;
  for (int i = from; i < pre_len_; i++) {
    const float v = pre_[i].speed_kmh;
    if (!std::isnan(v) && (std::isnan(d.speed_before_kmh) || v > d.speed_before_kmh)) d.speed_before_kmh = v;
  }
  state = State::ALERT_SENT;
  done_t_ = t_;
  last_log = "ALERT";
  return 1;
}

void Detector::reset(const char* why) {
  last_log = why;
  state = State::IDLE;
  inc_ = Incident();
}

void Detector::toInactivity() {
  state = State::INACTIVITY_CHECK;
  still_since_ = t_;
  deadline_ = t_ + INACTIVITY_TIMEOUT_S;
}

int Detector::pressCancel(double t, Event* out) {
  t_ = t;
  if (state == State::CANCEL_WINDOW) {
    state = State::CANCELLED;
    done_t_ = t;
    last_log = "CANCELLED by occupant";
    out[0].kind = Kind::CANCELLED;
    out[0].t = t;
    out[0].severity = Severity::GREEN;
    out[0].data = AlertData();
    return 1;
  }
  last_log = state == State::ALERT_SENT ? "cancel ignored: alert already sent" : "cancel ignored: no pending alert";
  return 0;
}

int Detector::pressSos(double t, Event* out) {
  t_ = t;
  if (state == State::ALERT_SENT) {
    last_log = "SOS ignored: alert already sent";
    return 0;
  }
  if (!inc_.active) {
    startIncident(t, false);
    inc_.manual = true;
  }
  return alert(true, out);
}

int Detector::windowClosed(const ImpactWindow& w, Event* out) {
  const long need = (long)std::ceil(p_.min_duration_ms * fs_ / 1000.0 - 1e-9);
  if (w.n_above < need) return 0;
  if (state == State::IDLE) {
    if (!speedGate()) {
      last_log = "impact ignored: vehicle not moving";
      return 0;
    }
    if (w.deltaVKmh() < p_.min_dv_kmh) {
      last_log = "impact ignored: dV below profile floor";
      return 0;
    }
    startIncident(t_ - w.n_samples * dt_, true);
    addImpact(w, win_high_g_);
    if (p_.needs_fall) {
      state = State::ROLL_CHECK;
      deadline_ = t_ + ROLL_CHECK_S;
      return 0;
    }
    return enterCancelWindow(out);
  }
  if (inc_.active && t_ - inc_.last_impact_t <= MULTI_IMPACT_S) {
    addImpact(w, win_high_g_);
  } else if (inc_.active && inc_.impacts == 0) {
    addImpact(w, win_high_g_);
  }
  return 0;
}

int Detector::step(const Sample& s, Event* out) {
  t_ = s.t;
  int n = 0;
  bool high_g = false;
  const Vec3 acc = pickAccel({s.ax, s.ay, s.az}, {s.hax, s.hay, s.haz}, &high_g);
  if (!init_) {
    ori_.reset(acc);
    init_ = true;
  }
  if (az_.update(acc, {s.gx, s.gy, s.gz}, s.speed_kmh) && state == State::IDLE) {
    ori_.reset(az_.gravity);
  }
  const Vec3& b = az_.gyro_bias;
  const Vec3 gyro{s.gx - b.x, s.gy - b.y, s.gz - b.z};
  ori_.update(acc, gyro);
  const Vec3 lin = ori_.removeGravity(acc);
  const double f = f_smv = lp_.step(smv(lin));
  tilt = ori_.tiltDeg();

  PreSample& ps = ring_[pushed_ % RING_N];
  ps.a_10mg[0] = clamp16(acc.x * 100.0);          // 10 mg units: +-327 g range covers the ADXL375
  ps.a_10mg[1] = clamp16(acc.y * 100.0);
  ps.a_10mg[2] = clamp16(acc.z * 100.0);
  ps.g_dps10[0] = clamp16(s.gx * 10.0);
  ps.g_dps10[1] = clamp16(s.gy * 10.0);
  ps.g_dps10[2] = clamp16(s.gz * 10.0);
  ps.speed_kmh = (float)s.speed_kmh;
  pushed_++;

  if (!std::isnan(s.speed_kmh)) {
    speed_seen_ = true;
    if (s.speed_kmh >= MOVING_KMH) last_moving_t_ = s.t;
  }
  if (!std::isnan(s.lat) && !std::isnan(s.lon)) {
    has_fix_ = true;
    fix_lat_ = s.lat;
    fix_lon_ = s.lon;
    fix_t_ = s.t - s.fix_age_s;
  }
  if (inc_.active && !s.ext_power) inc_.power_cut = true;

  if (state != State::ALERT_SENT && state != State::CANCELLED) {
    if (!win_active_ && f >= ARM_G) {
      win_ = ImpactWindow(fs_);
      win_active_ = true;
      win_arm_count_ = pushed_;
      win_high_g_ = false;
    }
    if (win_active_) {
      win_.add(lin, f, p_.impact_g);
      win_high_g_ = win_high_g_ || high_g;
      if (win_.closed) {
        n += windowClosed(win_, out + n);
        win_active_ = false;
      }
    }
  }

  switch (state) {
    case State::IDLE:
      if (tilt >= p_.rollover_deg && speedGate()) {
        startIncident(s.t, false);
        if (p_.needs_fall) {
          last_log = "fall tilt without impact spike";
          toInactivity();
        } else {
          inc_.rollover = true;
          n += enterCancelWindow(out + n);
        }
      }
      break;
    case State::ROLL_CHECK:
      if (tilt >= p_.rollover_deg) {
        toInactivity();
      } else if (s.t > deadline_) {
        reset("impact but no fall within 2 s (two-wheeler chain)");
      }
      break;
    case State::INACTIVITY_CHECK:
      if (tilt < p_.rollover_deg * 0.5) {
        reset("vehicle upright again");
      } else {
        if (std::fabs(gyro.x) >= INACTIVITY_DPS || std::fabs(gyro.y) >= INACTIVITY_DPS ||
            std::fabs(gyro.z) >= INACTIVITY_DPS) {
          still_since_ = s.t;
        }
        if (s.t - still_since_ >= INACTIVITY_S) {
          inc_.rider_down = true;
          n += enterCancelWindow(out + n);
        } else if (s.t > deadline_) {
          reset("movement continued after fall (rider likely OK)");
        }
      }
      break;
    case State::CANCEL_WINDOW:
      if (!p_.needs_fall && tilt >= p_.rollover_deg) inc_.rollover = true;
      if (s.t - cw_start_ >= CANCEL_WINDOW_S - 1e-9) n += alert(false, out + n);
      break;
    case State::ALERT_SENT:
    case State::CANCELLED:
      if (s.t - done_t_ >= COOLDOWN_S && tilt < p_.rollover_deg * 0.5) reset("cooldown over");
      break;
  }
  return n;
}

}  // namespace cs
