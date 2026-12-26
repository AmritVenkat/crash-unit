// ESP32 firmware v0.4: sensors -> detector -> buzzer/LED/buttons on the loop task (core 1);
// outbox (HTTP, SMS fallback) and heartbeat telemetry on a separate comms task (core 0).
// - comms never block detection: alerts go to the comms task through a FreeRTOS queue
// - the outbox is saved in NVS (flash) so queued alerts survive a reset or a power cut
// - event ids stay unique without a clock: crc32(device:epoch:boot:seq), boot counted in NVS
// - device id from the chip's MAC when device_config.h still has the placeholder
// - I2C failures are counted, the bus is re-initialised and the fault is reported
// - task watchdog on the detector loop (8 s, panics and reboots)
// BUILDS (pio run -e esp32dev / -e starter) but is UNTESTED ON REAL HARDWARE until the team bench-tests it.
#ifdef CS_ESP32
#include <Arduino.h>
#include <Preferences.h>
#include <esp_system.h>
#include <esp_task_wdt.h>
#include <TinyGPS++.h>
#include <Wire.h>
#include <esp_timer.h>

#include "cs_comms.h"
#include "cs_detector.h"
#include "hw_drivers.h"
#include "hw_pins.h"
#include "phone_link.h"

#if defined(CS_STARTER) && !defined(CS_WOKWI)
#include <HTTPClient.h>
#include <WiFi.h>
#include <psa/crypto.h>   // mbedtls 4 / TF-PSA: HMAC through the PSA API
#include <time.h>
#endif

#if __has_include("device_config.h")
#include "device_config.h"
#else
#include "device_config.example.h"
#endif

using namespace cs;

#define CS_FW_VERSION "cs-fw 0.4.0"
#ifdef CS_LOG_IMU
#define CS_BAUD 460800   // 200 lines/s do not fit in 115200
#else
#define CS_BAUD 115200
#endif
#ifndef CS_TELEMETRY_URL
#define CS_TELEMETRY_URL "http://YOUR-SERVER:8000/api/telemetry"   // add it to device_config.h
#endif

// ~80 KB incl. pre-crash buffers: on the heap (static DRAM is full once Wi-Fi + BLE are linked in)
static Detector& det = *new Detector(CS_PROFILE);
static Outbox outbox;             // owned by the comms task only
static QueueHandle_t alert_q;     // loop task -> comms task
struct QueuedAlert { AlertMsg msg; int slot; };   // slot = its copy in flash, see saveInbox()
static Preferences prefs;
static char dev_id[24];
static uint32_t boot_count = 0, alert_seq = 0;
static volatile uint32_t i2c_err_total = 0;
static uint32_t i2c_err_run = 0;
static volatile bool sensor_fault = false;
static volatile uint8_t ev_bits = 0;   // telemetry events since the last heartbeat
enum : uint8_t { EV_PRE = 1, EV_CANCEL = 2, EV_ALERT = 4, EV_SOS = 8, EV_QUEUE_FULL = 16 };
static volatile bool btn_cancel = false, btn_sos = false;
static volatile int det_state = 0;     // 0 idle, 1 checking, 2 cancel window, 3 alert sent, 4 cancelled
static const char* STATES[] = {"IDLE", "CHECKING", "CANCEL_WINDOW", "ALERT_SENT", "CANCELLED"};
static volatile int outbox_pending = 0;
// last ~1 s of samples at 100 Hz for the heartbeat (written by the loop, read by comms under a spinlock)
static portMUX_TYPE tel_mux = portMUX_INITIALIZER_UNLOCKED;
static constexpr int TEL_N = 100;
static float (*tel_buf)[6] = nullptr;   // heap: static DRAM is tight with Wi-Fi + HTTP on the starter build
static uint8_t* nvs_blob = nullptr;     // heap, shared by boot restore and comms saves (never at the same time)
static int tel_w = 0, tel_count = 0;
static bool tel_odd = false;
static TinyGPSPlus gps;
static bool hg_ok = false, mpu_ok = false;
static Vec3 hg_sum{0, 0, 0};
static int hg_n = 0;
static int64_t next_tick_us = 0, next_hg_us = 0;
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
#ifdef CS_DEVICE_KEY
  // X-CG-Sig = HMAC-SHA256(key, ts + "." + body), checked by dashboard/security.py. ts = NTP time, else uptime.
  {
    static psa_key_id_t kid = 0;
    if (!kid) {
      uint8_t key[32] = {};
      const char* hex = CS_DEVICE_KEY;
      for (int i = 0; i < 32 && hex[2 * i] && hex[2 * i + 1]; i++) {
        char b[3] = {hex[2 * i], hex[2 * i + 1], 0};
        key[i] = (uint8_t)strtoul(b, nullptr, 16);
      }
      psa_crypto_init();
      psa_key_attributes_t a = PSA_KEY_ATTRIBUTES_INIT;
      psa_set_key_usage_flags(&a, PSA_KEY_USAGE_SIGN_MESSAGE);
      psa_set_key_algorithm(&a, PSA_ALG_HMAC(PSA_ALG_SHA_256));
      psa_set_key_type(&a, PSA_KEY_TYPE_HMAC);
      psa_import_key(&a, key, sizeof key, &kid);
      memset(key, 0, sizeof key);
    }
    const long now = time(nullptr);
    const String ts = String(now > 1700000000 ? now : (long)(esp_timer_get_time() / 1000000));
    const String msg = ts + "." + body;
    uint8_t mac[32] = {};
    size_t mac_len = 0;
    psa_mac_compute(kid, PSA_ALG_HMAC(PSA_ALG_SHA_256), (const uint8_t*)msg.c_str(), msg.length(), mac, sizeof mac,
                    &mac_len);
    char sig[65];
    for (int i = 0; i < 32; i++) snprintf(sig + 2 * i, 3, "%02x", mac[i]);
    http.addHeader("X-CG-Device", dev_id);
    http.addHeader("X-CG-Ts", ts);
    http.addHeader("X-CG-Sig", sig);
  }
