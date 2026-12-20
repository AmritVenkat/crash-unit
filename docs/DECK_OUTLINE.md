# Deck outline (docs/deck.pptx, 17 slides)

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
| 6 | Each alert goes to the fastest ambulance that fits | road ETA, ALS first, trauma hospital, dispatcher override | `tests/test_twin.py`, `test_dashboard.py`, `test_family.py` |
| 7 | The family hears within seconds, and only once | ntfy push, tracking page, CANCELLED follow-up, no duplicates | `dashboard/notify.py` |
| 8 | ML stops the false alarms a fixed threshold raises | false-alarm rate chart; synthetic-data caveat | `data/ml/metrics.json` |
| 9 | Tested on real falls and on simulated crashes | results table and what went wrong | `docs/RESULTS.md` |
| 10 | Real Indian roads, recorded with a phone today | phone recorder, 100+ per event type, no staged crashes | `dashboard/recordings.py`, `sim/ml/eval_real.py` |
| 11 | A digital twin runs the system before the hardware | 5 cities, 40 units, 100 ambulances, 25 hospitals; real vs simulated | `sim/twin` |
| 12 | About ₹6,400 of parts, and it survives a power cut | hardware and cost; not yet built | `hardware/BOM.md`, schematic |
| 13 | We claim faster, better-matched response, not lives saved | eCall 2–10 % (modelled) against mixed real-world results; pilot metrics | Sihvola 2009, Traficom 2026, RAC Foundation 2025 |
| 14 | Six known weaknesses, and where each one stands | status and answer per weakness | `docs/BOTTLENECKS.md` |
| 15 | A ₹860 Lite unit makes it affordable for commuter bikes | price chart; phone-tethered design; who pays | `docs/BOTTLENECKS.md` (estimates) |
| 16 | Fleets first, through devices they already must fit | fleets, AIS-140 add-on, 108 and insurers | — |
| 17 | Next: one pilot | real road data, bench tests, four-week pilot | — |

Note: the firmware's cancel window is 15 s (`firmware/include/cs_config.h`); the digital twin shortens it to 10 s for the live demo. Slide 3's notes say so.
