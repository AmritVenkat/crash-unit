// See phone_link.h. UNTESTED ON REAL HARDWARE.
#if defined(CS_ESP32) && defined(CS_PHONE_LINK)
#include "phone_link.h"

#include <Arduino.h>
#include <BLE.h>
#include <sys/time.h>

#include <cmath>
#include <cstdlib>
#include <cstring>

namespace phone {

static BLEStream link;
static portMUX_TYPE mux = portMUX_INITIALIZER_UNLOCKED;
static volatile bool up = false;
static double f_lat = NAN, f_lon = NAN, f_speed = NAN;
static uint32_t f_ms = 0;
static bool f_have = false;
static char acked[4][9] = {};
static int n_acked = 0;
static char line[200];
static size_t n_line = 0;

void begin(const char* device_id) {
  char name[32];
  snprintf(name, sizeof name, "CrashGuard-%s", device_id);
  link.onConnect([](const BLEConnInfo&) { up = true; });
  link.onDisconnect([](const BLEConnInfo&, uint8_t) { up = false; });
  if (!link.begin(name)) Serial.println("[phone] BLE start failed");
  else Serial.printf("[phone] advertising as %s\n", name);
}

bool connected() { return up; }

static void handle(char* s) {
  if (s[0] == 'P' && s[1] == ',') {
    // P,epoch,lat,lon,acc,speed
    char* p = s + 2;
    const long epoch = strtol(p, &p, 10);
    const double lat = strtod(p + 1, &p), lon = strtod(p + 1, &p);
    strtod(p + 1, &p);                       // accuracy: kept for the log only
    const double spd = strtod(p + 1, &p);
    if (std::fabs(lat) <= 90 && std::fabs(lon) <= 180 && !(lat == 0 && lon == 0)) {
      portENTER_CRITICAL(&mux);
      f_lat = lat; f_lon = lon; f_speed = spd >= 0 ? spd : NAN; f_ms = millis(); f_have = true;
      portEXIT_CRITICAL(&mux);
    }
    if (epoch > 1700000000 && time(nullptr) < 1700000000) {   // no NTP yet: take the phone's clock
      timeval tv{epoch, 0};
      settimeofday(&tv, nullptr);
      Serial.printf("[phone] clock set from phone: %ld\n", epoch);
    }
  } else if (s[0] == 'K' && s[1] == ',') {
    portENTER_CRITICAL(&mux);
    snprintf(acked[n_acked % 4], 9, "%s", s + 2);
    n_acked++;
    portEXIT_CRITICAL(&mux);
    Serial.printf("[phone] delivered %s\n", s + 2);
  }
}

void poll() {
  while (link.available()) {
    const int c = link.read();
    if (c < 0) break;
    if (c == '\n' || c == '\r') {
      if (n_line) {
        line[n_line] = 0;
        handle(line);
        n_line = 0;
      }
    } else if (n_line < sizeof line - 1) {
      line[n_line++] = (char)c;
    } else {
      n_line = 0;                            // overlong line: drop it
    }
  }
}

bool fix(double* lat, double* lon, double* speed_kmh, double* age_s, double max_age_s) {
  portENTER_CRITICAL(&mux);
  const bool have = f_have;
  const double a = (millis() - f_ms) / 1000.0;
  *lat = f_lat; *lon = f_lon; *speed_kmh = f_speed; *age_s = a;
  portEXIT_CRITICAL(&mux);
  return have && a <= max_age_s;
}

bool deliver(const char* event_id, const char* sms_text) {
  bool done = false;
  portENTER_CRITICAL(&mux);
  for (int i = 0; i < 4; i++) done |= strcmp(acked[i], event_id) == 0;
  portEXIT_CRITICAL(&mux);
  if (done) return true;
  if (!up) return false;
  link.printf("A,%s\n", sms_text);
  return false;
}

void status(const char* state, uint32_t boot, int pending) {
  if (up) link.printf("S,%s,%lu,%d\n", state, (unsigned long)boot, pending);
}

}  // namespace phone
#endif
