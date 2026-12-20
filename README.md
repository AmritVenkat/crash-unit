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
   - RED goes to the nearest trauma centre, YELLOW to the nearest emergency hospital, GREEN is advisory only.
   - Two-wheelers get an ALS flag; car or truck rollovers get an extrication and fire/cargo rescue flag.
   - Each alert has a call-back-to-verify button.

![Dispatcher view](docs/img/dispatcher.png)

## How it works

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). Nearest-ambulance dispatch: [docs/DISPATCH.md](docs/DISPATCH.md). There is one detection logic with two implementations:
- a Python reference (`sim/crashsense`);
- ESP32 C++ (`firmware/src`).

Shared test vectors prove the two give the same events and the **byte-identical SMS** on 19 simulated scenarios.

## Run it (Windows, macOS or Linux; Python 3.12)

```bash
python -m venv .venv && .venv/Scripts/activate      # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
pytest -q                                           # 136 tests
uvicorn dashboard.app:app --port 8000               # admin: http://localhost:8000/admin (also / and /ambulance)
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
  `data/hospitals.csv` by hand. Alerts carry `gps_fix`. `/admin` shows Delta-V and peak g beside the severity.

| setting | default | what it does |
|---|---|---|
| `CS_NTFY_SERVER` | `https://ntfy.sh` | ntfy server; self-host it for access control |
| `CS_NTFY_TOKEN` | none | bearer token for a protected ntfy server |
| `CS_PUBLIC_URL` | `http://localhost:8000` | base URL put in the family's tracking link |
| `CS_TRACK_SECRET` | random per start | signs tracking links; set it or links stop working after a restart |
| `CS_CONTROL_PHONE` | none | control-room number for the tracking page's call button |

> **Privacy:** anyone who knows an ntfy.sh topic can read it. Use a long random topic name.
> The dashboard has no login, so run it only on a trusted network.

**Real road data and known weaknesses:** record potholes, speed breakers and braking with a phone at `/record`
(passenger only), then run `python sim/ml/eval_real.py` for the real false-alarm rate. How each known weakness is
answered: [docs/BOTTLENECKS.md](docs/BOTTLENECKS.md).

**Firmware:**

```bash
python tests/gen_vectors.py                         # shared vectors for the C++ test
cd firmware
pio test -e native                                  # C++ detector vs Python (needs a host g++)
pio run -e esp32dev                                 # real board build
pio run -e wokwi                                    # Wokwi build, missing parts mocked
```

On Windows, if your path contains spaces:
- set `PLATFORMIO_BUILD_DIR` to a folder without spaces;
- use a g++ installed in a folder without spaces. We used the WinLibs MinGW-w64 build.

To flash the board, copy `firmware/include/device_config.example.h` to `device_config.h` and set the profile,
server URL and SMS number.

## Components

The full list with approximate INR prices and alternates is in [hardware/BOM.md](hardware/BOM.md).

| part | purpose |
|---|---|
| ESP32 | main controller |
| MPU6050 | ±16 g accelerometer and gyro |
| ADXL375 | ±200 g high-g channel |
| NEO-6M | GPS: location and speed |
| A7670 / SIM7600 | 4G modem with SMS fallback |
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
  - Both were fixed, but **tuned on the same 11 runs**. There is no held-out real data.
- **Severity misses:** the 40 misses are all at exactly 15 or 30 km/h, where Delta-V reads about 1–3 % low. The error always picks the lower class.
- **Simulated results** test our logic against our own crash model, not real crashes.

## Limitations

- **Untested hardware:** no hardware built, so no bench, drop or vehicle tests. The power switchover and modem peak current are untested.
- **Unvalidated severity:** the heuristic thresholds are not validated, especially for two-wheelers and trucks.
- **Speed gate:** it fails open without GPS, which allows more false alarms. A vehicle hit while parked is ignored unless SOS is pressed.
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
