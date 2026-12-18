# Crash Detection & Severity Unit — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a chassis-mounted crash detection and severity unit (ESP32 firmware and a Python reference that runs the same logic), plus a dispatcher/ambulance dashboard. Validate it on replayed data and package it for the IIT Madras Road Safety Hackathon 2027, Theme 3. Submission deadline: 20 Dec 2026.

**Architecture:** Python reference code in `sim/crashsense/` holds the detection, severity and comms logic. It is the "spec in code". The C++ firmware in `firmware/` mirrors it. Shared CSV test vectors in `tests/vectors/` prove the two agree. A FastAPI + Leaflet dashboard takes JSON (HTTP) or raw SMS text. The replay harness feeds recorded or synthetic traces through the Python reference and writes `docs/RESULTS.md`.

**Tech Stack:** Python 3.12, numpy, pytest, FastAPI, uvicorn, Leaflet 1.9 + Leaflet Routing Machine (CDN), PlatformIO (espressif32, Arduino framework), Unity (PlatformIO test), Wokwi, python-pptx (deck), Playwright (screenshots).

**Spec:** The user's project brief, pasted in chat on 2026-12-19. A copy goes in `docs/BRIEF.md` in Task 0.

## Global Constraints

- Honesty: never invent results. Never claim hardware was built or tested unless the user confirms it. Mark every simulated part `SIMULATED`. Record failures and limits in the README.
- Every assumption gets an `ASSUMPTION:` tag in the code or doc where it lives. All tags are collected in `docs/ASSUMPTIONS.md`.
- Severity is labelled: "heuristic, calibrated to the CDC/AACN 20%-severe-injury-risk idea, not validated for two-wheelers".
- No driver app. The dashboard has a dispatcher view and a read-only ambulance view.
- Route line label: "estimate, dispatcher decides". Hospital data label: "static data".
- Cancel window: 15 s. Pre-crash ring buffer: 10 s.
- SMS payload: ≤160 chars (GSM-7 charset only).
- `docs/animated-circuit.svg`: SMIL/CSS only, no `<script>`, under ~300 KB.
- Video: 2 min (20 s problem, 70 s demo, 30 s impact). Everything shown must run from this repo.
- Commit after every phase. Do not use the team-build skill.

## Review Focus

1. **No GPS fix at crash time.** Payload carries the last known fix with a `stale_fix` flag and the fix age. Without a fix it sends `lat/lon = null` and a `no_fix` flag. The dashboard shows "location unknown — call back" and draws no route. Tests: `test_payload_no_fix`, `test_dashboard_no_fix`.
2. **MPU6050 saturates at ±16 g in a real crash.** Peak G and Delta-V must switch to the ADXL375 channel when |a| ≥ 15.5 g on any MPU axis. Test: `test_severity_uses_highg_when_mpu_clips`.
3. **Same event arrives twice (HTTP and SMS, or SMS retry).** The dashboard keeps one incident per `event_id` and records both channels. Test: `test_dashboard_dedup_http_and_sms`.
4. **Cancel pressed after the window closes, or SOS pressed during a cancel window.** Late cancel is ignored and logged. SOS escalates at once with the `manual_sos` flag. Tests: `test_cancel_after_timeout_ignored`, `test_sos_during_window_sends_now`.
5. **12 V cut during or right after impact.** The unit runs on its backup cell and the alert still goes out with the `power_cut` flag. Test: `test_power_cut_flag` (Phase 1). The battery path is shown in the Wokwi mock and in the animated SVG.

---

## Repo layout (locked)

```
firmware/        platformio.ini, src/, include/, test/ (Unity, native + esp32 envs)
sim/crashsense/  config.py filters.py ringbuffer.py detector.py severity.py payload.py sms.py outbox.py
sim/replay.py    replay harness CLI      sim/synth.py   synthetic trace generator
dashboard/       app.py routing.py hospitals.py static/ (dispatcher.html, ambulance.html, app.js, style.css)
hardware/        BOM.md WIRING.md SAFETY.md schematic.svg photos/README.md wokwi/{diagram.json,sketch.ino,README.md}
data/            hospitals.csv SOURCES.md  datasets/ (gitignored raw downloads)
docs/            PLAN.md BRIEF.md ASSUMPTIONS.md ARCHITECTURE.md RESULTS.md IDEA_SUBMISSION.md DECK_OUTLINE.md VIDEO_SCRIPT.md animated-circuit.svg deck.pptx
tests/           test_*.py   vectors/*.csv (shared Python/C++ vectors)
```

