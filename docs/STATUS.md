# Build status (2026-12-19, paused: usage limit)

Done and committed:
- Phase 1: detection core (Python + C++). 19 shared simulated vectors match.
- Phase 2: JSON payload, CS1 SMS, outbox (Python + C++). SMS byte-identical.
- Phase 3: dashboard (dispatcher + read-only ambulance), OSM hospital snapshot, OSRM route with fallback.
- ESP32 firmware builds (`pio run -e esp32dev`: RAM 28.7%, flash 28.8%). Untested on hardware.
- Tests: 86 pytest pass; `pio test -e native` passes.

Phase 4 in progress:
- Boubezoul et al. 2019 dataset (CC BY) downloaded from the Elsevier CDN
  (`https://ars.els-cdn.com/content/image/1-s2.0-S2352340919301799-mmc2.zip`, `...-mmc3.zip`)
  to `data/datasets/boubezoul/` (git-ignored). Contents: 4 fall runs, 7 extreme-manoeuvre runs.
  Format: tab-separated, 1 kHz, time(s), Ax Ay Az (m/s^2), Rx Ry Rz (deg/s). No GPS speed, no fall-time labels.
- Parse note: some rows are truncated (e.g. "Fall in a curve.csv" from line 47937). Skip rows with fewer than 7 fields.
- Next: write `sim/validate.py` (run_suite). Adapter: resample 1 kHz to 200 Hz, m/s^2 to g, find the gravity axis,
  feed speed = None (the speed gate fails open). Report per-run detect/no-detect with the run label as ground truth.
  Then add a synthetic suite (crash grid + 2 h `synth.drive`), and write docs/RESULTS.md.

Not started: Phase 5 (hardware docs, schematic, Wokwi), Phase 6 (animated SVG), Phase 7 (README, idea submission, deck, video script), final check.

Build environment notes:
- MinGW g++ is at C:/Users/Public/tools/mingw64. A path with spaces breaks collect2.
- Set PLATFORMIO_BUILD_DIR=C:/Users/Public/pio-build/crash-unit (the repo path has spaces).
- Regenerate vectors before `pio test -e native`: `python tests/gen_vectors.py`.
