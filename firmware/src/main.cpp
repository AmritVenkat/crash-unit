// ESP32 main loop: sensors -> detector -> buzzer/LED/buttons -> outbox (HTTP, SMS fallback).
// BUILDS (pio run -e esp32dev) but is UNTESTED ON REAL HARDWARE until the team bench-tests it.
#ifdef CS_ESP32
#include <Arduino.h>
#include <TinyGPS++.h>
#include <Wire.h>
#include <esp_timer.h>

#include "cs_comms.h"
#include "cs_detector.h"
#include "hw_drivers.h"
#include "hw_pins.h"

#if defined(CS_STARTER) && !defined(CS_WOKWI)
#include <HTTPClient.h>
#include <WiFi.h>
#include <time.h>
#endif

#if __has_include("device_config.h")
#include "device_config.h"
#else
#include "device_config.example.h"
#endif

using namespace cs;

static Detector det(CS_PROFILE);  // ~80 KB incl. pre-crash buffers: static, not on the stack
static Outbox outbox;
static TinyGPSPlus gps;
static bool hg_ok = false, mpu_ok = false;
static Vec3 hg_sum{0, 0, 0};
static int hg_n = 0;
static int64_t next_tick_us = 0, next_hg_us = 0;
static double last_comms_s = 0;
static bool buzzing = false;
static uint32_t sos_down_ms = 0;
static bool cancel_prev = true;

// ASSUMPTION: 12 V present when the divided EXT_SENSE voltage is above ~1.5 V (~8.3 V on the rail).
#ifdef CS_STARTER
// Starter kit: USB power, no 12 V sense divider, so a power cut is never reported.
static bool extPowerPresent() { return true; }
#else
static bool extPowerPresent() { return analogReadMilliVolts(PIN_EXT_SENSE) > 1500; }
#endif

static double nowS() { return esp_timer_get_time() / 1e6; }

// days_from_civil (H. Hinnant) for GPS date -> Unix epoch
static long epochFromGps() {
  if (!gps.date.isValid() || !gps.time.isValid() || gps.date.year() < 2024) return 0;
  int y = gps.date.year(), m = gps.date.month(), d = gps.date.day();
  y -= m <= 2;
  const long era = (y >= 0 ? y : y - 399) / 400;
  const unsigned yoe = (unsigned)(y - era * 400);
  const unsigned doy = (153 * (m + (m > 2 ? -3 : 9)) + 2) / 5 + d - 1;
  const unsigned doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
  const long days = era * 146097 + (long)doe - 719468;
  return days * 86400L + gps.time.hour() * 3600L + gps.time.minute() * 60L + gps.time.second();
}

#if defined(CS_WOKWI)
// ---- Wokwi simulation: MOCKED parts (Wokwi has no ADXL375, NEO-6M or 4G modem) ----
// Serial commands: 'c' inject a 20 g frontal crash pulse, 'g' toggle mock GPS speed (40 km/h).
// The modem is mocked: HTTP always "fails" so the SMS fallback path is visible; SMS "succeeds".
static bool mock_gps = false;
static int inject_n = 0;  // samples left in the injected pulse
static bool sendHttp(const AlertMsg& m) {
  static char json[768];
  buildJson(m, json, sizeof json);
  Serial.printf("[MOCK modem] HTTP POST %s -> no network (simulated failure)\n%s\n", CS_ALERT_URL, json);
  return false;
}
static bool sendSms(const char* text) {
  Serial.printf("[MOCK modem] SMS to %s: %s\n", CS_SMS_NUMBER, text);
  return true;
}
#elif defined(CS_STARTER)
// ---- Starter kit: no 4G modem. Alerts go over the ESP32's own Wi-Fi to the dashboard on your laptop.
// The "SMS" channel is SIMULATED: the same <=160-char text is POSTed to the dashboard's /api/sms,
// which is what a real SMS gateway would forward. Both use the same event_id, so the dashboard merges them.
static bool postTo(const char* url, const String& body) {
  if (WiFi.status() != WL_CONNECTED) {
    Serial.println("[wifi] not connected, will retry");
    return false;
  }
  HTTPClient http;
  http.setTimeout(3000);
  if (!http.begin(url)) return false;
  http.addHeader("Content-Type", "application/json");
  const int code = http.POST(body);
  http.end();
  Serial.printf("[wifi] POST %s -> %d\n", url, code);
  return code >= 200 && code < 300;
}
static bool sendHttp(const AlertMsg& m) {
  static char json[768];
  if (buildJson(m, json, sizeof json) < 0) return false;
  return postTo(CS_ALERT_URL, json);
}
static bool sendSms(const char* text) {  // CS1 text has no quotes or backslashes, so it is JSON-safe as is
  return postTo(CS_SMS_SIM_URL, String("{\"text\":\"") + text + "\"}");
}
#else
static bool sendHttp(const AlertMsg& m) {
  static char json[768];
  if (buildJson(m, json, sizeof json) < 0) return false;
  return hw::modemHttpPostJson(CS_ALERT_URL, json);
}