## Fixed design decisions (ASSUMPTIONs, all tunable in config)

- **Sample rate:** a 200 Hz fused stream. The ADXL375 is read at 800 Hz and its peak is held per 5 ms sample, so short high-g spikes are not lost.
- **Axes:** x = forward, y = left, z = up. The unit is mounted level on the chassis. Mounting orientation is calibrated at auto-zero.
- **Auto-zero:** when GPS speed < 0.5 km/h for ≥ 3 s, average 2 s of accel to get the gravity vector and gyro bias.
- **Gravity compensation:** subtract the rotated gravity vector. Orientation comes from a complementary filter (α = 0.98) on gyro + accel.
- **SMV:** sqrt(ax²+ay²+az²) after gravity removal, in g. Low-pass: 2nd-order Butterworth, 50 Hz cut-off, a stand-in for the CFC-60 idea (SAE J211).

Vehicle profiles (`sim/crashsense/config.py` and `firmware/include/profiles.h`; values must match):

| profile | impact SMV (g) | min duration (ms) | rollover angle (°) | inactivity check |
|---|---|---|---|---|
| two_wheeler | 3.5 | 20 | 60 (lean beyond normal riding) | yes: SMV < 0.3 g variance for 3 s |
| car | 4.0 | 30 | 90 | no |
| truck | 3.0 | 30 | 40 | no |

These are starting points, not validated. Replay results (Phase 4) may change them. Every change is recorded in RESULTS.md.

Severity (heuristic):

- **RED:** ΔV ≥ 30 km/h, or peak ≥ 20 g, or rollover, or (impacts ≥ 2 and ΔV ≥ 20 km/h).
- **YELLOW:** ΔV ≥ 15 km/h or peak ≥ 8 g.
- **GREEN:** everything else, plus manual SOS with no impact.

ASSUMPTION: the 30 km/h RED line is a stand-in for the AACN ~20% ISS15+ risk band. Cite the source. Mark it as not validated for two-wheelers.

**Impact window:** opens when SMV crosses the impact threshold. It closes when SMV < 1.5 g for 50 ms, or after 300 ms at most. ΔV = |∫a dt| over the window only, in the horizontal plane. Direction = atan2(ay, ax) at the window's peak, binned F/R/L/B. Multi-impact: a new window opening within 5 s of the last one counts as another impact.

**State machine:** `IDLE → IMPACT → (two_wheeler: ROLL_CHECK → INACTIVITY_CHECK) → CANCEL_WINDOW(15 s) → ALERT_SENT`, and `CANCEL_WINDOW → CANCELLED`. SOS from any state goes to `ALERT_SENT`.

---

## Task 0: Setup

**Files:** `.gitignore`, `requirements.txt`, `docs/BRIEF.md`, `docs/ASSUMPTIONS.md`, `README.md` (stub), `pyproject.toml` (pytest config)

- [ ] Create a venv at `.venv`. Install numpy, scipy, pytest, fastapi, uvicorn, httpx, python-pptx, playwright and platformio.
- [ ] Check that a host C++ compiler exists. **None was found on 2026-12-19.** PlatformIO `native` tests need one. Plan: install the WinLibs MinGW-w64 portable zip into `~/dev/tools`, without changing the system PATH. If that fails, firmware tests run as an esp32 compile-check only. RESULTS.md must then say "firmware logic not unit-tested on host".
- [ ] Run: `pytest --collect-only` → no errors. Run: `pio --version` → prints a version.
- [ ] Commit `chore: scaffold repo`.

## Phase 1: Detection core

### Task 1.1: Filters + ring buffer

**Files:** `sim/crashsense/filters.py`, `sim/crashsense/ringbuffer.py`, `tests/test_filters.py`

**Produces:**
- `smv(ax, ay, az) -> float`
- `class Butterworth2(fc_hz, fs_hz)` with `.step(x) -> float`
- `class AutoZero` with `.update(sample, gps_speed_kmh) -> bool` and `.gravity -> np.ndarray(3)`
- `class Orientation` with `.update(acc, gyro, dt)`, `.roll_deg`, `.pitch_deg`, `.remove_gravity(acc) -> np.ndarray(3)`
- `class RingBuffer(seconds=10, fs=200)` with `.push(sample)` and `.snapshot() -> list`

**Tests:**
- `test_smv_known_values`: (3, 4, 0) → 5.
- `test_butterworth_attenuates_100hz`: 100 Hz sine amplitude < 0.3 after settling.
- `test_autozero_only_when_stationary`: speed 10 km/h never calibrates. Speed 0 for 3 s calibrates.
- `test_gravity_removed_level_and_tilted`: residual < 0.05 g at 0° and 30° tilt.
- `test_ringbuffer_keeps_last_10s`: push 2500 samples, get exactly 2000 newest back.