#endif
  const int code = http.POST(body);
  http.end();
  Serial.printf("[wifi] POST %s -> %d\n", url, code);
  return code >= 200 && code < 300;
}
static bool sendHttp(const AlertMsg& m) {
  static char json[768];
  if (buildJson(m, json, sizeof json) < 0) return false;
  if (postTo(CS_ALERT_URL, json)) return true;
#ifdef CS_PHONE_LINK
  // Wi-Fi failed: hand the alert to the phone (mobile data, then a real SMS). Done once the phone acks.
  char text[170];
  if (encodeSms(m, text, sizeof text) > 0 && phone::deliver(m.event_id, text)) return true;
#endif
  return false;
}
static bool sendSms(const char* text) {  // CS1 text has no quotes or backslashes, so it is JSON-safe as is
#ifdef CS_PHONE_LINK
  if (phone::connected()) {               // "CS1;<event_id>;..." - the phone sends it as a real SMS
    char eid[9] = {};
    if (strlen(text) > 12) memcpy(eid, text + 4, 8);
    if (phone::deliver(eid, text)) return true;
  }
#endif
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

// The comms task can be stuck in a slow send for a minute, so each new alert goes to flash straight from the
// detector task. The copy is removed once the outbox holding the same alert is in flash. One NVS write takes
// milliseconds and the detector is in its 30 s cooldown at that point.
static const char* inboxKey(int slot) {
  static const char* KEYS[Outbox::CAP] = {"in0", "in1", "in2", "in3", "in4", "in5", "in6", "in7"};
  return KEYS[slot];
}

static bool saveInbox(const QueuedAlert& q) {
  return prefs.putBytes(inboxKey(q.slot), &q.msg, sizeof q.msg) == sizeof q.msg;
}

static void handle(const Event& e) {
  switch (e.kind) {
    case Kind::PRE_ALERT:
      buzzing = true;
      ev_bits |= EV_PRE;
      det_state = 2;
      Serial.printf("[%.2f] PRE_ALERT %s - press CANCEL within 15 s\n", e.t, severityName(e.severity));
      break;
    case Kind::CANCELLED:
      buzzing = false;
      digitalWrite(PIN_BUZZER, LOW);
      digitalWrite(PIN_LED, LOW);
      ev_bits |= EV_CANCEL;
      det_state = 4;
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
      QueuedAlert q;
      q.msg = makeAlertMsg(e, CS_PROFILE, dev_id, epoch ? epoch : (long)e.t, boot_count, ++alert_seq);
      q.slot = alert_seq % Outbox::CAP;
      const AlertMsg& m = q.msg;
      if (!saveInbox(q)) Serial.println("[flash] alert NOT saved: it will still be sent");
      ev_bits |= e.data.manual_trigger ? (EV_ALERT | EV_SOS) : EV_ALERT;
      det_state = 3;
      if (xQueueSend(alert_q, &q, 0) != pdTRUE) {   // never block the detector
        ev_bits |= EV_QUEUE_FULL;
        Serial.printf("[%.2f] ALERT NOT QUEUED: comms queue full\n", e.t);
      }
      char sms[170];
      encodeSms(m, sms, sizeof sms);
      Serial.printf("[%.2f] ALERT %s queued: %s\n", e.t, severityName(e.severity), sms);
      break;
    }
  }
}