static bool sendSms(const char* text) { return hw::modemSendSms(CS_SMS_NUMBER, text); }
#endif

static void handle(const Event& e) {
  switch (e.kind) {
    case Kind::PRE_ALERT:
      buzzing = true;
      Serial.printf("[%.2f] PRE_ALERT %s - press CANCEL within 15 s\n", e.t, severityName(e.severity));
      break;
    case Kind::CANCELLED:
      buzzing = false;
      digitalWrite(PIN_BUZZER, LOW);
      digitalWrite(PIN_LED, LOW);
      Serial.printf("[%.2f] CANCELLED\n", e.t);
      break;
    case Kind::ALERT: {
      buzzing = false;
      digitalWrite(PIN_BUZZER, LOW);
      digitalWrite(PIN_LED, HIGH);  // solid = alert sent / queued
      long epoch = epochFromGps();
#if defined(CS_STARTER) && !defined(CS_WOKWI)
      if (!epoch && time(nullptr) > 1700000000) epoch = (long)time(nullptr);  // NTP over Wi-Fi
#endif
      AlertMsg m = makeAlertMsg(e, CS_PROFILE, CS_DEVICE_ID, epoch ? epoch : (long)e.t);
      outbox.enqueue(m, e.t);
      char sms[170];
      encodeSms(m, sms, sizeof sms);
      Serial.printf("[%.2f] ALERT %s queued: %s\n", e.t, severityName(e.severity), sms);
      break;
    }
  }
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_BUZZER, OUTPUT);
  pinMode(PIN_LED, OUTPUT);
  pinMode(PIN_BTN_CANCEL, INPUT_PULLUP);
  pinMode(PIN_BTN_SOS, INPUT_PULLUP);
  analogSetAttenuation(ADC_11db);
  Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL, I2C_HZ);
  mpu_ok = hw::mpuBegin();
#if defined(CS_WOKWI)
  hg_ok = false;  // MOCKED: no ADXL375 in Wokwi; the MPU6050 channel stands in
  bool modem_ok = false;
  Serial.println("WOKWI MOCK MODE: 'g' toggles GPS speed 40 km/h, 'c' injects a crash pulse");
#elif defined(CS_STARTER)
  hg_ok = false;  // starter kit: no ADXL375; the MPU6050 (clips at 16 g) stands in
  WiFi.mode(WIFI_STA);
  WiFi.begin(CS_WIFI_SSID, CS_WIFI_PASS);  // the ESP32 core reconnects on its own if Wi-Fi drops
  Serial.printf("Wi-Fi: connecting to %s", CS_WIFI_SSID);
  for (int i = 0; i < 40 && WiFi.status() != WL_CONNECTED; i++) {
    delay(250);
    Serial.print('.');
  }
  bool modem_ok = WiFi.status() == WL_CONNECTED;  // "modem" = Wi-Fi link in the starter build
  if (modem_ok) Serial.printf(" ok, IP %s\n", WiFi.localIP().toString().c_str());
  else Serial.println(" failed; alerts will retry");
  configTime(0, 0, "pool.ntp.org", "time.google.com");
#else
  hg_ok = hw::adxlBegin();
  Serial2.begin(GPS_BAUD, SERIAL_8N1, PIN_GPS_RX, PIN_GPS_TX);
  bool modem_ok = hw::modemBegin();
