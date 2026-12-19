# Assumptions

Every number or choice below was made by reasoning, not measured on the real unit. Each one is also tagged
`ASSUMPTION` where it lives in the code or docs. Verify or tune them before any pilot.

## Detection (sim/crashsense/config.py = firmware/include/cs_config.h)

| item | value | why chosen | how to verify |
|---|---|---|---|
| Sample rate | 200 Hz fused; ADXL375 at 800 Hz, averaged | captures 50–150 ms crash pulses; MPU6050 runs at 200 Hz with its 184 Hz filter | scope the loop timing on the board |
| SMV low-pass | 2nd-order Butterworth, 50 Hz | stand-in for the SAE J211 CFC-60 idea. **Not** CFC-compliant | compare with a reference logger |
| Impact threshold (filtered SMV) | two-wheeler 3.5 g, car 4.0 g, truck 3.0 g | above potholes after filtering, below crash pulses | real pothole and drop logs from a chassis mount |
| Minimum time above threshold | 20 / 30 / 30 ms | rejects short pothole spikes | real logs |
| Minimum Delta-V to accept an impact | 0 / 6 / 5 km/h | potholes are mostly vertical with little horizontal Delta-V | real logs |
| Rollover / fall tilt | two-wheeler 60°, car 90°, truck 40° | normal riding lean stays under about 50°; trucks tip early | ride logs; tilt-table test |
| Two-wheeler inactivity | every gyro axis under 10 deg/s for 3 s, within 10 s of the fall | gyro does not depend on gravity removal (see RESULTS, section A) | real falls with the rider still and with the rider moving |
| Speed gate | moved at 5 km/h or more within the last 5 s, else ignore | parked knocks and unit drops | — |
| Speed gate without GPS | **fails open**: alerts allowed | missing an alert is worse than a false alarm | false-alarm logs in tunnels and without a fix |
| Auto-zero | GPS speed under 0.5 km/h for 5 s; without GPS: \|a\| within 0.03 g of 1 g and gyro under 3 deg/s for 5 s | needs a still vehicle | — |
| Cancel window | 15 s | from the brief | user testing |
| Multi-impact window | 5 s | secondary collisions | — |
| SOS button | hold 2 s | avoids accidental presses | user testing |
| Unit mounting | X forward, Y left, Z up, level | simplifies direction | on-vehicle calibration step |

## Severity (sim/crashsense/severity.py)

| item | value | why |
|---|---|---|
| RED | dV ≥ 30 km/h, or peak ≥ 20 g, or rollover, or (2+ impacts and dV ≥ 20) | 30 km/h stands in for the AACN ~20% ISS15+ risk band in frontal car crashes. **Not validated for two-wheelers or trucks** |
| YELLOW | dV ≥ 15 km/h, or peak ≥ 8 g, or two-wheeler rider down | — |
| Two-wheeler rider down | at least YELLOW | a fallen rider who is not moving needs care, even after a low-g fall |

## Comms and dashboard

| item | value |
|---|---|
| Retry backoff | 5, 10, 20, 40 s, then every 60 s. SMS after 2 failed HTTP attempts |
| Hospital capability | trauma = unverified, labelled. YELLOW looks for emergency=yes within 30 km |
| Ambulance bases | 5 demo town-centre points, **not** real 108 locations |
| Routing | public OSRM demo server; a real deployment must self-host |
| Demo corridor | NH48 Chennai–Vellore |

## Hardware

See `hardware/WIRING.md`, "Assumptions to verify on your board" (10 items), and the prices in `hardware/BOM.md`.
