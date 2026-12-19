# Status (19 Dec 2026)

All 7 phases have been built in software. Latest checks, run on 19 Dec 2026:

| check | result |
|---|---|
| `pytest -q` | 90 passed |
| `pio test -e native` (C++ against Python vectors) | 4/4 passed: 19 scenarios, byte-identical SMS |
| `pio run -e esp32dev` | builds; RAM 28.7 %, flash 28.8 % |
| `pio run -e wokwi` | builds; **not run in the Wokwi simulator** |
| `docs/animated-circuit.svg` | 12 KB, no script; renders through `<img>` in headless Chromium |
| `docs/deck.pptx` | structural validation passed; **visual render check pending** (LibreOffice not installed on the build machine) |

## Real, simulated or unverified

| item | status |
|---|---|
| Detection logic, Python and C++ agreement | REAL (tested in code) |
| Fall detection on the Boubezoul dataset | REAL data, but the fixes were tuned on the same 11 runs |
| Crash grid, potholes, drives | SIMULATED (our own trace generator) |
| Dashboard, merging, OSRM routing | REAL software, run locally with simulated alerts |
| Call-back button | SIMULATED (no telephony) |
| Hospital list | REAL OSM snapshot; trauma capability UNVERIFIED |
| Ambulance bases | DEMO points, not real 108 locations |
| Hardware, wiring, power path, modem | UNVERIFIED: designed, not built |
| Firmware on an ESP32 | UNVERIFIED: compiles, never run |
| Wokwi simulation | UNVERIFIED: compiles, not run |
| BOM prices | ESTIMATES, December 2026 retail |
| India statistics | from secondary reports of MoRTH 2023; the PDF itself still needs to be checked |
