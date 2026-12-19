# Wiring

**Status: designed, not built.** Every pin and voltage below was checked against the datasheets or breakout
documentation listed at the end. Parts from different sellers differ, so **check the list "verify on your board"**
before you power anything.

See also: `schematic.svg` (block + wiring), `BOM.md`, `SAFETY.md`, `../firmware/include/hw_pins.h` (source of truth for pins).

## Power path

```
Vehicle 12 V (ignition or permanent, see SAFETY.md)
  └─ 2 A blade fuse ── SS34 series diode (reverse-polarity) ──┬── SMBJ24A TVS to GND (load-dump / spikes)
                                                              ├── 100k/22k divider ── 3.3 V zener clamp ── GPIO34 (EXT_SENSE)
                                                              └── buck 12 V→5 V, 3 A
                                                                    └── power-path board IN (IP5306 class)
                                                                          ├── 18650 Li-ion (protected) ── 100k/100k ── GPIO39 (BATT_SENSE)
                                                                          └── 5 V OUT (from 12 V, or boosted from cell when 12 V is gone)
                                                                                ├── 1000 µF low-ESR bulk cap
                                                                                ├── 4G modem breakout 5 V IN
                                                                                ├── ESP32 DevKit VIN (on-board AMS1117 → 3.3 V)
                                                                                └── buzzer 5 V (switched by NPN)
ESP32 3V3 pin ── MPU6050 VCC, ADXL375 VIN, NEO-6M VCC
```

**Why this shape:** a crash can cut the vehicle supply. The power-path board switches the 5 V rail to the cell
**without the ESP32 rebooting**, so the detector keeps its state and sets the `power_cut` flag. ASSUMPTION: a
light-load IP5306 board switches over without a dip. **This must be bench-tested.** Pull the 12 V lead while the unit
runs and confirm on the serial log that it does not reset.

## Pin map (ESP32-WROOM-32 DevKit)

| GPIO | direction | connects to | notes |
|---|---|---|---|
| 21 | I2C SDA | MPU6050 SDA, ADXL375 SDA | 400 kHz. One set of 4.7 kΩ pull-ups to 3.3 V. The GY-521 already has them, so remove extras if the bus misbehaves |
| 22 | I2C SCL | MPU6050 SCL, ADXL375 SCL | as above |
| 16 | UART2 RX | NEO-6M TX | 9600 baud default. **Not available on WROVER modules (PSRAM)** |
| 17 | UART2 TX | NEO-6M RX | optional (configuration only) |
| 26 | UART1 RX | modem TXD | remapped. GPIO 9/10 (UART1 default) are flash pins: never use them |
| 27 | UART1 TX | modem RXD | 115200 baud |
| 4 | output | modem PWRKEY (through breakout transistor) | ASSUMPTION: active-high pulse on the breakout. Bare modules need open-drain pull-low |
| 25 | output | NPN base via 1 kΩ, buzzer on collector | ≈ 2.6 mA base current |
| 33 | output | LED via 330 Ω | (3.3 − 2.0 V) / 330 Ω ≈ 4 mA, within the ESP32's 20 mA recommended per pin |
| 32 | input, pull-up | CANCEL button to GND | internal pull-up |
| 13 | input, pull-up | SOS button to GND (hold 2 s) | internal pull-up |
| 34 | ADC1 input | 12 V sense divider | input-only pin, no pull-ups needed. ADC1, so it works with Wi-Fi on |
| 39 | ADC1 input | battery sense divider | input-only |

**Pins avoided on purpose:**
- GPIO 6–11 are connected to the SPI flash.
- Strapping pins GPIO 0, 2, 5, 12 and 15: their level at boot selects the boot mode and flash voltage. GPIO12 high at boot sets 1.8 V flash and stops the board booting.
- ADC2 pins (GPIO 0, 2, 4, 12–15, 25–27) are not used as analog inputs, because ADC2 is unavailable while Wi-Fi is on.

## Bus assignments

| bus | devices | addresses / settings |
|---|---|---|
| I2C0 (21/22) | MPU6050, ADXL375 | MPU6050 0x68 (AD0 low), ADXL375 0x53 (SDO/ALT ADDRESS low). No conflict |
| UART2 (16/17) | NEO-6M | 9600 8N1, NMEA, 1 Hz default (5 Hz possible via UBX) |
| UART1 (26/27) | 4G modem | 115200 8N1, AT commands |
| SPI | — | unused. The ADXL375 also supports SPI if I2C proves too slow at 800 Hz + 200 Hz |

**I2C load:**
- MPU6050: 14 bytes at 200 Hz.
- ADXL375: 6 bytes at 800 Hz.
- Total: about 7 kB/s of payload. With addressing overhead that is ≈ 25 % of a 400 kHz bus. ASSUMPTION: fine, but check timing on the scope.

## Voltage levels and level shifting

