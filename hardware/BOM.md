# Bill of materials

**Prices:**
- Approximate Indian retail (hobby-electronics stores and online marketplaces), single unit. We estimated them in December 2026 from typical listings, not from quotes.
- **Verify before you buy.** Imported breakouts vary most.
- Prices do not include GST variation or shipping.

## Main build (as designed in `WIRING.md`)

| # | part | purpose | approx. INR | alternates |
|---|---|---|---|---|
| 1 | ESP32 DevKit V1 (ESP32-WROOM-32) | main controller: 200 Hz detector, comms logic | 450 | ESP32-S3 DevKit (pin map changes); LilyGO T-A7670 (ESP32 + modem + 18650 holder on one board) ≈ 3,000 replaces items 1, 5, 8 |
| 2 | MPU6050 breakout (GY-521) | ±16 g accel + ±2000 deg/s gyro: impact, tilt, inactivity | 150 | MPU6500 / ICM-20600 breakout (check register differences) |
| 3 | ADXL375 breakout (±200 g) | high-g channel: true peak and Delta-V when the MPU6050 clips at 16 g | 2,300 (imported) | H3LIS331DL ±400 g breakout ≈ 1,500 (needs a driver change); or **omit** (−2,300): severity above 16 g is then under-estimated and flagged |
| 4 | ATGM336H GPS breakout + ceramic antenna (same wiring as NEO-6M; check it runs at 9600 baud) | location, speed (speed gate, auto-zero), UTC time | 350 | NEO-6M (GPS only, often cloned); NEO-M8N ≈ 900 (faster fix, multi-GNSS incl. NavIC on some variants – check) |
| 5 | 4G LTE Cat-1 modem breakout, **A7670G**, 5 V input board (not A7670E: no band 40, which Jio and Airtel rely on) | HTTP alert + SMS fallback | 1,600 | SIM7600 breakout ≈ 3,500 (Cat-4, wider bands); A7670 variants differ in LTE bands: check Indian bands B1/B3/B5/B8/B40/B41 |
| 6 | LTE antenna (u.FL to SMA, external) | modem coverage from inside the vehicle | 200 | — |
| 7 | 12 V to 5 V buck converter, 3 A (MP1584 / LM2596 module) | runs the unit from the vehicle supply | 80 | automotive-rated DC-DC (wider input, load-dump tolerant) ≈ 400 |
| 8 | 1S Li-ion 18650, 2600 mAh, protected | backup power when 12 V is cut in the crash | 250 | LiFePO4 18650 (3.2 V, safer chemistry in a hot cabin; needs a LiFePO4 charger and a boost for 5 V) |
| 9 | Charger / power-path + 5 V boost board (IP5306 module or Adafruit PowerBoost 1000C class) | charges the cell from 5 V and switches to the cell with no gap when 12 V drops | 150 (IP5306) – 2,000 (PowerBoost) | TP4056 + protection + MT3608 boost ≈ 100 (**no load-sharing**: not recommended) |
| 10 | Active buzzer 5 V + 2N2222 / BC547 transistor + 1 kΩ | cancel-window alarm | 30 | piezo + PWM |
| 11 | Red LED 5 mm + 330 Ω | alert status | 5 | — |
| 12 | 2 × panel-mount push buttons, IP65 (CANCEL green, SOS red with guard) | occupant cancel; manual SOS | 200 | — |
| 13 | Inline blade fuse holder + 2 A fuse | protects the vehicle wiring | 60 | — |
| 14 | TVS diode SMBJ24A + reverse-polarity diode (SS34) or P-MOSFET | 12 V transient and reverse-hookup protection | 30 | — |
| 15 | Voltage-divider resistors (100k, 22k, 2×100k) + 1000 µF / 10 V low-ESR capacitor | 12 V and battery sensing; modem burst buffer | 20 | — |
| 16 | IP65 ABS enclosure ~120×80×50 mm + cable glands | dust/water protection, rigid mount | 300 | — |
| 17 | Perfboard / custom PCB, headers, JST connectors, wire, M3 hardware | assembly | 250 | JLCPCB-style PCB (≈ 500 for 5 boards + shipping) |
| 18 | Data SIM (IoT / M2M plan) | network | 0–150 (+ plan) | — |

**Total, main build: about ₹6,400** (₹6,425 with the ADXL375, an IP5306 power board and no SIM cost).

- **Cost-down build:** without the ADXL375, about **₹4,100**.
- **Integrated board:** a LilyGO T-A7670 board (≈ ₹3,000) replaces items 1, 5, 8 and 9. That gives about **₹7,000** with the ADXL375, or **₹4,700** without it.
  It costs more but has fewer wires to get wrong.

These totals are sums of the estimates above. Recompute them once you have real quotes.

## Not included

- Installation labour and an AIS-140 integration.
- A server or cloud host for the dashboard.
- Recurring SIM/data cost. An ASSUMPTION is ₹50–150 per month for an M2M plan. Verify with operators.
