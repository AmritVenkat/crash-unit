// ESP32 DevKit (ESP32-WROOM-32) pin map. See hardware/WIRING.md for the reasoning
// and the list of things to verify on your actual board.
#pragma once

// I2C bus (both sensors). 400 kHz. External 4.7k pull-ups to 3.3 V if the breakouts lack them.
constexpr int PIN_I2C_SDA = 21;
constexpr int PIN_I2C_SCL = 22;
constexpr unsigned I2C_HZ = 400000;
constexpr int MPU6050_ADDR = 0x68;   // AD0 low
constexpr int ADXL375_ADDR = 0x53;   // SDO/ALT ADDRESS low

// GPS NEO-6M on UART2 (9600 baud default)
constexpr int PIN_GPS_RX = 16;  // ESP32 RX  <- GPS TX
constexpr int PIN_GPS_TX = 17;  // ESP32 TX  -> GPS RX
constexpr unsigned long GPS_BAUD = 9600;

// 4G modem (A7670 / SIM7600 class) on UART1, remapped away from the flash pins
constexpr int PIN_MODEM_RX = 26;  // ESP32 RX <- modem TXD
constexpr int PIN_MODEM_TX = 27;  // ESP32 TX -> modem RXD
constexpr int PIN_MODEM_PWRKEY = 4;
constexpr unsigned long MODEM_BAUD = 115200;

// User interface
constexpr int PIN_BUZZER = 25;   // drives an NPN transistor / MOSFET, not the buzzer directly
constexpr int PIN_LED = 33;      // through 330 R
constexpr int PIN_BTN_CANCEL = 32;  // to GND, internal pull-up
constexpr int PIN_BTN_SOS = 13;     // to GND, internal pull-up; hold 2 s to send

// Power monitoring (ADC1 pins, input-only, usable while Wi-Fi is on)
constexpr int PIN_EXT_SENSE = 34;   // 12 V rail through 100k/22k divider
constexpr int PIN_BATT_SENSE = 39;  // backup cell through 100k/100k divider
