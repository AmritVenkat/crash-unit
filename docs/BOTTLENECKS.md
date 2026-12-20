# Six weaknesses and how CrashGuard answers them

Status on 20 Dec 2026. Two weaknesses are fixed in software, two were already in the design, and two need hardware
or partners that money and time, not code, will solve. Each section says which.

| weakness | status | what answers it |
|---|---|---|
| No real-world sensor data | **Tool built; data not yet collected** | phone recorder `/record` + `sim/ml/eval_real.py` |
| Power loss on impact | **Already in the design; untested** | 18650 cell + IP5306 power-path board, `power_cut` flag |
| One-size-fits-all physics | **Already in the code** | three vehicle profiles; two-wheeler fall chain |
| Simple dispatch | **Fixed** | road ETA (OSRM table), ALS/BLS matching; twin also weighs trauma and free beds |
| No physical proof | **Path built; needs the starter kit** | ESP32 telemetry already drives the live control room |
| Two-wheeler price | **Plan** | phone-tethered Lite unit + B2B channels |

## 1. Real-world data: record Indian roads with a phone, today

The model has only seen simulated windows. Hardware is not needed to start fixing that.

- **Recorder:** open `/record` on a phone mounted on a bike or in a car. A *passenger* taps *Pothole*,
  *Speed breaker*, *Hard braking*, *Sharp turn* or *Normal riding* right after the event. The page keeps the last
  4 s, stores them on the phone (no signal needed) and uploads later.
- **Conversion:** `dashboard/recordings.py` rotates gravity onto +z, resamples to 100 Hz and cuts the same 2 s window
  the model uses. Crash labels are refused: crashes are never staged.
- **Score:** `.venv/Scripts/python sim/ml/eval_real.py` prints the false-alarm rate per label for the ML model and the
  fixed threshold, with 95 % intervals. Zero false alarms in 30 windows still means "up to 11 %", so collect
  **at least 100 windows per label** before quoting a number.
- **Target:** 1 hour of riding on mixed city roads gives roughly 100–200 labelled events (ASSUMPTION).

Limits: a phone is not the chassis unit (different mount and vibration path), and this measures false alarms only,
never detection. Real crash data has to come from partners (insurers, fleets, crash-test labs).

**HTTPS:** phones only share motion sensors with secure pages. On the same Wi-Fi, run the server with a self-signed
certificate (Git Bash):

```bash
openssl req -x509 -newkey rsa:2048 -nodes -days 30 -keyout key.pem -out cert.pem -subj "/CN=crashguard-dev"
PYTHONPATH=. .venv/Scripts/python -m uvicorn dashboard.app:app --host 0.0.0.0 --port 8443 --ssl-keyfile key.pem --ssl-certfile cert.pem
```

Then open `https://<PC Wi-Fi IP>:8443/record` on the phone and accept the certificate warning once.

## 2. Power loss: already designed in, needs a bench test

`hardware/BOM.md` and `hardware/WIRING.md` already specify a protected 18650 cell (2600 mAh) and an IP5306-class
power-path board that switches the 5 V rail to the cell **without rebooting the ESP32**. The firmware sets the
`power_cut` flag and the dispatcher sees "vehicle 12 V lost: possible severe damage or fire risk".

Still to do (hardware):
- **Pull test:** cut 12 V during a simulated impact 20 times; pass = no reboot and the alert is sent every time.
- **Hold-up margin:** add a 1 F / 5.5 V supercapacitor on the 5 V rail as a second buffer for the modem's 2 A peaks.
- **Pre-crash buffer:** save the last 2 s ring buffer to flash when `power_cut` sets, so data survives even if the
  cell is damaged. Firmware change, not yet written: no compiler or board was available.

## 3. Vehicle physics: three profiles already exist

`sim/crashsense/config.py` (and the matching `firmware/include/cs_config.h`, checked by a parity test):

