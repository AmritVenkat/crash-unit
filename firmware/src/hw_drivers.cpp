// Register-level sensor drivers and AT modem driver.
// UNTESTED ON REAL HARDWARE. Register values come from the datasheets cited in hardware/WIRING.md.
#ifdef CS_ESP32
#include "hw_drivers.h"

#include <Wire.h>

#include "hw_pins.h"

namespace hw {

static bool wr(uint8_t addr, uint8_t reg, uint8_t val) {
  Wire.beginTransmission(addr);
  Wire.write(reg);
  Wire.write(val);
  return Wire.endTransmission() == 0;
}

static bool rd(uint8_t addr, uint8_t reg, uint8_t* buf, size_t n) {
  Wire.beginTransmission(addr);
  Wire.write(reg);
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom((int)addr, (int)n) != (int)n) return false;
  for (size_t i = 0; i < n; i++) buf[i] = Wire.read();
  return true;
}

// ---------------------------------------------------------------- MPU6050 (RM-MPU-6000A-00)
bool mpuBegin() {
  uint8_t who = 0;
  if (!rd(MPU6050_ADDR, 0x75, &who, 1) || (who != 0x68 && who != 0x70 && who != 0x98)) return false;
  return wr(MPU6050_ADDR, 0x6B, 0x01)     // PWR_MGMT_1: wake, clock = gyro X PLL
         && wr(MPU6050_ADDR, 0x1A, 0x01)  // CONFIG: DLPF 184 Hz accel / 188 Hz gyro, 1 kHz internal rate
         && wr(MPU6050_ADDR, 0x19, 0x04)  // SMPLRT_DIV: 1 kHz / (1 + 4) = 200 Hz
         && wr(MPU6050_ADDR, 0x1B, 0x18)  // GYRO_CONFIG: +-2000 dps
         && wr(MPU6050_ADDR, 0x1C, 0x18); // ACCEL_CONFIG: +-16 g
}

bool mpuRead(cs::Vec3* a, cs::Vec3* g) {
  uint8_t b[14];
  if (!rd(MPU6050_ADDR, 0x3B, b, 14)) return false;
  auto s16 = [&](int i) { return (int16_t)((b[i] << 8) | b[i + 1]); };
  // ASSUMPTION: board mounted with sensor X forward, Y left, Z up. Remap here if not.
  *a = {s16(0) / 2048.0, s16(2) / 2048.0, s16(4) / 2048.0};
  *g = {s16(8) / 16.4, s16(10) / 16.4, s16(12) / 16.4};
  return true;
}

// ---------------------------------------------------------------- ADXL375 (ADXL375 datasheet Rev. B)
bool adxlBegin() {
  uint8_t id = 0;
  if (!rd(ADXL375_ADDR, 0x00, &id, 1) || id != 0xE5) return false;  // DEVID
  return wr(ADXL375_ADDR, 0x2C, 0x0D)     // BW_RATE: 800 Hz ODR
         && wr(ADXL375_ADDR, 0x31, 0x0B)  // DATA_FORMAT: bits D1:D0 = 11 required, right-justified
         && wr(ADXL375_ADDR, 0x2D, 0x08); // POWER_CTL: measure
}

bool adxlRead(cs::Vec3* a) {
  uint8_t b[6];
  if (!rd(ADXL375_ADDR, 0x32, b, 6)) return false;
  auto s16 = [&](int i) { return (int16_t)((b[i + 1] << 8) | b[i]); };  // little-endian
  constexpr double SCALE = 0.049;  // g per LSB (typical); per-unit offset calibration recommended
  *a = {s16(0) * SCALE, s16(2) * SCALE, s16(4) * SCALE};
  return true;
}

// ---------------------------------------------------------------- Modem (AT commands)
static HardwareSerial& M = Serial1;

static bool waitFor(const char* ok, uint32_t timeout_ms, const char* err = "ERROR") {
  String buf;
  uint32_t t0 = millis();
  while (millis() - t0 < timeout_ms) {
    while (M.available()) {
      buf += (char)M.read();
      if (buf.indexOf(ok) >= 0) return true;
      if (err && buf.indexOf(err) >= 0) return false;
    }
    delay(2);
  }
  return false;
}

static bool at(const char* cmd, const char* ok = "OK", uint32_t timeout_ms = 2000) {
  while (M.available()) M.read();
  M.print(cmd);
  M.print("\r");
  return waitFor(ok, timeout_ms);
}

bool modemBegin() {
  M.begin(MODEM_BAUD, SERIAL_8N1, PIN_MODEM_RX, PIN_MODEM_TX);
  pinMode(PIN_MODEM_PWRKEY, OUTPUT);
  // ASSUMPTION: breakout PWRKEY is active-high through a transistor; check your module's sheet.
  digitalWrite(PIN_MODEM_PWRKEY, HIGH);
  delay(600);
  digitalWrite(PIN_MODEM_PWRKEY, LOW);
  for (int i = 0; i < 20; i++) {
    if (at("AT")) return at("ATE0") && at("AT+CMGF=1");
    delay(500);
  }
  return false;
}

bool modemSendSms(const char* number, const char* text) {
  char cmd[48];
  snprintf(cmd, sizeof cmd, "AT+CMGS=\"%s\"", number);
  if (!at(cmd, ">", 5000)) return false;
  M.print(text);
  M.write(0x1A);  // Ctrl-Z sends
  return waitFor("+CMGS:", 60000);
}

bool modemHttpPostJson(const char* url, const char* json) {
  char cmd[220];
  at("AT+HTTPTERM", "OK", 1000);  // ignore result: closes any stale session
  if (!at("AT+HTTPINIT")) return false;
  snprintf(cmd, sizeof cmd, "AT+HTTPPARA=\"URL\",\"%s\"", url);
  bool ok = at(cmd) && at("AT+HTTPPARA=\"CONTENT\",\"application/json\"");
  if (ok) {
    snprintf(cmd, sizeof cmd, "AT+HTTPDATA=%u,10000", (unsigned)strlen(json));
    ok = at(cmd, "DOWNLOAD", 5000);
  }
  if (ok) {
    M.print(json);
    ok = waitFor("OK", 10000);
  }
  ok = ok && at("AT+HTTPACTION=1", "+HTTPACTION: 1,200", 30000);
  at("AT+HTTPTERM", "OK", 1000);
  return ok;
}

}  // namespace hw
#endif
