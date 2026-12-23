# Virtual board and bench

A SIMULATED ESP32 that runs the real detector logic (`sim/crashsense`) on signals from our own ride physics,
and speaks the same telemetry and alert protocol as the hardware. Use it to build and test software before
the parts arrive, and to show what each hardware upgrade fixes. Nothing here is a real crash.

## Run the bench

```bash
PYTHONPATH=. .venv/Scripts/python -m uvicorn dashboard.app:app --port 8000
```

Open `http://localhost:8000/lab`.
- Pick a board build (starter kit, phone link, 4G + GPS, pro) and click a scenario. Up to 3 boards run at once.
- Each bay shows the board (missing parts are dashed footprints), live accelerometer and gyro traces, the
  detector's steps, the 15 s cancel countdown and a verdict: did the board do what it should?
- Click SW1 (CANCEL) or SW2 (SOS) on the drawn board to press the button on that board.
- "Auto crashes" keeps 1-3 random scenarios running.
- The same incidents appear in `/admin` (twin control room) and `/control` (dispatcher).

## Run every scenario offline

```bash
cd sim
../.venv/Scripts/python -m vboard.eval --seeds 3            # starter kit
../.venv/Scripts/python -m vboard.eval --all-hw --seeds 3   # compare the four builds
```

Results are written to `data/vboard/` (git-ignored).

## What the starter kit gets wrong (on purpose)

The virtual starter board keeps the real build's gaps, so the numbers are honest:

| gap | effect | fixed by |
|---|---|---|
| no GPS | speed gate fails open: a parked bike falling over or a dropped unit alerts; no location | phone link or GPS |
| no clock source | event id from uptime (see the research report) | phone link or GPS |
| no backup cell | a crash that cuts 12 V kills the board and its queue | 18650 + power-path board |
| "SMS" on the same Wi-Fi | no delivery when the data link is down | modem or phone SMS |

## Files

- `sim/vboard/physics.py` ride, road, event and sensor models (all ASSUMPTION values, labelled)
- `sim/vboard/scenarios.py` 29 scenarios with expected outcomes, randomised per run
- `sim/vboard/board.py` the virtual ESP32
- `sim/vboard/eval.py` offline pass/fail
- `dashboard/vboard.py` API, auto mode, `/ws/vboard`, `/lab`
- `dashboard/static/lab/` the bench page