// ---------------------------------------------------------------- comms task (core 0)
static bool saveOutbox() {
  const size_t n = outbox.blobSize();
  outbox.saveBlob(nvs_blob);
  if (prefs.putBytes("outbox", nvs_blob, n) == n) return true;
  Serial.println("[flash] outbox NOT saved: will try again");
  return false;
}

static const char* resetReason() {
  switch (esp_reset_reason()) {
    case ESP_RST_POWERON: return "power_on";
    case ESP_RST_BROWNOUT: return "brownout";
    case ESP_RST_PANIC: return "panic";
    case ESP_RST_TASK_WDT: case ESP_RST_INT_WDT: case ESP_RST_WDT: return "watchdog";
    case ESP_RST_SW: return "software";
    case ESP_RST_DEEPSLEEP: return "deep_sleep";
    default: return "other";
  }
}

#if defined(CS_STARTER) && !defined(CS_WOKWI)
// Heartbeat for the dashboard's /api/telemetry (twin): samples, buttons, state, health. Starter build only;
// over 4G this would cost data every second, so the modem build sends alerts only.
static void sendTelemetry() {
  static float (*snap)[6] = (float (*)[6])malloc(sizeof(float) * 6 * TEL_N);
  int n;
  portENTER_CRITICAL(&tel_mux);
  n = tel_count;
  for (int i = 0; i < n; i++) {
    const int k = (tel_w - n + i + TEL_N) % TEL_N;
    for (int j = 0; j < 6; j++) snap[i][j] = tel_buf[k][j];
  }
  tel_count = 0;
  portEXIT_CRITICAL(&tel_mux);
  String b;
  b.reserve(5200);
  b += "{\"device_id\":\""; b += dev_id; b += "\",\"fw\":\"" CS_FW_VERSION "\",\"detector\":\"onboard\",\"fs\":100,";
  b += "\"profile\":\""; b += PROFILES[CS_PROFILE].name; b += "\",\"state\":\""; b += STATES[det_state]; b += "\",";
  b += "\"mpu_ok\":"; b += mpu_ok ? "true" : "false";
  b += ",\"sensor_fault\":"; b += sensor_fault ? "true" : "false";
  b += ",\"i2c_errors\":"; b += i2c_err_total;
  b += ",\"boot\":"; b += boot_count; b += ",\"reset_reason\":\""; b += resetReason(); b += "\"";
  b += ",\"outbox_pending\":"; b += outbox_pending;
  b += ",\"buttons\":{\"cancel\":"; b += btn_cancel ? "true" : "false"; b += ",\"sos\":"; b += btn_sos ? "true" : "false"; b += "}";
  b += ",\"led\":"; b += digitalRead(PIN_LED) ? "true" : "false";
  b += ",\"buzzer\":"; b += buzzing ? "true" : "false";
  const uint8_t ev = ev_bits;
  ev_bits = 0;
  b += ",\"events\":[";
  bool first = true;
  const struct { uint8_t bit; const char* name; } EVN[] = {{EV_PRE, "pre_alert"}, {EV_CANCEL, "cancelled"}, {EV_ALERT, "alert"},
                                                          {EV_SOS, "sos"}, {EV_QUEUE_FULL, "queue_full"}};
  for (auto& e : EVN) if (ev & e.bit) { b += first ? "\"" : ",\""; b += e.name; b += "\""; first = false; }
  b += "],\"samples\":[";
  char tmp[80];
  for (int i = 0; i < n; i++) {
    snprintf(tmp, sizeof tmp, "%s[%.3f,%.3f,%.3f,%.1f,%.1f,%.1f]", i ? "," : "", snap[i][0], snap[i][1], snap[i][2],
             snap[i][3], snap[i][4], snap[i][5]);
    b += tmp;
  }
  b += "]}";
  postTo(CS_TELEMETRY_URL, b);
}
#endif