- [ ] Write tests → run (FAIL) → implement → run (PASS).

### Task 1.2: Severity

**Files:** `sim/crashsense/severity.py`, `tests/test_severity.py`

**Produces:**
- `class ImpactWindow`, which accumulates samples and has `.closed` and `.peak_g`, `.delta_v_kmh`, `.direction` (`"F"|"B"|"L"|"R"`)
- `classify(peak_g, delta_v_kmh, rollover: bool, impacts: int, manual_sos: bool) -> Literal["GREEN","YELLOW","RED"]`

**Tests:**
- RED, YELLOW and GREEN boundary cases at each threshold listed above.
- `test_delta_v_only_over_window`: a constant 1 g bias after the window closes does not change ΔV.
- `test_direction_bins`: frontal −x pulse → "F". +y pulse → "L".
- `test_severity_uses_highg_when_mpu_clips` (Review Focus 2).

### Task 1.3: Detector state machine

**Files:** `sim/crashsense/config.py`, `sim/crashsense/detector.py`, `sim/synth.py`, `tests/test_detector.py`

**Consumes:** Tasks 1.1 and 1.2.

**Produces:**
- `PROFILES: dict[str, Profile]`
- `class Detector(profile: str)` with `.step(sample: Sample, t: float) -> list[Event]`, `.press_cancel(t)` and `.press_sos(t)`
- `Sample(ax, ay, az, gx, gy, gz, hg_ax, hg_ay, hg_az, gps_speed_kmh, lat, lon, fix_age_s, ext_power: bool)`
- `Event(kind: "ALERT"|"CANCELLED"|"PRE_ALERT", severity, data: dict)`
- `synth.py` makes traces: `crash(profile, dv_kmh, peak_g, rollover)`, `pothole(profile)`, `phone_drop()`, `hard_brake()` and `speed_bump()`. Each returns `list[Sample]` at 200 Hz.

**Tests:**
- Each profile: `crash` → ALERT after 15 s with the expected severity.
- `test_pothole_no_trigger` for all three profiles.
- `test_hard_brake_no_trigger`.
- `test_two_wheeler_needs_roll_and_inactivity`: an impact with no lean → no alert.
- `test_cancel_within_window`.
- `test_timeout_sends_alert` at exactly 15.0 s ± 1 sample.
- `test_cancel_after_timeout_ignored`, `test_sos_during_window_sends_now` (Review Focus 4).
- `test_power_cut_flag`: ext_power goes false within 2 s of impact → alert data has the `power_cut` flag.
- `test_alert_includes_prebuffer`: alert data has 10 s of pre-crash samples.

### Task 1.4: C++ firmware port

**Files:** `firmware/platformio.ini` (envs `esp32dev` and `native`), `firmware/include/{profiles.h,detector.h,filters.h,severity.h}`, `firmware/src/{detector.cpp,filters.cpp,severity.cpp,main.cpp}`, `firmware/test/test_vectors/test_main.cpp`, `tests/vectors/*.csv`, `tests/test_vectors_gen.py`

**Design:**
- Logic files are hardware-free, so they build for `native`.
- `main.cpp` holds the drivers: MPU6050 and ADXL375 on I2C, NEO-6M on UART2, modem on UART1, buzzer, LED, buttons.
- `tests/test_vectors_gen.py` writes input CSVs and the Python detector's expected events.
- The Unity test replays the CSVs through the C++ detector. It asserts the same event kind and severity, with alert time within ±1 sample.

**Steps:**
- [ ] Run: `pio test -e native` → PASS (or the documented fallback from Task 0).
- [ ] Run: `pio run -e esp32dev` → build succeeds.
- [ ] Commit `feat(phase1): detection core python+firmware`.

## Phase 2: Comms

### Task 2.1: JSON payload + compact SMS + outbox

**Files:** `sim/crashsense/payload.py`, `sim/crashsense/sms.py`, `sim/crashsense/outbox.py`, C++ mirrors `firmware/src/{payload.cpp,sms.cpp,outbox.cpp}`, `tests/test_comms.py`