| signal | device side | ESP32 side | shifting needed? |
|---|---|---|---|
| I2C to GY-521 (MPU6050) | 3.3 V pull-ups | 3.3 V | no |
| I2C to ADXL375 breakout | breakout with level shifter (Adafruit 5374 class) | 3.3 V | no (if it is a bare ADXL375: VS 2.0–3.6 V, run it at 3.3 V) |
| NEO-6M breakout UART | 3.3 V logic (module VCC 2.7–3.6 V, breakout regulator) | 3.3 V | no |
| A7670 / SIM7600 **module** UART | **1.8 V** logic (VDD_EXT) | 3.3 V | **yes** if you use a bare module (TXS0104 / BSS138). Most breakouts include a shifter: check |
| 12 V sense | up to ~14.4 V normal, spikes higher | ≤ 3.3 V | 100k/22k divider: 14.4 V → 2.6 V. Add a 3.3 V zener (BZX84C3V3) on the node for spikes |
| battery sense | ≤ 4.2 V | ≤ 3.3 V | 100k/100k: 4.2 V → 2.1 V |

## Power budget

| load | typical | peak | source of figure |
|---|---|---|---|
| ESP32 (Wi-Fi/BT off, 240 MHz) | ~50 mA @ 3.3 V | ~100 mA | ESP32 datasheet |
| MPU6050 | 3.9 mA | — | MPU-6000/6050 datasheet (accel + gyro) |
| ADXL375 (800 Hz) | 0.14 mA | — | ADXL375 datasheet |
| NEO-6M (acquisition) | ~45 mA | ~67 mA | NEO-6 datasheet |
| 4G modem, idle registered | ~20–30 mA @ 3.8 V | — | A7670 / SIM7600 hardware design guides |
| 4G modem, transmitting | ~500 mA avg @ 3.8 V | **up to 2 A bursts** | SIM7600 hardware design: VBAT must deliver 2 A peaks |
| Buzzer + LED (alert only) | ~35 mA @ 5 V | — | part listings |

**Notes:**
- **Standby:** about 150 mA at 5 V ≈ 0.75 W (estimate, before converter losses).
- **Backup runtime:** about 2600 mAh × 3.7 V × 0.85 boost efficiency ÷ 0.75 W ≈ 11 h in standby. That is enough to send the alert and keep
  retrying for hours. These numbers are estimates; **measure them**.
- **⚠ Modem peak current.** The 2 A bursts happen while it registers and transmits. They can pull the 5 V rail down and **reset the ESP32 at the worst moment (sending the alert)**. Three mitigations:
  - a 1000 µF low-ESR capacitor at the modem input;
  - a buck and power board rated ≥ 3 A;
  - short, thick power wires.

  Bench test: send an SMS while on battery only and log for resets.
- **Parked drain on 12 V:** ~150 mA at 5 V is ≈ 70 mA at 12 V, about 1.7 Ah/day. That drains a car battery in weeks if wired to a permanent feed. Either wire it to ignition, or add a sleep mode with motion wake-up. Sleep mode is not implemented (listed in README limitations).

## Assumptions to verify on your board

1. **Mounting:** sensor X points forward, Y left, Z up, and the unit is mounted level on the chassis. Remap axes in `hw_drivers.cpp` if not.
2. **WHO_AM_I:** the MPU6050 returns 0x68 (clones may return 0x70 or 0x98; the driver accepts all three).
3. **ADXL375:** DEVID reads 0xE5 at address 0x53, and the scale is close to 49 mg/LSB (calibrate offsets with a flat 1 g reading).
4. **Modem breakout:** UART is 3.3 V-tolerant (shifter present), PWRKEY polarity, and it accepts a 5 V input.
5. **LTE bands:** the modem variant supports the SIM operator's LTE bands in your area. SMS works on that network (LTE-only networks deliver SMS over IMS or SGs; test it).
6. **Power switchover:** pulling 12 V does not reset the ESP32. The IP5306 class may also shut off at light load; our load is above its threshold, but check.
7. **12 V threshold:** the sense reads > 1.5 V when 12 V is present. Firmware threshold: `extPowerPresent()` in `main.cpp`, equivalent to about 8.3 V on the rail.
8. **GPS cold start:** the fix comes within a few minutes with the antenna facing the sky. Mount the GPS antenna away from the modem antenna.
9. **I2C timing:** with both sensors on the bus, the 200 Hz loop keeps time. Check `esp_timer` jitter on the serial log.
10. **Buzzer:** loud enough inside a closed cabin with the engine running.

## Datasheets and references used

- **ESP32 (pins, strapping, ADC2/Wi-Fi):** ESP32 Series Datasheet; ESP32-WROOM-32 Datasheet (Espressif).
- **MPU6050:** MPU-6000/MPU-6050 Product Specification Rev 3.4 and Register Map Rev 4.2 (InvenSense/TDK).
- **ADXL375:** ADXL375 Data Sheet Rev. B (Analog Devices). Adafruit ADXL375 breakout guide (product 5374).
- **NEO-6M:** NEO-6 u-blox 6 GPS Modules Data Sheet (u-blox).
- **SIM7600:** SIM7600 Series Hardware Design (SIMCom), for VBAT 3.4–4.2 V, 2 A peak, 1.8 V UART. A7670 Series Hardware Design (SIMCom).
- **IP5306:** IP5306 datasheet (Injoinic), for power-path and light-load behaviour.

We used these documents' figures from our own reading, **not** from measurements. Re-check each against the exact
revision you buy.