static void commsTask(void*) {
  QueuedAlert q;
  double last_tick = 0, last_tel = 0;
  for (;;) {
    while (xQueueReceive(alert_q, &q, 0) == pdTRUE) {
      if (outbox.enqueue(q.msg, nowS())) {
        if (saveOutbox()) prefs.remove(inboxKey(q.slot));
      } else {
        ev_bits |= EV_QUEUE_FULL;   // full or duplicate: the LED pattern and telemetry say so
        Serial.println("[comms] outbox refused an alert (full or duplicate)");
      }
    }
    const double t = nowS();
    if (outbox.pending() && t - last_tick >= 1.0) {
      last_tick = t;
      outbox.service(t, sendHttp, sendSms, saveOutbox);   // saves before it sends; blocking I/O lives here, never on the detector loop
    }
    outbox_pending = outbox.pending();
#ifdef CS_PHONE_LINK
    phone::poll();
    static double last_status = 0;
    if (t - last_status >= 2.0) {
      last_status = t;
      phone::status(STATES[det_state], boot_count, outbox_pending);
    }
#endif
#if defined(CS_STARTER) && !defined(CS_WOKWI)
    if (t - last_tel >= 1.0) {
      last_tel = t;
      sendTelemetry();
    }
#else
    (void)last_tel;
#endif
    vTaskDelay(pdMS_TO_TICKS(50));
  }
}

static void initIdentity() {
  prefs.begin("crashguard", false);
  boot_count = prefs.getUInt("boot", 0) + 1;
  prefs.putUInt("boot", boot_count);
  if (strcmp(CS_DEVICE_ID, "CU-0001") == 0) {   // placeholder: derive a unique id from the chip's MAC
    const uint64_t mac = ESP.getEfuseMac();
    snprintf(dev_id, sizeof dev_id, "CG-%06lX", (unsigned long)((mac >> 24) & 0xFFFFFF));
  } else {
    snprintf(dev_id, sizeof dev_id, "%s", CS_DEVICE_ID);
  }
  tel_buf = (float (*)[6])calloc(TEL_N, sizeof(float) * 6);
  nvs_blob = (uint8_t*)malloc(outbox.blobSize());
  const size_t n = prefs.getBytesLength("outbox");
  if (n && n == outbox.blobSize() && prefs.getBytes("outbox", nvs_blob, n) == n && outbox.restoreBlob(nvs_blob, n)) {
    Serial.printf("restored %d queued alert(s) from flash\n", outbox.pending());
  } else if (n) {
    Serial.println("[flash] saved outbox has another layout (new firmware): not restored");
  }
  for (int i = 0; i < Outbox::CAP; i++) {   // alerts saved by the detector but not yet taken by the outbox
    QueuedAlert q;
    q.slot = i;
    if (prefs.getBytesLength(inboxKey(i)) != sizeof q.msg) continue;
    prefs.getBytes(inboxKey(i), &q.msg, sizeof q.msg);
    const bool added = outbox.enqueue(q.msg, 0);
    if (added) Serial.printf("restored alert %s from flash\n", q.msg.event_id);
    if ((!added && outbox.pending() < Outbox::CAP) || (added && saveOutbox())) prefs.remove(inboxKey(i));
  }
}

void setup() {
  Serial.begin(CS_BAUD);
  pinMode(PIN_BUZZER, OUTPUT);
  pinMode(PIN_LED, OUTPUT);
  pinMode(PIN_BTN_CANCEL, INPUT_PULLUP);
  pinMode(PIN_BTN_SOS, INPUT_PULLUP);
  analogSetAttenuation(ADC_11db);
  initIdentity();
  alert_q = xQueueCreate(Outbox::CAP, sizeof(QueuedAlert));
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
#ifdef CS_PHONE_LINK
  phone::begin(dev_id);
#endif
#else
  hg_ok = hw::adxlBegin();
  Serial2.begin(GPS_BAUD, SERIAL_8N1, PIN_GPS_RX, PIN_GPS_TX);
  bool modem_ok = hw::modemBegin();
#endif
  Serial.printf("%s unit %s boot=%lu reset=%s profile=%s mpu=%d adxl=%d modem=%d\n", CS_FW_VERSION, dev_id,
                (unsigned long)boot_count, resetReason(), PROFILES[CS_PROFILE].name, mpu_ok, hg_ok, modem_ok);
  xTaskCreatePinnedToCore(commsTask, "comms", 8192, nullptr, 1, nullptr, 0);
  // detector loop must check in every 8 s, else reboot (IDF 5 API; the core may have started the WDT already)
  esp_task_wdt_config_t wdt = {};
  wdt.timeout_ms = 8000;
  wdt.idle_core_mask = 0;
  wdt.trigger_panic = true;
  if (esp_task_wdt_reconfigure(&wdt) != ESP_OK) esp_task_wdt_init(&wdt);
  esp_task_wdt_add(nullptr);
  next_tick_us = next_hg_us = esp_timer_get_time();
}