**Produces:**
- `build_payload(event, device_id, vehicle) -> dict`, eCall MSD-inspired. Keys: `v, event_id, device_id, ts_utc, trigger (auto|manual), vehicle_type, lat, lon, fix_age_s, heading, severity, delta_v_kmh, peak_g, direction, impacts, rollover, flags[]`.
- `encode_sms(payload) -> str` and `decode_sms(text) -> dict`.
  - Format: `CS1;<event_id8>;<G|Y|R>;<W|C|T>;<lat5dp>,<lon5dp>|NOFIX;<unix_ts>;dv<int>;pg<int>;<F|B|L|R>;n<int>;f<hex flags>;<crc16 hex4>`
  - Worst case is ~95 chars. The test asserts ≤160 and the GSM-7 charset.
- `class Outbox` with `.enqueue(payload)` and `.tick(now, send_http, send_sms)`.
  - Retry with backoff: 5, 10, 20, 40, 60 s, capped at 60 s.
  - Falls back to SMS after 2 HTTP failures.
  - Suppresses duplicates by `event_id`.

**Tests:** round-trip encode/decode; `len ≤ 160` with worst-case fields; CRC failure → `ValueError`; `test_payload_no_fix`; retry schedule; duplicate enqueue ignored; HTTP fail → SMS sent once.

**Steps:**
- [ ] The C++ test vectors add SMS strings. C++ encode must equal Python encode byte for byte.
- [ ] Commit `feat(phase2): comms`.

## Phase 3: Dashboard

### Task 3.1: Hospital data

**Files:** `data/hospitals.csv`, `data/SOURCES.md`, `dashboard/hospitals.py`, `tests/test_hospitals.py`

- **Source:** an OpenStreetMap Overpass query (`amenity=hospital`) for one demo corridor. ASSUMPTION: NH48 Chennai–Kanchipuram–Vellore. The user can change it.
- **Licence:** ODbL. Record the query, date and licence in SOURCES.md.
- **Columns:** `name, lat, lon, emergency (yes|no|unknown), trauma_capable (yes|no|unverified), source, retrieved_on`.
- `trauma_capable` stays `unverified` unless a public source confirms it. The source link goes in SOURCES.md.
- Spot-check 5 coordinates against a second map source. Record the result.
- `nearest(lat, lon, require: "trauma"|"emergency"|None) -> Hospital | None` uses haversine.
- **Test:** `test_nearest_filters_by_capability`, with a fixture CSV.

### Task 3.2: Rules + API

**Files:** `dashboard/rules.py`, `dashboard/app.py`, `dashboard/routing.py`, `tests/test_dashboard.py`

**Produces:**
- `recommend(incident) -> Recommendation(hospital, flags: list[str], advisory_only: bool)`:
  - RED → nearest trauma_capable=yes. If there is none, nearest emergency, with the flag "no verified trauma centre".
  - YELLOW → nearest emergency=yes.
  - GREEN → advisory_only.
  - two_wheeler → "ALS".
  - car/truck with rollover → "EXTRICATION", "FIRE/CARGO RESCUE".
- API:
  - `POST /api/incidents` (JSON)
  - `POST /api/sms` (body = raw SMS text, which is decoded)
  - `GET /api/incidents`
  - `POST /api/incidents/{id}/callback` (logs "call-back requested"; no real telephony — SIMULATED)
- Pages: `GET /` (dispatcher) and `GET /ambulance` (read-only, no buttons).
- `routing.route(a, b) -> {coords, source: "osrm"|"straight_line", label}`. Uses the public OSRM demo server with a 3 s timeout, then falls back to a straight line. ASSUMPTION: the demo server is acceptable for a hackathon demo; its policy forbids heavy use.

**Tests:** one per rule; `test_dashboard_dedup_http_and_sms`; `test_dashboard_no_fix`; OSRM timeout → straight_line (mocked); the ambulance page has no POST controls.

### Task 3.3: Frontend

**Files:** `dashboard/static/*`

- Use the frontend-design skill.
- The page shows: severity badge, vehicle type, ΔV, peak G, map pin, the route base → crash → hospital, the flags, the "call-back to verify" button, the "static data" and "estimate, dispatcher decides" labels.
- The page polls `/api/incidents` every 2 s.
- **Verify:** run uvicorn, then `python sim/replay.py --scenario car_red --post http://localhost:8000`. Take a Playwright screenshot of both views and save it to `docs/img/`.
- [ ] Commit `feat(phase3): dashboard`.

## Phase 4: Validation

### Task 4.1: Replay harness + results

**Files:** `sim/replay.py`, `sim/datasets/boubezoul.py`, `tests/test_replay.py`, `docs/RESULTS.md`

