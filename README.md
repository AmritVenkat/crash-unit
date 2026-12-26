<p align="center"><img src="docs/animated-circuit.svg" alt="Animated signal flow: sensors, ESP32, filtering, severity, 15 s cancel gate, 4G or SMS fallback, dashboard, and the backup battery taking over on a power cut" width="100%"></p>

# Chassis-mounted crash detection and severity unit

A low-cost unit bolted to the frame of a two-wheeler, car or truck.
- It detects a crash or fall, estimates how bad it is, and gives occupants 15 s to cancel.
- If nobody cancels, it sends location and severity to a dispatcher dashboard: over 4G, or by SMS when data fails.
- The dashboard suggests a hospital and the resources to send. **The dispatcher decides.**

IIT Madras Road Safety Innovation Challenge & Hackathon 2027, **Theme 3: Emergency care that saves crash victims**.

> **Status, honestly:** the software is built and tested in simulation and on one public dataset.
> **No hardware has been built or tested yet.** The firmware compiles for the ESP32 but has never run on a board.
> Every simulated part is labelled SIMULATED. Results, including failures, are in [docs/RESULTS.md](docs/RESULTS.md).

## Problem

- **Scale:** India recorded about **1.73 lakh road deaths in 2023**. Two-wheeler riders were about **45 %** of them,
  and about **68 %** of deaths were in rural areas. These are MoRTH "Road Accidents in India 2023" figures as
  reported by [ThePrint](https://theprint.in/india/20-lives-lost-in-road-accidents-every-hour-in-2023-half-the-victims-bike-riders-delhi-deadliest-city/2358802)
  and [Vikaspedia](https://en.vikaspedia.in/viewcontent/news/road-accidents-in-india?lgn=en). We could not open the
  [MoRTH PDF](https://morth.nic.in/sites/default/files/Road-Accident-in-India-2023-Publications.pdf) automatically;
  the team must confirm the exact numbers in it before submission.
- **Global:** worldwide, road crashes kill about **1.19 million people a year**
  ([WHO Global Status Report on Road Safety 2023](https://www.who.int/publications/i/item/9789240086517)).
- **Delay:** on a rural highway at night, or after a solo two-wheeler fall, nobody may see the crash. Help waits until
  someone finds the victim and calls. Indian law recognises the **"golden hour"** after a traumatic injury: Motor
  Vehicles (Amendment) Act 2019, section 2(12A).
- **Existing systems** either cost too much for the vehicles most at risk (OEM eCall-style telematics), or only send a
  location without saying how bad the crash was.

## Solution

1. **Detect** on the chassis, not the phone: SMV filtering, gravity removal, a speed gate and vehicle profiles.
   - Two-wheelers use an impact, then fall, then rider-not-moving chain. A low-side slide is caught by tilt alone.
2. **Estimate severity** (GREEN/YELLOW/RED). Inputs: peak g (MPU6050, plus an ADXL375 up to 200 g), Delta-V
   integrated over the impact window only, impact direction, impact count and rollover.
   - **Heuristic**, calibrated to the CDC/AACN "20 % severe-injury risk" idea. **Not validated for two-wheelers.**
3. **Confirm:** a 15 s buzzer and LED window with a CANCEL button, plus a manual SOS button.
4. **Deliver:** a JSON alert over 4G (inspired by the eCall minimum set of data). The fallback is a ≤160-character SMS
   with a CRC, using a retry queue with duplicate suppression. A backup cell keeps it running if the crash cuts 12 V.
5. **Dispatch:** a FastAPI + Leaflet dashboard with a dispatcher view and a read-only ambulance view.
   - RED goes to the Level 1 hospital that is fastest by road (within 60 min, else the nearest hospital). YELLOW goes
     to the nearest Level 1 or general emergency hospital. GREEN is advisory only.
   - Two-wheelers get an ALS flag; car or truck rollovers get an extrication and fire/cargo rescue flag.
   - Each alert has a call-back-to-verify button.

![Dispatcher view](docs/img/dispatcher.png)

## Architecture

```mermaid
flowchart LR
  subgraph V["On the vehicle: firmware/"]
    S["MPU6050, ADXL375*, GPS*"] -->|200 Hz| D["ESP32 detector<br/>fixed C++ rules"]
    D --> C{"15 s buzzer<br/>CANCEL?"}
    C -->|not pressed| F[("Flash<br/>saved before sending")]
  end
  P["Android app: phone/android/<br/>GPS and speed for the kit,<br/>alert relay, crash alarm"]
  F -->|"Wi-Fi or 4G* JSON, else SMS"| I
  F <-->|Bluetooth LE| P
  P -->|mobile data or SMS| I
  subgraph SV["Server: dashboard/ (FastAPI, WebSockets, SQLite)"]
    I["Alert intake<br/>merge copies by event id"] --> N["ntfy push<br/>family and app"]
    I --> A["Nearest ambulance<br/>by OSRM road time,<br/>60 s to accept, then next"]
    I --> H["Hospital<br/>RED: Level 1<br/>YELLOW: Level 1 or ER"]
  end
  N -.-> P
  subgraph SIM["Simulation: sim/"]
    L["/lab virtual board<br/>29 scenarios"]
    T["Digital twin<br/>/admin, /hospital, /hazards"]
    M["sim/ml: Random Forest class,<br/>severity regressor,<br/>Isolation Forest anomaly"]
    M --> T
  end
  L -->|same alerts as a real unit| I
  L -->|telemetry| T
```

\* Full Unit only. SMS from the unit needs its 4G modem; with the Starter Kit the phone sends it.

### Detection runs in two stages

| | Stage 1: on the unit | Stage 2: on the server |
|---|---|---|
| Code | `firmware/src/cs_detector.cpp`, mirrored by `sim/crashsense` | `sim/ml/` |
| Method | fixed rules, no machine learning | Random Forest class, gradient-boosted severity (Delta-V), Isolation Forest anomaly score |
| Job | **decides whether to alert** | second opinion for the dispatcher |
| Needs a network | no | yes |
| Trained on | thresholds set by hand | **simulated** windows only |

- **Time budget:** the detector takes one sample every 5 ms (200 Hz), so each step must finish inside 5 ms. We have
  not measured it on a board yet.
- **Decision time:** an impact in a car or truck starts the countdown when the impact window closes. A two-wheeler
  is only confirmed after the bike has gone down and stayed still for 3 s. That wait prevents false alarms.
- If the server or its models are down, the unit still detects, warns and queues the alert.

### An alert survives a power cut

When the 15 s countdown ends, the alert is written to flash (NVS) **before** anything is sent, over any link. It stays
there until the server acknowledges it, and is sent again after a restart. The order is tested in C++ and Python. It has
not been tested by pulling the plug on a real board.

More: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), dispatch in [docs/DISPATCH.md](docs/DISPATCH.md), virtual board in
[docs/VBOARD.md](docs/VBOARD.md). The detector exists twice, in Python (`sim/crashsense`) and C++ (`firmware/src`).
Shared test vectors prove the two give the same events and the **byte-identical SMS** on 19 simulated scenarios.

## Two builds

| | Starter Kit | Full Unit |
|---|---|---|
| Cost | about ₹640, plus buttons, breadboard and jumpers | about **₹6,400** (₹4,100 without the ADXL375) |
| Sensors | MPU6050 (±16 g) | MPU6050, ADXL375 (±200 g), GPS |
| Link | Wi-Fi, or the phone over Bluetooth | 4G with SMS fallback |
| Position and speed | from the phone | own GPS |
| Power | USB power bank | vehicle 12 V with backup cell |
| Firmware | `pio run -e starter` | `pio run -e esp32dev` |
| Guide | [STARTER_BUILD.md](hardware/STARTER_BUILD.md) | [BOM.md](hardware/BOM.md), [WIRING.md](hardware/WIRING.md) |

Both run the same detector.

## Pages

| page | for |
|---|---|
| `/admin` | control room on the digital twin (simulated fleet, labelled) |
| `/control`, `/crew/<unit>` | dispatcher and ambulance crew for real alerts |
| `/lab` | virtual ESP32 board: run any of 29 crash and road scenarios through the real alert path |
| `/hospital`, `/hazards`, `/unit` | emergency department screen, road hazard map, one vehicle's live sensors |
| `/b/<device>` | what a bystander sees after scanning the vehicle's QR sticker (`/qr/<device>`): call 112, share the spot |
| `/phone` | connect the Android app to crash alerts |
| `/track/<event>?k=<token>` | read-only status for the family |
| `/record` | record road data with a phone |

## Android app

[phone/README.md](phone/README.md). It rings the phone when a unit reports a crash, links to the Starter Kit over
Bluetooth, and shows how to build the unit.

1. Install `phone/android/app/build/outputs/apk/debug/app-debug.apk`.
2. Open `/phone` on the dashboard. Type its alert code in the app's **Alerts** tab, or scan the QR code.
3. Turn on alerts, then send a test alert.

## Run it (Windows, macOS or Linux; Python 3.12)

```bash
python -m venv .venv && .venv/Scripts/activate      # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
pytest -q                                           # 211 tests
uvicorn dashboard.app:app --port 8000               # then open http://localhost:8000/admin
python sim/watch.py                                 # live log in a second terminal
python sim/demo_live.py                             # scripted SIMULATED crashes + dispatcher actions
python sim/replay.py --list                         # simulated scenarios
python sim/replay.py --scenario car_red --post http://localhost:8000
python sim/replay.py --scenario tw_fall --post http://localhost:8000 --channel sms --realtime
python sim/replay.py --suite all                    # regenerates docs/RESULTS.md (needs the dataset for section A)
```

**Family alerts, tracking page and dispatcher controls:**

- **ICE profile per vehicle:** in `/admin`, open *Crash units*, pick a vehicle and fill in *Emergency contact*.
  Profiles are saved to `data/ice_profiles.json` (git-ignored; see `data/ice_profiles.example.json`).
- **Family push (ntfy):** when an alert leaves the cancel window, the contact's ntfy topic gets one urgent push
  with a Google Maps link and a tracking link. A CANCEL during the countdown sends nothing. A dispatcher's
  *Mark false alarm* sends one CANCELLED follow-up with the same event id. 4G and SMS copies never notify twice.
  Delivery runs on a background thread, so it never delays dispatch.
- **Tracking page:** `/track/<event_id>?k=<token>` is read-only and shows severity, ambulance, hospital, a map link, a
  call button and a Jitsi voice room. Without the token it returns 404. Medical details stay in `/admin`.
- **Dispatcher override:** in `/admin`, an open incident has *Dispatcher actions*: change the ambulance or hospital,
  or mark it a false alarm. `/control` has *Mark false alarm* too.
- **Honest labels:** OpenStreetMap hospitals show `TRAUMA: UNVERIFIED` until `trauma_capable` is set to `yes` in
  `data/hospitals.csv` by hand. Six Chennai hospitals carry a `trauma_level` **for the demo only**
  (`data/trauma_levels_demo.csv`); the pages show them as `DEMO TAG, unverified`. Alerts carry `gps_fix`. `/admin` shows Delta-V and peak g beside the severity.

| setting | default | what it does |
|---|---|---|
| `CS_NTFY_SERVER` | `https://ntfy.sh` | ntfy server; self-host it for access control |
| `CS_NTFY_TOKEN` | none | bearer token for a protected ntfy server |
| `CS_PUBLIC_URL` | `http://localhost:8000` | base URL put in the family's tracking link |
| `CS_TRACK_SECRET` | random per start | signs tracking links; set it or links stop working after a restart |
| `CS_ADMIN_TOKEN` | none | turns on the operator login; without it every page is open |
| `CS_DEVICE_AUTH` | `warn` | `enforce` refuses alerts that are not signed by a known device |
| `CS_TRAUMA_DEMO` | `1` | `0` turns off the demo trauma levels |
| `CS_APP_TOPIC` | random, saved | alert code for the Android app |
| `CS_CONTROL_PHONE` | none | control-room number for the tracking page's call button |

> **Privacy:** anyone who knows an ntfy.sh topic can read it. Use a long random topic name.
> The dashboard is open until you set `CS_ADMIN_TOKEN`. Until then, run it only on a trusted network.
> The Starter Kit signs its requests. The Full Unit cannot yet, so it does not work with `CS_DEVICE_AUTH=enforce`.

**Real road data and known weaknesses:** record potholes, speed breakers and braking with a phone at `/record`
(passenger only), then run `python sim/ml/eval_real.py` for the real false-alarm rate. How each known weakness is
answered: [docs/BOTTLENECKS.md](docs/BOTTLENECKS.md).

**Holdout test:** `python sim/crashsense/eval_holdout.py` scores the frozen detector on new recordings in
`data/holdout/` and prints precision, recall and false-positive rate. How to record them with the Starter Kit:
[hardware/README.md](hardware/README.md). **No holdout recordings exist yet.**

**Firmware:**

```bash
python tests/gen_vectors.py                         # shared vectors for the C++ test
cd firmware
pio test -e native                                  # C++ detector vs Python (needs a host g++)
pio run -e starter                                  # Starter Kit
pio run -e esp32dev                                 # Full Unit
pio run -e logger                                   # Starter Kit that also logs raw sensor data
pio run -e wokwi                                    # Wokwi build, missing parts mocked
```

On Windows, if your path contains spaces:
- set `PLATFORMIO_BUILD_DIR` to a folder without spaces;
- use a g++ installed in a folder without spaces. We used the WinLibs MinGW-w64 build.

To flash the board, copy `firmware/include/device_config.example.h` to `device_config.h` and set the profile,
server URL and SMS number.

## Components

These are the parts of the Full Unit. The full list with approximate INR prices and alternates is in [hardware/BOM.md](hardware/BOM.md).

| part | purpose |
|---|---|
| ESP32 | main controller |
| MPU6050 | ±16 g accelerometer and gyro |
| ADXL375 | ±200 g high-g channel |
| ATGM336H or NEO-6M | GPS: location and speed |
| A7670G / SIM7600 | 4G modem with SMS fallback |
| 12 V→5 V buck | runs the unit from the vehicle |
| power-path board + 18650 cell | backup when 12 V is cut |
| buzzer, LED, CANCEL and SOS buttons | occupant interface |

- **Cost:** about **₹6,400 per unit** (single-unit retail estimate), or about ₹4,100 without the ADXL375.
- **Hardware docs:** [wiring and power budget](hardware/WIRING.md), [schematic](hardware/schematic.svg),
  [safety](hardware/SAFETY.md), [Wokwi simulation](hardware/wokwi/README.md), [starter build with parts you can buy today](hardware/STARTER_BUILD.md).

## Results (summary)

Full tables and every failure case are in [docs/RESULTS.md](docs/RESULTS.md).

| test | data | result |
|---|---|---|
| Public PTW fall dataset (Boubezoul et al. 2019, CC BY) | **real**, 11 runs | 4/4 falls alerted, 0/7 manoeuvre runs alerted |
| Crash grid, 3 profiles × dV 10–60 km/h × 4 directions | SIMULATED | 320/320 detected; severity matched 280/320 |
| Potholes, bumps, hard braking, 1 h per profile | SIMULATED | 0 false alarms |
| C++ vs Python | SIMULATED vectors | 19/19 scenarios match, SMS byte-identical |

**Failures and caveats we found:**
- **First dataset run:** the detector caught **0 of 4** real falls.
  - Two causes: gyro drift without GPS, and an inactivity test that relied on gravity.
  - Both were fixed, but **tuned on the same 11 runs**. There is no held-out real data yet; the tool to test on it is ready (see above).
- **Severity misses:** the 40 misses are all at exactly 15 or 30 km/h, where Delta-V reads about 1–3 % low. The error always picks the lower class.
- **Simulated results** test our logic against our own crash model, not real crashes.

## Limitations

- **Untested hardware:** no hardware built, so no bench, drop or vehicle tests. The power switchover and modem peak current are untested.
- **Unvalidated severity:** the heuristic thresholds are not validated, especially for two-wheelers and trucks.
- **Speed gate:** it fails open without GPS, which allows more false alarms. A vehicle hit while parked is ignored unless SOS is pressed.
- **Alert delivery:** the phone app needs internet and a running dashboard. It has not been tested on every phone brand; some stop background apps.
- **Unverified hospital data:** the OSM snapshot has every trauma capability marked unverified, and emergency tags are sparse.
- **Demo-only services:** the call-back is simulated (no telephony). Routing uses the public OSRM demo server, which receives the crash location.
- **No sleep mode:** on a permanent 12 V feed the unit would drain the battery. Wire it to ignition.
- **Not certified:** not AIS-140 or automotive-EMC certified.

## Demo and pitch

- Demo video: *(placeholder: add link)*. Script: [docs/VIDEO_SCRIPT.md](docs/VIDEO_SCRIPT.md).
- Pitch deck: [docs/deck.pptx](docs/deck.pptx). Outline: [docs/DECK_OUTLINE.md](docs/DECK_OUTLINE.md).
- Idea submission text: [docs/IDEA_SUBMISSION.md](docs/IDEA_SUBMISSION.md).

## Team

| role | name |
|---|---|
| Hardware and firmware | *(placeholder)* |
| Detection and validation | *(placeholder)* |
| Dashboard and dispatch rules | *(placeholder)* |
| Field liaison (EMS, fleet operators) | *(placeholder)* |

## Licences and data

- **Code:** licence to be chosen by the team.
- **Hospital data:** © OpenStreetMap contributors (ODbL). See [data/SOURCES.md](data/SOURCES.md).
- **Validation dataset:** Boubezoul et al. 2019, CC BY. It is not redistributed here; see the download links in SOURCES.md.
