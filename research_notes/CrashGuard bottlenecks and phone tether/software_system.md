# CrashGuard software and system bottlenecks (code review + external best practice, Dec 2026)

Scope: firmware (ESP32 Arduino), alert transport, security, dashboard (FastAPI), integration with Indian emergency systems, testing, code health, phone-BLE tether. Code findings cite `path:line` in `C:\Users\Amrit V U\dev\crash-unit` (read 23 Dec 2026). Current build: ESP32 + MPU6050 starter kit, Wi-Fi only, no GPS, no SIM.

Priority key: **P0** = can lose or fake a real crash alert. **P1** = reliability or ops risk before any pilot. **P2** = hygiene.

## Firmware: loop structure, timing, watchdog, power, persistence, OTA, identity

### Takeaway
The detector logic is solid and parity-tested, but the runtime around it is a single Arduino `loop()` with blocking I/O, RAM-only state and no watchdog, OTA, heartbeat or persistent outbox. The worst real bug: when there is no GPS and no NTP time, the event_id is built from uptime seconds, so a genuine second crash after a reboot can be dropped as a "duplicate".

### Cited Findings
- **P0 event_id collision without a clock.** `main.cpp:131-135`: epoch comes from GPS, then NTP (starter build only). Otherwise it is `(long)e.t`, which is uptime in seconds. `cs_comms.cpp:40-44` builds `event_id = crc32("<device_id>:<epoch>")`. With no GPS fitted and no Wi-Fi at crash time (no NTP sync), two crashes in separate power cycles at the same uptime second get the same id. The dashboard `upsert` then logs "Repeat copy ... ignored" and drops the second one (`dashboard/app.py:362-388`). The JSON `ts_utc` also reads 1970. — [firmware/src/main.cpp](firmware/src/main.cpp), [firmware/src/cs_comms.cpp](firmware/src/cs_comms.cpp), [dashboard/app.py](dashboard/app.py)
- **P0 shared default device id.** `device_config.example.h:4` sets `CS_DEVICE_ID "CU-0001"`. `main.cpp:20-24` silently falls back to the example if `device_config.h` is missing. Every unit flashed that way shares one id, and with the uptime epoch above, ids collide across units too. Fix: derive the id from the eFuse MAC (`ESP.getEfuseMac()`) and add a random 32-bit boot nonce or a monotonic NVS counter to the event_id. — [firmware/include/device_config.example.h](firmware/include/device_config.example.h)
- **P0 outbox is RAM-only, 4 slots, gives up after about 1 hour.** `cs_comms.h:33` sets `CAP = 4`. `cs_comms.cpp:148` returns false when the outbox is full, and `main.cpp:136` ignores that return value (the alert is lost silently). `cs_comms.cpp:167` marks an item done after 60 failed HTTP attempts, which at a 60 s backoff cap (`cs_comms.cpp:12`) is roughly 57 min. A brownout or reset on impact loses every queued alert and the dedupe ring `seen_` (`cs_comms.h` Item/seen_ fields). — [firmware/src/cs_comms.cpp](firmware/src/cs_comms.cpp)
- ESP-IDF NVS is built to survive power loss at any moment: "one should be able to power off the device at any point and time and then power it back on", and only the pair being written may be lost. Writes persist only after `nvs_commit`. NVS includes wear levelling and suits "many small values, rather than a few large values". For large blobs it recommends FAT on the wear-levelling layer. — [ESP-IDF NVS docs](https://docs.espressif.com/projects/esp-idf/en/stable/esp32/api-reference/storage/nvs_flash.html)
  - Fit: an `AlertMsg` is under 200 B, so persist the outbox (and a boot counter) in NVS. Commit at enqueue and on delivery. Put the pre-crash buffer (below) in a file system partition (LittleFS/FAT), not NVS.
- **P0/P1 blocking comms freeze the device for up to minutes.** `main.cpp:256-263` runs `outbox.tick()` inline. The code comment claims this is safe "because detection is not needed meanwhile". Worst cases, from the timeouts: the modem HTTP path waits up to 1+2+2+5+10+30+1 s ≈ 51 s (`hw_drivers.cpp:116-129`, `AT+HTTPACTION` 30 000 ms at `:128`). The SMS path waits up to 5+60 s (`hw_drivers.cpp:108-111`). During that time nothing works: no secondary-impact or rollover detection, no SOS long-press (`main.cpp:238-246`), no buzzer or LED, no "occupant moving" check. After the call, `main.cpp:262` resyncs the tick, so those samples are simply skipped. The starter-build Wi-Fi POST is shorter (`main.cpp:89` sets a 3 s read timeout, but the HTTPClient connect timeout is separate). — [firmware/src/hw_drivers.cpp](firmware/src/hw_drivers.cpp)
  - Fix: split into two FreeRTOS tasks. A sensor/detector task pinned to core 1 runs at high priority, woken by an `esp_timer` or the MPU data-ready interrupt. A comms task on core 0 (where Wi-Fi/BT run in Arduino-ESP32) is fed by a FreeRTOS queue. Rewrite the modem AT layer as a non-blocking state machine.
- **P1 200 Hz tick timing.** The tick is software-polled (`main.cpp:201-202`, `next_tick_us += 5000`). The sensor is read by register poll, not from the FIFO or the data-ready interrupt (`hw_drivers.cpp:39-47`, MPU at 200 Hz via `SMPLRT_DIV` `:34`). Polling at the same nominal rate as the sensor's sample clock gives duplicate or skipped samples and jitter, and `s.t` is wall time, not sample time (`main.cpp:229`). On a failed I2C read, `main.cpp:204` `return`s with no counter, fault flag or report, so a sensor lost after impact (loose connector, bus lockup) silently stops detection. Fix: use the MPU6050 FIFO or the INT pin, count I2C errors, re-init the bus after N failures, and report a `sensor_fault`. — [firmware/src/main.cpp](firmware/src/main.cpp)
- **P1 boot fault path is silent.** `main.cpp:178-184`: if the MPU is not found, the unit blinks forever and never tells the server. Fleet operators cannot tell a dead unit from a quiet vehicle. — [firmware/src/main.cpp](firmware/src/main.cpp)
- **P1 no heartbeat or telemetry from firmware.** `docs/BOTTLENECKS.md` §5 says "the ESP32 streams its MPU6050 and button signals to `/api/telemetry`". The dashboard endpoint exists (`dashboard/twin.py:152-156`), but no firmware file sends it: grep of `firmware/` for "telemetry" finds nothing. The doc and the code disagree. Without a heartbeat, the server cannot detect an offline unit. — [docs/BOTTLENECKS.md](docs/BOTTLENECKS.md), [dashboard/twin.py](dashboard/twin.py)
- **P1 watchdog.** By default the ESP-IDF Task Watchdog watches only the idle task of each CPU. On timeout it "only logs a warning and a backtrace, and the app keeps running" unless `CONFIG_ESP_TASK_WDT_PANIC` is set. Tasks must opt in with `esp_task_wdt_add()` and feed it with `esp_task_wdt_reset()`. — [ESP-IDF Watchdogs](https://docs.espressif.com/projects/esp-idf/en/stable/esp32/api-reference/system/wdts.html)
  - The firmware never subscribes `loop()` (no `esp_task_wdt_*` / `enableLoopWDT` in `firmware/src`). Fix: subscribe the detector task with a 1-2 s timeout and panic on timeout. Then persist "rebooted by WDT" plus the outbox in NVS so a hung unit recovers and still sends its alert.
- **P1 pre-crash buffer RAM-only, stored twice.** `cs_detector.h:56-57,108-110`: `ring_[RING_N=2100]` plus a `pre_[PRE_N=2000]` copy; `main.cpp:28` says "~80 KB". `docs/BOTTLENECKS.md` §2 admits "save the last 2 s ring buffer to flash when `power_cut` sets ... not yet written". Fix: on ALERT (and on power_cut), write the `pre_` snapshot (~40 KB) to a LittleFS/FAT file from the low-priority task. Upload it later over Wi-Fi or BLE. Keep only one RAM copy by snapshotting indices. — [firmware/include/cs_detector.h](firmware/include/cs_detector.h)
- **P1 brownout/power.** The starter build reports external power as always present (`main.cpp:41-43`), so `power_cut` is never exercised. The brownout or reset-on-impact pull test in `docs/BOTTLENECKS.md` §2 is still to do (hardware). In software, read `esp_reset_reason()` at boot and report `ESP_RST_BROWNOUT`/`ESP_RST_TASK_WDT` with the next heartbeat. (I did not fetch the brownout docs; `esp_reset_reason` is standard ESP-IDF but uncited here.)
- **P1 no OTA.** `platformio.ini` has no partition or OTA setup, and the code has no OTA. ESP-IDF OTA needs "at least two OTA app slot partitions (`ota_0` and `ota_1`) and an OTA Data Partition". With `CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE`, a new image that does not call `esp_ota_mark_app_valid_cancel_rollback()` is "rolled back upon reboot". Signed-update checks work "even without enabling hardware secure boot" (`CONFIG_SECURE_SIGNED_APPS_NO_SECURE_BOOT`). — [ESP-IDF OTA](https://docs.espressif.com/projects/esp-idf/en/stable/esp32/api-reference/system/ota.html)
  - Fit: thresholds are "ASSUMPTION, not validated" (`cs_config.h:4`), so field units will need re-tuning. OTA with rollback is a must before any pilot. Mark the image valid only after a self-test passes (IMU detected, Wi-Fi or BLE up).
- **P2 secrets compiled in.** `device_config.example.h:7-13` holds the Wi-Fi SSID and password and the server URL as `#define`s in the binary, with no per-device credential. Fix: provision through NVS at first boot (BLE or SoftAP provisioning). Use flash encryption for production. Store a per-device key (see Security).
- **P2 heap fragmentation.** `hw_drivers.cpp:70-82` grows an Arduino `String` byte by byte in every AT wait. `main.cpp:103` concatenates a `String` per SMS-sim POST. Over long uptimes on an 8-hour-plus vehicle unit, use fixed buffers instead. — [firmware/src/hw_drivers.cpp](firmware/src/hw_drivers.cpp)

### Inferences
- Persisting the outbox to NVS and building the event_id from MAC + boot counter + per-boot sequence removes the two P0 data-loss paths cheaply (est. under 100 lines).
- The dual-core task split is the single biggest firmware change. It also prepares for BLE, which needs a responsive stack while the detector keeps running.

### Gaps
- The firmware has not been run on hardware (`main.cpp:2`), so jitter, I2C error rate and HTTP latency are unmeasured.
- Arduino-ESP32 core version and its default loop-task WDT behaviour were not checked against current docs.

## Alert transport: HTTP vs MQTT/CoAP, idempotency, acks, no-network behaviour

### Takeaway
Plain HTTP POST with the event_id as an idempotency key is a fine transport. The weak points are elsewhere: the key is not unique (see above), there is no application-level ack beyond the 2xx, and in the starter build the "SMS fallback" goes over the same Wi-Fi, so it is not a fallback at all. MQTT's Last Will gives device-online status for free, which HTTP lacks.

### Cited Findings
- `main.cpp:83-96`: plain `http://` POST, success means any 2xx, and the response body is ignored. `main.cpp:102-104`: the starter build's simulated SMS POSTs to `/api/sms` over the same Wi-Fi link, so when Wi-Fi is down both channels fail together. — [firmware/src/main.cpp](firmware/src/main.cpp)
- The dashboard dedupes and merges by event_id across HTTP and SMS (`dashboard/app.py:362-388`), which is correct idempotency, provided the id is unique. — [dashboard/app.py](dashboard/app.py)
- The SMS text carries a CRC-16 (`cs_comms.cpp:88`). It detects corruption but does not authenticate: anyone can compute it. — [firmware/src/cs_comms.cpp](firmware/src/cs_comms.cpp)
- MQTT Last Will: the broker stores a will message from CONNECT and publishes it on an ungraceful disconnect, including when the client "misses communication within its Keep Alive period". Pattern: a retained `Offline` will on `client/status`, and the client publishes a retained `Online` after connecting. MQTT 5 adds a Will Delay Interval "so brief reconnects don't trigger false alarms". — [HiveMQ MQTT Essentials Part 9](https://www.hivemq.com/blog/mqtt-essentials-part-9-last-will-and-testament/)

### Inferences
- Recommendation: keep HTTPS POST for the alert itself (simple, works through cellular-modem AT stacks and phones). Add (a) a server ack body echoing `event_id` and `incident_status`, so the unit can show a "help notified" LED state, and (b) a 60-300 s heartbeat. MQTT (QoS 1, persistent session, LWT) is the better fit once a fleet exists. QoS 1 gives at-least-once delivery, which the event_id dedupe already handles. CoAP has no advantage here over cellular or Wi-Fi, and phones and modems support it poorly.
- With no network: the unit should keep retrying past 1 hour while powered. It should persist the alert and show a distinct LED/buzzer pattern meaning "NOT delivered". The occupant and bystanders must know help is not coming.

### Gaps
- No measurement of end-to-end latency (impact to dashboard) exists in `docs/RESULTS.md` for real hardware.

## Security: spoofed alerts, TLS cost, per-device keys

### Takeaway
Every dashboard endpoint is unauthenticated, including intake and a full reset. Anyone on the network can inject fake RED crashes, dispatch ambulances or wipe incidents. TLS on an ESP32 costs about 22-42 KB of heap. That is affordable, but with the ~80 KB detector buffers it needs budgeting.

### Cited Findings
- `dashboard/app.py:459-464` (`POST /api/incidents`, accepts any dict, checks only 3 keys) and `:466-478` (`/api/sms`) have no auth. `:640-648` `DELETE /api/incidents` wipes all incidents, the log and the fleet with no auth. Assign, status, unit-position, settings and ICE PUT/DELETE (`:498-682`) are also open. Only `/track` uses an HMAC token (`notify.py:52-57`). — [dashboard/app.py](dashboard/app.py), [dashboard/notify.py](dashboard/notify.py)
- `notify.py:178`: the tracking-link HMAC secret defaults to random per process start, so family links die on every restart (this is documented at `notify.py:23`). — [dashboard/notify.py](dashboard/notify.py)
- ESP-IDF mbedTLS heap for the `https_request` example with server validation: about 42 KB by default on ESP32 (v5.5 docs), about 38.5 KB with keep-peer-certificate disabled. About 22 KB with dynamic buffers plus freed config data and CA (`CONFIG_MBEDTLS_DYNAMIC_BUFFER`, `..._FREE_CONFIG_DATA`, `..._FREE_CA_CERT`; measured on ESP32-C6, v5.4.2 docs). Mbed TLS 3.x supports TLS 1.2 and 1.3. — [ESP-IDF mbedTLS docs (v5.5, ESP32)](https://docs.espressif.com/projects/esp-idf/en/v5.5.4/esp32/api-reference/protocols/mbedtls.html), [v5.4.2 ESP32-C6](https://docs.espressif.com/projects/esp-idf/en/v5.4.2/esp32c6/api-reference/protocols/mbedtls.html)

### Inferences
- Minimum fix: give each device a 32-byte key, provisioned into NVS and registered on the server. The device sends `X-Device-Id`, `X-Ts` and `X-Sig = HMAC-SHA256(key, ts|body)` over TLS. The server rejects bad signatures and timestamps older than about 5 minutes, then dedupes on event_id. For SMS, add a truncated HMAC (8 hex chars) in place of or beside the CRC-16. 160 chars leaves room, but check the length budget against `encodeSms`.
- Put dispatcher and crew pages behind login (OAuth or session), with roles (dispatcher, crew, family). Remove `DELETE /api/incidents` from any non-demo build.
- The ESP32 has 520 KB SRAM in total (general knowledge, not fetched). Detector ~80 KB + TLS ~40 KB + Wi-Fi + BLE fits, but running Wi-Fi TLS and BLE together on the classic ESP32 is tight. Measure free heap at runtime.

### Gaps
- I did not measure actual free heap of the current build.

## Dashboard: concurrency, persistence, SPOF, hosting, OSRM and ntfy dependencies

### Takeaway
The dashboard is a single-process, in-memory demo. Its async handlers make blocking HTTP calls to the public OSRM demo server, which can stall every client for seconds per alert, and that server's policy (1 req/s, non-commercial) rules it out for production. Public ntfy.sh topics are readable by anyone who guesses the name.

### Cited Findings
- **P1 event loop blocking.** `routing.py:35-38` uses synchronous `urllib.request.urlopen` with a 3 s timeout (`:19`). It is called from inside `async def` handlers: `upsert`, which calls `router(pts)` at `app.py:406` and then `offer()` → `fastest_free` → `eta()` at `app.py:170`, each up to 3 s. `route_unit` at `app.py:188` is also called from the 1 Hz `tick` (`app.py:337-360`) on accept and arrival. While OSRM is slow, the whole asyncio loop is blocked: SSE streams, the twin WebSocket and other alerts all stall up to about 6 s per alert. Fix: `httpx.AsyncClient`, or `await asyncio.to_thread(...)`, plus a route cache. — [dashboard/routing.py](dashboard/routing.py), [dashboard/app.py](dashboard/app.py)
- **P1 in-memory state, single point of failure.** `app.py:88-89`: incidents and log are plain dict/list ("Everything is held in memory (demo)", `app.py:22`). A restart loses every open incident. The log grows without bound (`app.py:102`). Each SSE subscriber has an unbounded `asyncio.Queue` (`app.py:99,617`). ICE profiles are a JSON file (`notify.py:100-140`); recordings are a JSONL file guarded by a thread lock (`recordings.py:97-111`). — [dashboard/app.py](dashboard/app.py)
- OSRM demo server policy: "Do not exceed 1 request per second", and usage is "restricted to reasonable, non-commercial use-cases". — [OSRM wiki: Demo server](https://github.com/Project-OSRM/osrm-backend/wiki/Demo-server)
  - The repo already flags this (`routing.py:3-5`). Each new alert makes 2 OSRM calls, plus more on accept and arrival, so a burst of alerts breaks 1 req/s. Crash coordinates also go to a third party.
- ntfy: "the topic is essentially a password, so pick something that's not easily guessable". Topics are letters, digits, `_` and `-`, up to 64 chars. The public ntfy.sh runs open, so "everyone can read and write to any topic". Self-hosted defaults are a 60-request burst per visitor, refilled 1 per 5 s. For a private instance, set `auth-default-access` to `deny-all`. — [ntfy publish docs](https://docs.ntfy.sh/publish/), [ntfy config docs](https://docs.ntfy.sh/config/)
  - `notify.py:174` defaults to `https://ntfy.sh`, and `notify.py:90` accepts any topic that matches the regex, including short guessable ones. Family alerts contain location and medical fields (`PROFILE_FIELDS`: blood group, allergies, `notify.py:44`), so put only the tracking link in the push, never the PII.

### Inferences
- Production shape: Postgres (or SQLite to start) for incidents, events, devices and ICE, with an append-only event table that doubles as the audit log. Redis or Postgres LISTEN/NOTIFY for fan-out, so more than one API worker can run. A self-hosted OSRM with the India extract from OpenStreetMap (or a commercial routing API under contract). Self-hosted ntfy with `deny-all` plus per-family tokens, or FCM/APNs through a companion app. Host in an Indian region (e.g. AWS ap-south-1 / Azure Central India) with two instances behind a load balancer, because location and health data are personal data. DPDP Act compliance is relevant but was not researched here.
- Dispatch logic lives twice: `/control` fleet in `app.py` and the twin in `sim/twin/world.py` (743 lines). Pick one as the source of truth before production.

### Gaps
- Exact ntfy.sh public-server rate limits were not stated in the docs I read; only the self-hosted defaults were.

## Integration: 112 ERSS, AIS-140, 108 ambulance

### Takeaway
No public API lets a third-party crash device push into ERSS 112. MHA's ERSS 2.0 guideline (version dated 3 Nov 2026 by its URL) favours real-time push APIs from external systems, but access goes through MHA/C-DAC and state authorities, not an open developer program. The proven road-vehicle path is the AIS-140 VLTD panic button to a state backend, which several states integrate with ERSS. 108 integration is a per-state operator contract.

### Cited Findings
- The MHA ERSS 2.0 guidelines PDF exists at mha.gov.in (filename `GuidelinesERSS20_03112026.pdf`). Per the search summary, it says data exchange "shall" use "standard and secure Application Programming Interfaces", and that external systems send data to ERSS 2.0 in real time (push, not pull). I could not fetch the PDF myself (HTTP 403), so this content is only search-snippet level. — [MHA ERSS 2.0 Guidelines](https://www.mha.gov.in/files/inline-documents/GuidelinesERSS20_03112026.pdf)
- Goa's AIS-140 portal lists "Integration With ERSS" as a service and describes VLTDs with emergency buttons. MoRTH mandated AIS-140 VLTDs for public transport vehicles registered from 1 Jan 2019. — [Goa VLTS AIS140 portal](https://gavlts.goa.gov.in/AIS140)
- India has required handset panic buttons since 2017. Android routes 112 per carrier and PSAP setup. — [Android Emergency Affordance](https://source.android.com/devices/tech/connect/emergency-affordance?hl=en)

### Inferences
- Realistic paths, in order: (1) The phone app (Lite) dials or SMSes 112 or 108 itself, which needs no integration. Use a human-in-the-loop voice call with an auto-read message (Android needs user action for emergency calls). (2) Partner with an AIS-140 certified VLTD vendor so CrashGuard's crash event rides the existing emergency-alert path to the state backend and ERSS. (3) Pilot with one state's 112 or 108 operator through an MoU, with the CrashGuard dashboard as the "external system" pushing to ERSS.
- Do not claim ERSS integration in pitches until a state agrees; the current dashboard is a stand-in dispatcher.

### Gaps
- I could not retrieve the AIS-140 emergency-message packet format or backend protocol: searches returned only maritime AIS. Get the ARAI AIS-140 standard document or a VLTD vendor's protocol sheet.
- I found no reliable public source on GVK EMRI or Ziqitza 108 CAD integration interfaces.

## Testing gaps

### Takeaway
Detector parity between Python and C++ is tested well. Everything outside the pure logic is untested: `main.cpp`, drivers, networking, persistence, load, and real hardware.

### Cited Findings
- 108 Python test functions across `tests/` (dashboard 34, detector 18, family 16, comms 10, filters 9, twin 7, severity 6, real_data 5, config_parity 3). — [tests/](tests/)
- The firmware native test (`firmware/test/test_vectors/test_main.cpp`) replays vectors generated by `tests/gen_vectors.py` through the C++ detector and compares events, severity, Delta-V, flags, SMS text (`:93-121`) and outbox retry times (`:159-174`). `build_src_filter = +<cs_*.cpp>` (`platformio.ini`) means `main.cpp` and `hw_drivers.cpp` are never compiled in tests. `tests/test_config_parity.py` parses `cs_config.h` against the Python config. — [firmware/test/test_vectors/test_main.cpp](firmware/test/test_vectors/test_main.cpp), [firmware/platformio.ini](firmware/platformio.ini)
- Dashboard tests run in-process with a stub router (`app.py:74-75`: the real OSRM is used only with `routing.route`). No test covers concurrent alerts, a slow OSRM blocking the loop, or a restart.

### Inferences
- Add, in this order: (1) a host-side outbox persistence and reboot test (simulate NVS). (2) An event_id uniqueness test across reboots with epoch = 0. (3) An HIL rig: an ESP32 on a bench running the starter firmware, a PC script injecting serial "crash" commands (the Wokwi env already mocks this, `main.cpp:63-78`), and an assertion that the dashboard receives exactly one incident within N s. (4) A Locust/k6 load test of `POST /api/incidents` with OSRM latency injected. (5) A Wokwi CI run (`pio run -e wokwi`) on every push.

### Gaps
- Not checked whether CI exists (no `.github/` listing reviewed).

## Code health hotspots

### Takeaway
The code is small (about 6 k lines in firmware plus dashboard Python), and its comments are clear about assumptions. Risk sits in a few large closures and in duplicated logic, not in size.

### Cited Findings
- `firmware/include/cs_model.h` is 2 999 lines (the embedded ML model header, generated); everything else in firmware is under 300 lines per file. — local `wc -l`
- `dashboard/app.py` is 785 lines. All dispatch logic is closures inside one `create_app()` (`app.py:79-785`), sharing mutable dicts, so units cannot be tested in isolation.
- Logic is duplicated, with parity enforced by tests: Python `sim/crashsense` ↔ C++ `cs_*.cpp` (detector, payload, SMS, outbox; `cs_comms.cpp:1` "Mirrors sim/crashsense/payload.py, sms.py, outbox.py"). The dispatcher also exists twice (`app.py` vs `sim/twin/world.py`).
- Fragile spots: the hand-rolled JSON in `cs_comms.cpp:119-128` (fixed 768 B buffer `main.cpp:70,98`; no escaping, safe only while all strings are internal). `CS_DEVICE_ID` must never contain quotes. The SMS-sim body is concatenated unescaped (`main.cpp:103`).

### Inferences
- Before adding BLE or MQTT, extract a transport interface (`send(AlertMsg) -> Ack`) so Wi-Fi HTTP, modem and BLE-to-phone are swappable behind the same persistent outbox.

### Gaps
- Not reviewed: `sim/ml`, `sim/twin` internals, static JS.

## Phone-BLE tether (Lite): required software changes

### Takeaway
For the Lite unit, the phone becomes the modem, GPS and clock. The unit needs a GATT service with an acked alert characteristic and a persistent outbox. The phone app needs a background-safe BLE link (Android CompanionDeviceService or a `connectedDevice` foreground service), its own store-and-forward queue, and direct 112/SMS fallbacks.

### Cited Findings
- Android: connecting to a BLE device in the background is not restricted, "although the connection is closed if your process is killed". The recommended approach is a `CompanionDeviceService` with `startObservingDevicePresence()` plus `REQUEST_COMPANION_RUN_IN_BACKGROUND`, which exempts the app from battery optimizations. The alternative is a foreground service of type `connectedDevice`, subject to Android 12+ start restrictions. `startObservingDevicePresence(String)` appears deprecated in API 36 (replacement not confirmed). — [Android BLE background](https://developer.android.com/develop/connectivity/bluetooth/ble/background), [Companion device pairing](https://developer.android.com/develop/connectivity/bluetooth/companion-device-pairing), [CompanionDeviceManager reference](https://developer.android.com/reference/android/companion/CompanionDeviceManager)
- The current firmware has no BLE code. The Lite plan states "a companion phone app is needed (not built)" and "If the phone is dead or absent, the unit can only sound the buzzer". — [docs/BOTTLENECKS.md](docs/BOTTLENECKS.md)

### Inferences
- **GATT design (unit = peripheral):** one custom 128-bit service.
  - `alert`: notify/indicate, carrying a ≤ 200 B binary or CBOR AlertMsg with event_id, seq and HMAC. Use **indicate**: link-layer confirmed.
  - `alert_ack`: write, where the phone writes event_id once it has the alert stored durably. The unit marks it delivered only then.
  - `status`: read/notify, with battery, sensor fault, firmware version and outbox depth (this doubles as the heartbeat).
  - `time_loc`: write, where the phone pushes UTC epoch and lat/lon/fix-age every 1-5 s while moving. This **fixes the no-GPS/no-clock event_id problem** and gives the alert a location.
  - `cancel`: write, so the in-app button can act as CANCEL.
  - `config`/`ota`: write, for profile, thresholds and firmware over BLE. Use the ESP-IDF OTA APIs with rollback.
  - Use LE Secure Connections bonding (numeric comparison at pairing).
- **Unit side:** the alert sits in the NVS outbox until it is acked over BLE. While the phone is not connected, advertise at a fast interval. On reconnect, replay unacked alerts (event_id dedupe makes replay safe).
- **App side:** store each alert in a local DB (Room/SQLite) first, then send to the server (HTTPS + HMAC) with retries, then fall back to SMS (`SmsManager` from the app's own SIM, CS1 format plus HMAC) to the server gateway and family. Then offer a one-tap 112 call. Show the 15 s cancel countdown on the phone too. Keep the location cache fresh.
- **iOS:** needs Core Bluetooth background mode plus state preservation and restoration. Not researched here; treat it as a separate risk.
- **ESP32-C3 (Lite):** BLE 5 only, no classic BT, single core (general knowledge). The two-core task split becomes priority-based on one core, so the detector task must have the highest priority and the BLE host stack must be configured with care.

### Gaps
- iOS background BLE limits and Android OEM battery killers (Xiaomi, Oppo, etc., common in India) were not researched. Field testing on popular Indian phones is required.
- The API 36 replacement for `startObservingDevicePresence` was not confirmed.