static void recoverI2c() {
  Wire.end();
  Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL, I2C_HZ);
  mpu_ok = hw::mpuBegin();
  sensor_fault = !mpu_ok;
  i2c_err_run = 0;
  Serial.printf("[i2c] bus re-initialised, mpu=%d\n", mpu_ok);
}

void loop() {
  esp_task_wdt_reset();
  while (Serial2.available()) gps.encode(Serial2.read());
  const int64_t now_us = esp_timer_get_time();
  if (!mpu_ok) {   // no sensor: blink fast, keep reporting (comms task), retry every 5 s
    static uint32_t last_try = 0;
    digitalWrite(PIN_LED, (millis() / 100) % 2);
    if (millis() - last_try > 5000) { last_try = millis(); recoverI2c(); }
    if (!mpu_ok) { delay(5); return; }
    next_tick_us = next_hg_us = esp_timer_get_time();
  }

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
    if (!hw::mpuRead(&a, &g)) {
      i2c_err_total++;
      if (++i2c_err_run >= 20) { sensor_fault = true; recoverI2c(); }   // 100 ms of failed reads
      return;
    }
    i2c_err_run = 0;
    tel_odd = !tel_odd;
    if (tel_odd) {   // 200 Hz -> 100 Hz for the heartbeat
      portENTER_CRITICAL(&tel_mux);
      float* r = tel_buf[tel_w];
      r[0] = a.x; r[1] = a.y; r[2] = a.z; r[3] = g.x; r[4] = g.y; r[5] = g.z;
      tel_w = (tel_w + 1) % TEL_N;
      if (tel_count < TEL_N) tel_count++;
      portEXIT_CRITICAL(&tel_mux);
    }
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
    double speed = spd ? gps.speed.kmph() : NAN;
#endif
    double lat = fix ? gps.location.lat() : NAN, lon = fix ? gps.location.lng() : NAN;
    double age = fix ? gps.location.age() / 1000.0 : 0.0;
#ifdef CS_PHONE_LINK
    double plat, plon, pspd, page;
    if (!fix && phone::fix(&plat, &plon, &pspd, &page)) {   // no GPS on the board: use the phone's
      lat = plat; lon = plon; age = page;
      if (!spd) speed = pspd;
    }
#endif
    Sample s{now_us / 1e6, a.x, a.y, a.z, g.x, g.y, g.z, hg.x, hg.y, hg.z, speed, lat, lon, age, extPowerPresent()};
#ifdef CS_LOG_IMU   // raw 200 Hz log for sim/crashsense/eval_holdout.py
    Serial.printf("IMU,%lu,%.3f,%.3f,%.3f,%.2f,%.2f,%.2f,", (unsigned long)(now_us / 1000), a.x, a.y, a.z, g.x, g.y, g.z);
    if (std::isnan(speed)) Serial.print("\n"); else Serial.printf("%.1f\n", speed);
#endif
    Event ev[4];
    int n = 0;
    // Buttons (active low). Cancel: press. SOS: hold 2 s (ASSUMPTION: avoids accidental SOS).
    const bool cancel_now = digitalRead(PIN_BTN_CANCEL);
    btn_cancel = !cancel_now;
    btn_sos = !digitalRead(PIN_BTN_SOS);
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
    if (det_state == 0 && det.state != State::IDLE) det_state = 1;
    if ((det_state == 3 || det_state == 4) && det.state == State::IDLE) det_state = 0;
    if (buzzing) {  // 2 Hz beep + blink during the cancel window
      const bool on = ((now_us / 250000) % 2) == 0;
      digitalWrite(PIN_BUZZER, on);
      digitalWrite(PIN_LED, on);
    }
  }

}
#endif
