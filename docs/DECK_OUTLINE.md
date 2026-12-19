# Deck outline (docs/deck.pptx, 10 slides)

The deck is generated, not hand-edited. To rebuild:
1. `cd docs/deck && npm install`
2. `node build_deck.js`

Optional: set `PPTX_APPLY_THEME` to the pptx skill's `apply_theme.js`, and `NODE_PATH` to `docs/deck/node_modules`, to write the theme colours into the file.

| # | slide title | message | evidence on slide |
|---|---|---|---|
| 1 | A crash unit that tells the dispatcher how bad it is | what it is; honest status line | animated-circuit frame |
| 2 | Most road deaths in India happen where nobody sees the crash | scale: 1.73 lakh deaths, 45 % two-wheeler riders, 68 % rural | MoRTH 2023 via ThePrint and Vikaspedia (team to confirm in the PDF) |
| 3 | Detect, grade, confirm, deliver, dispatch | the five steps | Python and C++ parity on 19 vectors |
| 4 | Severity is an estimate, and we label it that way | RED/YELLOW/GREEN rules; two-wheeler chain | thresholds from `severity.py` |
| 5 | The dispatcher sees severity, resources and a route | dashboard rules and labels | `docs/img/dispatcher.png` |
| 6 | Tested on real falls and on simulated crashes | results table and what went wrong | `docs/RESULTS.md` |
| 7 | About ₹6,400 of parts, and it survives a power cut | hardware and cost; not yet built | `hardware/BOM.md`, schematic |
| 8 | We claim faster, better-matched response, not proven lives saved | eCall 2–10 % (modelled) against mixed real-world results; pilot metrics | Sihvola 2009, Traficom 2026, RAC Foundation 2025 |
| 9 | Fleets first, through devices they already must fit | fleets, AIS-140 add-on, 108 and insurers | — |
| 10 | Next: build five units and run a four-week pilot on NH48 | the ask | — |