| profile | impact threshold | min. duration | tilt for fall/rollover | extra check |
|---|---|---|---|---|
| two-wheeler | 3.5 g | 20 ms | 60° | impact, then fall, then rider not moving for 3 s |
| car | 4.0 g | 30 ms | 90° | Delta-V of at least 6 km/h |
| truck | 3.0 g | 30 ms | 40° | Delta-V of at least 5 km/h (heavier, longer pulse) |

A truck hitting a lighter vehicle feels a small pulse; the truck's unit is tuned lower for that reason, but these
thresholds are heuristics, not validated. Section 1's recordings, split by vehicle type, are how to tune them.

## 4. Dispatch: fixed

- **Device alerts (`/control`):** the ambulance is now chosen by **road driving time** (one OSRM table request over
  the 4 nearest units), not straight-line distance. Offline, it falls back to straight-line at 30 km/h and says so.
- **ALS/BLS:** RED, two-wheeler and rollover alerts go to an ALS unit first. If none is free, the nearest BLS unit is
  offered with "ALS still needed" in the log.
- **Digital twin (`/admin`):** already picks by road ETA on the city grid, sends ALS for severe crashes, and picks the
  hospital by trauma capability and free beds.
- **Dispatcher override:** either page lets the dispatcher change the ambulance or hospital.

Not solvable in code: **real bed readiness**. That needs a live feed from hospitals or the state 108 system. Until
then, OpenStreetMap hospitals stay labelled `TRAUMA: UNVERIFIED`.

## 5. Physical proof: the pipeline is ready for a board

The live path already exists: the ESP32 streams its MPU6050 and button signals to `/api/telemetry`, and a hard
shake creates a **LIVE HARDWARE** incident in `/admin`. The starter kit in `hardware/STARTER_BUILD.md` (ESP32 +
MPU6050, buzzer, LED, two buttons) is enough for a hardware-in-the-loop demo.

Bench plan, about one day once the parts arrive:
1. **Flash** the starter firmware and confirm telemetry appears in `/admin`.
2. **Drop test:** drop the board in a padded box from 0.5 m and 1 m, 10 times each. Record detections.
3. **Tilt test (two-wheeler profile):** tip it past 60° and hold still 3 s; pass = alert after the cancel window.
4. **Cancel test:** trigger, press CANCEL at 5 s; pass = no alert, no family push.
5. **Repeatable impacts:** a pendulum (a 1 kg mass on a 1 m string hitting the mounted board) gives the same pulse
   every swing, so thresholds can be compared run to run.
6. **Film it** for the demo video: board shaken, incident on screen, phone receives the ntfy alert.

## 6. Two-wheeler price: a Lite unit and someone else paying

₹6,400 suits fleets and cars. For commuter bikes, cut the hardware and move the radio to the rider's phone.

**CrashGuard Lite (ASSUMPTION prices, single-unit retail; get quotes):**

| part | job | ≈ ₹ |
|---|---|---|
| ESP32-C3 mini board | detector + Bluetooth LE to the phone | 250 |
| MPU6050 | accelerometer + gyro | 150 |
| 12 V→5 V buck + 500 mAh LiPo + charger/protection | power and backup | 250 |
| buzzer, LED, CANCEL and SOS buttons | occupant interface | 60 |
| enclosure + chassis mount | | 150 |
| **total** | | **≈ 860** |

What changes: GPS, 4G and SMS come from the rider's phone over Bluetooth, so a **companion phone app is needed (not
built)**. If the phone is dead or absent, the unit can only sound the buzzer, so Lite must say that plainly.

**Who pays (to be tested with partners):**
- **Insurers:** fund the unit against a premium discount or faster claims (a crash record with Delta-V and time).
- **Delivery and taxi fleets:** buy in bulk for rider safety and duty-of-care.
- **Vehicles that already must carry a tracker:** commercial vehicles fit AIS-140 trackers by rule; CrashGuard's
  detector can be an add-on to that box instead of a second device.
- **OEM fitment:** at factory volume, the Lite parts cost far less than retail.