#endif
  Serial.printf("crash unit %s profile=%s mpu=%d adxl=%d modem=%d\n", CS_DEVICE_ID, PROFILES[CS_PROFILE].name,
                mpu_ok, hg_ok, modem_ok);
  if (!mpu_ok) {
    // Fault: fast LED blink forever. Without the MPU6050 the unit cannot detect anything.
    for (;;) {
      digitalWrite(PIN_LED, !digitalRead(PIN_LED));
      delay(100);
    }
  }
  next_tick_us = next_hg_us = esp_timer_get_time();
}

void loop() {
  while (Serial2.available()) gps.encode(Serial2.read());
  const int64_t now_us = esp_timer_get_time();

  if (hg_ok && now_us >= next_hg_us) {  // ADXL375 at 800 Hz, averaged per 5 ms tick
    Vec3 a;
    if (hw::adxlRead(&a)) {
      hg_sum.x += a.x; hg_sum.y += a.y; hg_sum.z += a.z;
      hg_n++;
    }
    next_hg_us += 1250;
  }

  if (now_us >= next_tick_us) {  // 200 Hz detector tick
    next_tick_us += 5000;
    Vec3 a, g;
    if (!hw::mpuRead(&a, &g)) return;
    Vec3 hg = hg_n ? Vec3{hg_sum.x / hg_n, hg_sum.y / hg_n, hg_sum.z / hg_n} : a;
#ifdef CS_WOKWI
    while (Serial.available()) {
      const char c = Serial.read();
      if (c == 'g') { mock_gps = !mock_gps; Serial.printf("mock GPS speed %s\n", mock_gps ? "40 km/h" : "off (no fix)"); }
      if (c == 'c') { inject_n = 18; Serial.println("injecting 90 ms, 20 g frontal pulse (MOCK)"); }
    }
    if (inject_n > 0) {  // half-sine on top of the real MPU reading, also into the (mocked) high-g channel
      const double pulse = -20.0 * std::sin(3.14159265 * (18 - inject_n + 0.5) / 18.0);
      a.x += pulse;
      hg = a;
      if (a.x < -16.0) a.x = -16.0;  // the MPU6050 clips at 16 g
      inject_n--;
    }
#endif
    hg_sum = {0, 0, 0};
    hg_n = 0;
    const bool fix = gps.location.isValid() && gps.location.age() < 5000;
    const bool spd = gps.speed.isValid() && gps.speed.age() < 3000;
#ifdef CS_WOKWI
    const double speed = mock_gps ? 40.0 : NAN;
#else
    const double speed = spd ? gps.speed.kmph() : NAN;
#endif
    Sample s{now_us / 1e6, a.x, a.y, a.z, g.x, g.y, g.z, hg.x, hg.y, hg.z, speed,
             fix ? gps.location.lat() : NAN, fix ? gps.location.lng() : NAN,
             fix ? gps.location.age() / 1000.0 : 0.0, extPowerPresent()};
    Event ev[4];
    int n = 0;
    // Buttons (active low). Cancel: press. SOS: hold 2 s (ASSUMPTION: avoids accidental SOS).
    const bool cancel_now = digitalRead(PIN_BTN_CANCEL);
    if (cancel_prev && !cancel_now) n += det.pressCancel(s.t, ev + n);
    cancel_prev = cancel_now;
    if (!digitalRead(PIN_BTN_SOS)) {
      if (!sos_down_ms) sos_down_ms = millis();
      if (sos_down_ms != 1 && millis() - sos_down_ms > 2000) {
        n += det.pressSos(s.t, ev + n);
        sos_down_ms = 1;  // latched until release
      }
    } else {
      sos_down_ms = 0;
    }
    n += det.step(s, ev + n);
    for (int i = 0; i < n; i++) handle(ev[i]);
    if (buzzing) {  // 2 Hz beep + blink during the cancel window
      const bool on = ((now_us / 250000) % 2) == 0;
      digitalWrite(PIN_BUZZER, on);
      digitalWrite(PIN_LED, on);
    }
  }

  // Comms are blocking (seconds). They run only when something is queued, which is after
  // the alert has latched, so detection is not needed meanwhile. See docs/ASSUMPTIONS.md.
  const double t = nowS();
  if (outbox.pending() && t - last_comms_s >= 1.0) {
    last_comms_s = t;
    outbox.tick(t, sendHttp, sendSms);
    next_tick_us = next_hg_us = esp_timer_get_time();  // resync after blocking I/O
  }
}
#endif