- **Dataset:** try to download the Boubezoul et al. (Data in Brief, 2019) PTW fall dataset.
  - Inspect its format, sample rate and axes.
  - If it fits, write an adapter: resample to 200 Hz and map the axes.
  - If it does not fit (no raw IMU, licence, unreachable), say so in RESULTS.md with the reason. Validation then uses only synthetic data, labelled SIMULATED.
- **Synthetic set:** a seeded grid of crashes per profile (ΔV 10–60 km/h, with and without rollover), plus ≥ 2 h of non-crash driving with potholes, bumps, hard brakes and drops.
- **CLI:** `python sim/replay.py --suite all --out docs/RESULTS.md`
- **Output:** detection rate per profile and severity, false alarms per hour, detection latency (median and p95, impact → PRE_ALERT), a confusion table for severity, and a list of every failure case with its trace id.
- **Caveat:** synthetic results test the logic against our own model of a crash. RESULTS.md must say this in the first paragraph.
- **Test:** `test_replay_metrics_on_tiny_suite`, with known counts.
- [ ] Commit `feat(phase4): validation`.

## Phase 5: Hardware docs

### Task 5.1

**Files:** `hardware/BOM.md`, `WIRING.md`, `SAFETY.md`, `schematic.svg`, `photos/README.md`, `wokwi/*`

- **BOM:** part, purpose, approximate INR cost (labelled "approx., Dec 2026 retail listings, verify") and alternates.
- **WIRING:**
  - Pin map. I2C on GPIO21/22 for MPU6050 (0x68) and ADXL375 (0x53, SDO low). Avoid strapping pins GPIO0/2/5/12/15 for buttons. GPIO34–39 are input-only.
  - Power budget. The 4G module's peak current is up to ~2 A bursts, so it needs its own buck plus a ≥1000 µF bulk capacitor.
  - Logic levels. Most SIM7600/A7670 boards are 3.3 V or 1.8 V UART, so check the breakout. NEO-6M breakouts are 3.3 V tolerant.
  - A "verify on your board" list.
  - Every datasheet value cites the datasheet.
- **schematic.svg:** hand-written SVG block and wiring schematic.
- **Wokwi:** ESP32, MPU6050, buzzer, LED, buttons and slide switch (ext power) are native parts. ADXL375, NEO-6M and the 4G modem are MOCKED with serial-injected values, and the README says so.
- **Verify:** the Wokwi diagram.json parses. The sketch builds with `pio run -e wokwi`. I cannot run the Wokwi simulator headless without a Wokwi CLI token, so it is marked "user to run".
- [ ] Commit `docs(phase5): hardware`.

## Phase 6: Animated circuit SVG

### Task 6.1

**Files:** `docs/animated-circuit.svg`, `README.md`

- Use the frontend-design skill.
- Flow: sensors → ESP32 → filtering → severity → 15 s cancel gate (countdown ring via `stroke-dashoffset` animation) → HTTP/MQTT or SMS fallback → dashboard.
- Packets travel along traces via `<animateMotion>`. Severity pulses green/yellow/red. The backup battery path lights up on a timed power-cut segment.
- **Verify:**
  - `grep -c "<script" docs/animated-circuit.svg` → 0.
  - File size < 300 KB.
  - A Playwright screenshot shows it rendering when loaded through an `<img>` tag.
- [ ] Commit `docs(phase6): animated circuit`.

## Phase 7: Submission pack

### Task 7.1

**Files:** `README.md`, `docs/IDEA_SUBMISSION.md`, `docs/ARCHITECTURE.md`, `docs/DECK_OUTLINE.md`, `docs/deck.pptx`, `docs/VIDEO_SCRIPT.md`

- **Stats:** every statistic is cited with a link. Examples: MoRTH Road Accidents in India 2022/2023, WHO Global Status Report on Road Safety 2023, eCall impact range 2–10% with mixed real-world evidence. Use the research skill against primary sources. If I cannot fetch a figure, it does not go in.
- **Deck:** 10 slides, made with the pptx skill. Render the slides to images and inspect them.
- **Video script:** every demo step is a repo command, e.g. `python sim/replay.py --scenario two_wheeler_red --post ...`.
- [ ] Commit `docs(phase7): submission pack`.

## Final check

- [ ] Run `pytest -q` and `pio test -e native` (or the fallback). Paste the real output into RESULTS.md.
- [ ] Write a table of what is REAL, SIMULATED or UNVERIFIED.
- [ ] Write a user-only checklist: build photos, real-board bench tests (drop test, I2C scan, modem SMS), Wokwi run, video recording, form upload, verifying ASSUMPTIONs on the real board.
