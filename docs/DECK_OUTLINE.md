# Deck outline (docs/deck.pptx, 13 slides)

The deck is generated, not hand-edited. To rebuild:
1. `cd docs/deck && npm install`
2. `node build_deck.js`

Optional: set `PPTX_APPLY_THEME` to the pptx skill's `apply_theme.js`, and `NODE_PATH` to `docs/deck/node_modules`, to write the theme colours into the file. The ML numbers are read from `data/ml/metrics.json` at build time. Screenshots `docs/img/twin-admin.png` and `docs/img/twin-unit.png` come from the running dashboard (`/admin`, `/unit`).

| # | slide title | message | evidence on slide |
|---|---|---|---|
| 1 | CrashGuard | what it is; honest status line | control room screenshot |
| 2 | Most road deaths happen where nobody sees the crash | 1.73 lakh deaths, 45 % two-wheeler riders, 68 % rural | MoRTH 2023 via ThePrint and Vikaspedia (team to confirm in the PDF) |
| 3 | From impact to ambulance in six steps | detect, confirm, grade, cancel, alert, dispatch | Python and C++ parity on 19 vectors |
| 4 | The control room sees severity, the chain and a live route | incident list, map, detection timeline | `docs/img/twin-admin.png` |
| 5 | The occupant sees one clear state and one big button | OK / crash detected / help on the way; SOS hold | `docs/img/twin-unit.png` |
| 6 | Each alert goes to the nearest ambulance that fits | ETA, ALS for severe, trauma bed, queueing | `tests/test_twin.py` |
| 7 | ML stops the false alarms a fixed threshold raises | false-alarm rate chart; synthetic-data caveat | `data/ml/metrics.json` |
| 8 | Tested on real falls and on simulated crashes | results table and what went wrong | `docs/RESULTS.md` |
| 9 | A digital twin runs the system before the hardware | 5 cities, 40 units, 100 ambulances, 25 hospitals; real vs simulated | `sim/twin` |
| 10 | About ₹6,400 of parts, and it survives a power cut | hardware and cost; not yet built | `hardware/BOM.md`, schematic |
| 11 | We claim faster, better-matched response, not lives saved | eCall 2–10 % (modelled) against mixed real-world results; pilot metrics | Sihvola 2009, Traficom 2026, RAC Foundation 2025 |
| 12 | Fleets first, through devices they already must fit | fleets, AIS-140 add-on, 108 and insurers | — |
| 13 | Next: one pilot | five units, four-week pilot on NH48 | — |

Note: the firmware's cancel window is 15 s (`firmware/include/cs_config.h`); the digital twin shortens it to 10 s for the live demo. Slide 3's notes say so.
