// Mirrors sim/crashsense/payload.py, sms.py, outbox.py.
#include "cs_comms.h"

#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>

namespace cs {

static const double BACKOFF_S[] = {5.0, 10.0, 20.0, 40.0, 60.0};
static const int HTTP_FAILS_BEFORE_SMS = 2;
static const int MAX_HTTP_ATTEMPTS = 1440;  // ~24 h at the 60 s cap

static double backoff(int n_fail) {
  int i = n_fail - 1;
  if (i > 4) i = 4;
  return BACKOFF_S[i];
}

uint32_t crc32(const uint8_t* data, size_t n) {
  uint32_t c = 0xFFFFFFFFu;
  for (size_t i = 0; i < n; i++) {
    c ^= data[i];
    for (int k = 0; k < 8; k++) c = (c >> 1) ^ (0xEDB88320u & (0u - (c & 1u)));
  }
  return ~c;
}

uint16_t crc16Ccitt(const uint8_t* data, size_t n) {
  uint16_t crc = 0xFFFF;
  for (size_t i = 0; i < n; i++) {
    crc ^= (uint16_t)data[i] << 8;
    for (int k = 0; k < 8; k++) crc = (crc & 0x8000) ? (uint16_t)((crc << 1) ^ 0x1021) : (uint16_t)(crc << 1);
  }
  return crc;
}

void makeEventId(const char* device_id, long epoch, char out[9]) {
  char buf[48];
  int n = std::snprintf(buf, sizeof buf, "%s:%ld", device_id, epoch);
  std::snprintf(out, 9, "%08lx", (unsigned long)crc32((const uint8_t*)buf, (size_t)n));
}

void makeEventIdEx(const char* device_id, long epoch, uint32_t boot, uint32_t seq, char out[9]) {
  char buf[64];
  int n = std::snprintf(buf, sizeof buf, "%s:%ld:b%lu:s%lu", device_id, epoch, (unsigned long)boot, (unsigned long)seq);
  std::snprintf(out, 9, "%08lx", (unsigned long)crc32((const uint8_t*)buf, (size_t)n));
}

// Python round(x, nd) on the decimal text, then back to double (matches payload.py).
static double roundText(double x, int nd) {
  char b[48];
  std::snprintf(b, sizeof b, "%.*f", nd, x);
  return std::strtod(b, nullptr);
}

static long roundHalfUp(double x) { return (long)std::floor(x + 0.5); }

AlertMsg makeAlertMsg(const Event& alert, ProfileId profile, const char* device_id, long epoch) {
  AlertMsg m;
  std::memset(&m, 0, sizeof m);
  std::snprintf(m.device_id, sizeof m.device_id, "%s", device_id);
  m.epoch = epoch;
  makeEventId(device_id, epoch, m.event_id);
  m.profile = profile;
  m.severity = alert.severity;
  m.d = alert.data;
  return m;
}

AlertMsg makeAlertMsg(const Event& alert, ProfileId profile, const char* device_id, long epoch, uint32_t boot,
                      uint32_t seq) {
  AlertMsg m = makeAlertMsg(alert, profile, device_id, epoch);
  makeEventIdEx(device_id, epoch, boot, seq, m.event_id);
  return m;
}

static char sevLetter(Severity s) { return s == Severity::RED ? 'R' : (s == Severity::YELLOW ? 'Y' : 'G'); }
static char vehLetter(ProfileId p) { return p == TWO_WHEELER ? 'W' : (p == TRUCK ? 'T' : 'C'); }

int encodeSms(const AlertMsg& m, char* out, size_t cap) {
  char loc[40], age[16];
  if (std::isnan(m.d.lat)) {
    std::snprintf(loc, sizeof loc, "NOFIX");
  } else {
    std::snprintf(loc, sizeof loc, "%.5f,%.5f", roundText(m.d.lat, 6), roundText(m.d.lon, 6));
  }
  if (std::isnan(m.d.fix_age_s)) {
    std::snprintf(age, sizeof age, "a-");
  } else {
    std::snprintf(age, sizeof age, "a%ld", roundHalfUp(roundText(m.d.fix_age_s, 1)));
  }
  char body[200];
  int n = std::snprintf(body, sizeof body, "CS1;%s;%c;%c;%s;%ld;dv%ld;pg%ld;%c;n%d;f%x;%s;", m.event_id,
                        sevLetter(m.severity), vehLetter(m.profile), loc, m.epoch,
                        roundHalfUp(roundText(m.d.delta_v_kmh, 1)), roundHalfUp(roundText(m.d.peak_g, 1)),
                        m.d.direction, m.d.impacts, m.d.flags, age);
  if (n < 0 || n >= (int)sizeof body) return -1;
  int total = std::snprintf(out, cap, "%s%04X", body, crc16Ccitt((const uint8_t*)body, (size_t)n));
  return (total < 0 || (size_t)total >= cap) ? -1 : total;
}

static const char* FLAG_NAMES[] = {"manual_sos", "rollover",      "rider_down", "high_g_used",
                                   "power_cut",  "speed_unknown", "no_fix",     "stale_fix"};

int buildJson(const AlertMsg& m, char* out, size_t cap) {
  char ts[24], flags[160] = "", lat[24], lon[24], age[16], spd[16];
  std::time_t t = (std::time_t)m.epoch;
  std::tm* g = std::gmtime(&t);
  std::strftime(ts, sizeof ts, "%Y-%m-%dT%H:%M:%SZ", g);
  size_t used = 0;
  for (int i = 0; i < 8; i++) {
    if (m.d.flags & (1u << i)) {
      used += std::snprintf(flags + used, sizeof flags - used, "%s\"%s\"", used ? "," : "", FLAG_NAMES[i]);
    }
  }
  if (std::isnan(m.d.lat)) {
    std::snprintf(lat, sizeof lat, "null");
    std::snprintf(lon, sizeof lon, "null");
  } else {
    std::snprintf(lat, sizeof lat, "%.6f", m.d.lat);
    std::snprintf(lon, sizeof lon, "%.6f", m.d.lon);
  }
  // gps_fix=false tells the dispatcher the location is missing or stale and the speed gate failed open
  const bool gps_fix = !std::isnan(m.d.lat) && !(m.d.flags & (1u << 6));  // bit 6 = "no_fix" in FLAG_NAMES
  if (std::isnan(m.d.fix_age_s)) std::snprintf(age, sizeof age, "null");
  else std::snprintf(age, sizeof age, "%.1f", m.d.fix_age_s);
  if (std::isnan(m.d.speed_before_kmh)) std::snprintf(spd, sizeof spd, "null");
  else std::snprintf(spd, sizeof spd, "%.1f", m.d.speed_before_kmh);
  int n = std::snprintf(
      out, cap,
      "{\"v\":1,\"event_id\":\"%s\",\"device_id\":\"%s\",\"ts_utc\":\"%s\",\"epoch\":%ld,\"trigger\":\"%s\","
      "\"vehicle_type\":\"%s\",\"lat\":%s,\"lon\":%s,\"fix_age_s\":%s,\"gps_fix\":%s,\"severity\":\"%s\","
      "\"severity_note\":\"heuristic; not validated for two-wheelers\",\"delta_v_kmh\":%.1f,\"peak_g\":%.1f,"
      "\"direction\":\"%c\",\"impacts\":%d,\"rollover\":%s,\"flags\":[%s],\"speed_before_kmh\":%s,"
      "\"channel\":\"http\"}",
      m.event_id, m.device_id, ts, m.epoch, m.d.manual_trigger ? "manual" : "auto", PROFILES[m.profile].name, lat,
      lon, age, gps_fix ? "true" : "false", severityName(m.severity), m.d.delta_v_kmh, m.d.peak_g, m.d.direction, m.d.impacts,
      m.d.rollover ? "true" : "false", flags, spd);
  return (n < 0 || (size_t)n >= cap) ? -1 : n;
}

bool Outbox::enqueue(const AlertMsg& m, double now) {
  for (int i = 0; i < n_seen_ && i < 16; i++) {
    if (std::strcmp(seen_[i], m.event_id) == 0) return false;  // duplicate
  }
  std::snprintf(seen_[n_seen_ % 16], 9, "%s", m.event_id);
  n_seen_++;
  for (Item& it : items_) {
    if (!it.used || it.done) {
      it = Item();
      it.used = true;
      it.msg = m;
      it.http_due = now;
      it.sms_due = now;
      dirty_ = true;
      return true;
    }
  }
  return false;  // queue full (CAP undelivered alerts) - caller must signal it
}

void Outbox::saveBlob(void* out) const { std::memcpy(out, items_, sizeof items_); }

bool Outbox::restoreBlob(const void* in, size_t n) {
  if (n != sizeof items_) return false;  // layout changed (new firmware): start empty
  std::memcpy(items_, in, sizeof items_);
  for (Item& it : items_) {
    if (!it.used || it.done) continue;
    it.http_due = it.sms_due = 0;
    std::snprintf(seen_[n_seen_ % 16], 9, "%s", it.msg.event_id);
    n_seen_++;
  }
  return true;
}

int Outbox::pending() const {
  int n = 0;
  for (const Item& it : items_) n += (it.used && !it.done) ? 1 : 0;
  return n;
}

void Outbox::tick(double now, SendHttpFn http, SendSmsFn sms) {
  for (Item& it : items_) {
    if (!it.used || it.done) continue;
    if (now >= it.http_due) {
      if (http(it.msg)) {
        it.done = true;
        dirty_ = true;
        continue;
      }
      it.http_fail++;
      it.http_due = now + backoff(it.http_fail);
      if (it.http_fail >= MAX_HTTP_ATTEMPTS) { it.done = true; dirty_ = true; }
      if (it.http_fail == HTTP_FAILS_BEFORE_SMS) it.sms_due = now;
    }
    if (!it.sms_ok && it.http_fail >= HTTP_FAILS_BEFORE_SMS && now >= it.sms_due) {
      char text[170];
      if (encodeSms(it.msg, text, sizeof text) > 0 && sms(text)) {
        it.sms_ok = true;
        dirty_ = true;
      } else {
        it.sms_fail++;
        it.sms_due = now + backoff(it.sms_fail);
      }
    }
  }
}

}  // namespace cs
