# Architecture

```
 vehicle (chassis-mounted unit)                                   control room
 ┌──────────────────────────────────────────────┐                ┌───────────────────────────────┐
 │ MPU6050 ±16 g + gyro ─┐                      │   HTTP (JSON)  │ FastAPI  /api/incidents        │
 │ ADXL375 ±200 g ───────┼─ ESP32 detector ─ outbox ───────────► │          /api/sms  (CS1 text)  │
 │ NEO-6M GPS ───────────┘   200 Hz       │     │   SMS fallback │   merge by event_id            │
 │ buzzer, LED, CANCEL, SOS ◄─────────────┘     │ ─────────────► │   rules: hospital + resources  │
 │ 12 V ─ power-path ─ 18650 backup             │                │   OSRM route (or straight line)│
 └──────────────────────────────────────────────┘                │ dispatcher view  /             │
                                                                 │ ambulance view   /ambulance    │
                                                                 └───────────────────────────────┘
```

## One logic, two implementations

| concern | Python reference (`sim/crashsense/`) | firmware (`firmware/src/`) |
|---|---|---|
| filters, auto-zero, orientation | `filters.py` | `cs_filters.cpp` |
| impact window, severity | `severity.py` | `cs_severity.cpp` |
| state machine | `detector.py` | `cs_detector.cpp` |
| JSON, SMS, outbox | `payload.py`, `sms.py`, `outbox.py` | `cs_comms.cpp` |
| constants | `config.py` | `cs_config.h` (checked by `tests/test_config_parity.py`) |

`tests/gen_vectors.py` writes 19 SIMULATED scenarios and the Python detector's events. `pio test -e native`
replays them through the C++ detector. The events, severity, Delta-V, flags and the exact SMS text must match.

## Detector state machine

```
IDLE ──impact confirmed (speed gate, dV floor)──► car/truck: CANCEL_WINDOW
  │                                               two-wheeler: ROLL_CHECK ─tilt≥60°─► INACTIVITY_CHECK ─3 s still─► CANCEL_WINDOW
  ├──tilt ≥ rollover angle (moving)──► car/truck: CANCEL_WINDOW (rollover)   two-wheeler: INACTIVITY_CHECK
  └──SOS held 2 s──► ALERT_SENT (GREEN manual, or the current incident's severity)
CANCEL_WINDOW ──15 s──► ALERT_SENT ──30 s cooldown──► IDLE
CANCEL_WINDOW ──CANCEL──► CANCELLED ──30 s──► IDLE
```

## Messages

- **JSON** (eCall MSD-inspired): `event_id, device_id, ts_utc, trigger, vehicle_type, lat, lon, fix_age_s,
  severity, delta_v_kmh, peak_g, direction, impacts, rollover, flags[], speed_before_kmh`.
- **SMS:** `CS1;<id>;<G|Y|R>;<W|C|T>;<lat>,<lon>|NOFIX;<epoch>;dv<n>;pg<n>;<F|B|L|R>;n<n>;f<hex>;a<n>;<CRC16>`.
  Typically about 70 characters; the limit is 160.
- `event_id` = crc32 of `device_id:epoch`. The same id arrives on both channels, so the dashboard keeps one incident.
