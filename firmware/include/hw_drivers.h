// Minimal register-level drivers. UNTESTED ON REAL HARDWARE - verify on the bench.
#pragma once
#ifdef CS_ESP32
#include <Arduino.h>

#include "cs_filters.h"

namespace hw {

// MPU6050: +-16 g (2048 LSB/g), +-2000 dps (16.4 LSB/dps), DLPF 184 Hz, 200 Hz sample rate.
bool mpuBegin();
bool mpuRead(cs::Vec3* acc_g, cs::Vec3* gyro_dps);

// ADXL375: fixed +-200 g, 49 mg/LSB, 800 Hz output data rate.
bool adxlBegin();
bool adxlRead(cs::Vec3* acc_g);

// AT-command modem (A7670 / SIM7600 command set). Blocking; seconds per call.
bool modemBegin();
bool modemSendSms(const char* number, const char* text);
bool modemHttpPostJson(const char* url, const char* json);

}  // namespace hw
#endif
