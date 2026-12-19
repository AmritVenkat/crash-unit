# Starter build: simulate first, then build

This is a cut-down unit built from parts you can buy today. It runs the **same detection firmware** as the full
unit, built with `pio run -e starter`.

| part | job | in the full unit? |
|---|---|---|
| ESP32 dev board, 30-pin | brain; **Wi-Fi replaces the 4G modem** | yes, plus a modem |
| MPU6050 (GY-521) | motion sensor, ±16 g + gyro | yes |
| Active buzzer | 15 s cancel-window alarm | yes |
| LED + 220 Ω | alert light | yes |
| 2 push buttons | CANCEL and SOS | yes |
| Breadboard + jumpers | connections | no (soldered) |
| USB power bank | power | no (12 V + backup cell) |

**Left out and what that means:**

| missing part | effect in the starter build |
|---|---|
| NEO-6M GPS | No location: the dashboard shows "location unknown" with no route. No speed: the speed gate fails open (flag `speed_unknown`), so tipping the board at a desk can trigger an alert. |
| ADXL375 (±200 g) | Peak g is clipped at 16 g, so RED by peak g alone is capped. |
| 4G modem | Alerts go over Wi-Fi to the dashboard on your laptop. The "SMS" is **SIMULATED**: the same text is posted to the dashboard's `/api/sms`. |
| 12 V sense, backup cell | No power-cut detection. |

> A desk test proves the firmware, the wiring and the alert path. It does **not** prove crash detection on a
> vehicle: you cannot make a real crash pulse by hand.

## Step 1: simulate in Wokwi (no parts needed)

The Wokwi diagram matches this kit exactly. Follow [wokwi/README.md](wokwi/README.md).

## Step 2: wire it

![Starter kit wiring diagram](starter_wiring.png)

| from | to ESP32 pin | note |
|---|---|---|
| MPU6050 VCC | 3V3 | GY-521 boards take 3.3–5 V; use 3V3 |
| MPU6050 GND | GND | |
| MPU6050 SDA | D21 | the GY-521 already has pull-up resistors |
| MPU6050 SCL | D22 | |
| MPU6050 AD0 | leave unconnected | address 0x68 |
| Buzzer + (long leg) | D25 | see the buzzer note below |
| Buzzer − | GND | |
| LED long leg (anode) | 220 Ω, then D33 | |
| LED short leg | GND | |
| CANCEL button | D32 and GND | internal pull-up; no resistor needed |
| SOS button | D13 and GND | hold 2 s to send |

**Buzzer note:**
- **3-pin buzzer module** (VCC, GND, I/O): wire VCC to 3V3, GND to GND and I/O to D25.
- **Bare 2-pin buzzer:** it may draw more current than an ESP32 pin should supply (about 12 mA is comfortable).
  - Best: add an NPN transistor (BC547 or 2N2222, about ₹5) with a 1 kΩ base resistor: D25 → 1 kΩ → base, emitter to GND, buzzer between 5V (VIN) and the collector.
  - Wiring it straight to D25 usually works, but it runs the pin past its comfortable rating. Your choice.

**Mounting:** lay the MPU6050 flat, chip side up. The firmware assumes X points forward, Y left and Z up.
A 30-pin ESP32 covers most of one breadboard, so put the MPU6050, buttons and LED on a second breadboard, or on the free rows.

## Step 3: flash it

1. Copy `firmware/include/device_config.example.h` to `firmware/include/device_config.h`. This file is git-ignored, so your Wi-Fi password stays out of the repo.
2. Edit `device_config.h`:
   - `CS_WIFI_SSID`, `CS_WIFI_PASS`: your Wi-Fi. The ESP32 supports 2.4 GHz only.
   - `CS_ALERT_URL`: `http://<laptop IP>:8000/api/incidents`
   - `CS_SMS_SIM_URL`: `http://<laptop IP>:8000/api/sms`
   - Find the laptop IP with `ipconfig` (IPv4 address). The phone and laptop must be on the same Wi-Fi.
3. Connect the ESP32 by USB, then run:
   ```bash
   cd firmware
   pio run -e starter -t upload
   pio device monitor
   ```
   If the upload hangs at `Connecting...`, hold the board's BOOT button until it starts.
4. Start the dashboard so the ESP32 can reach it:
   ```bash
   uvicorn dashboard.app:app --host 0.0.0.0 --port 8000
   ```
   When Windows Firewall asks, allow Python on **private** networks.

## Step 4: bench tests (record what happens)

After power-on, leave the board **flat and still for 5 s**. The firmware learns which way is down.

| # | do | expect | pass? |
|---|---|---|---|
| 1 | power on | serial: `mpu=1`, `Wi-Fi ... ok, IP ...`. A fast-blinking LED means the MPU6050 was not found: check SDA/SCL | |
| 2 | tip the breadboard onto its side (90°) and let go | after about 3 s of stillness: `PRE_ALERT YELLOW`, buzzer and LED beep for 15 s | |
| 3 | repeat 2, press CANCEL within 15 s | `CANCELLED`; nothing appears on the dashboard | |
| 4 | repeat 2 and wait 15 s | `ALERT YELLOW`, `[wifi] POST ... -> 200`; a two-wheeler incident appears on the dashboard (location unknown) | |
| 5 | tip it over, then pick it up within 3 s | no alert (rider moved) | |
| 6 | hold SOS for 2 s | GREEN manual alert on the dashboard | |
| 7 | turn the laptop's Wi-Fi off, repeat 4, turn it on again | serial shows retries; the alert arrives once Wi-Fi is back | |
| 8 | tap the desk hard and bump the board | no alert while it stays flat | |

Write the results into `docs/RESULTS.md` under a new heading, "Starter build bench tests (REAL hardware)".
Add photos to `hardware/photos/`. Only then should the README say the hardware was tested, and only for what you tested.
