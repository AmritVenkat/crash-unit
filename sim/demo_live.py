"""Scripted live demo: SIMULATED crashes plus dispatcher actions, paced so you can watch the admin page.

    python sim/demo_live.py               # needs the dashboard running on http://localhost:8000
    python sim/demo_live.py --fast        # shorter pauses
Every crash comes from sim/replay.py (simulated sensor traces through the real detector).
The dispatcher actions (dispatch, on scene, ...) are what a person would click on /admin.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import subprocess
import sys
import time
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
BASE = "http://localhost:8000"
PAUSE = 4.0


def call(method: str, path: str, body: dict | None = None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(BASE + path, data=data, method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.load(r)


def say(text: str) -> None:
    print(f"\n\033[1m>>> {text}\033[0m", flush=True)


def wait(k: float = 1.0) -> None:
    time.sleep(PAUSE * k)


def replay(scenario: str, channel: str, epoch: int | None = None) -> None:
    cmd = [sys.executable, str(HERE / "replay.py"), "--scenario", scenario, "--post", BASE, "--channel", channel]
    if epoch is not None:
        cmd += ["--epoch", str(epoch)]
    subprocess.run(cmd, check=True)


def crash(scenario: str, channel: str, epoch: int | None = None) -> str:
    before = {i["event_id"] for i in call("GET", "/api/incidents")}
    replay(scenario, channel, epoch)
    new = [i for i in call("GET", "/api/incidents") if i["event_id"] not in before]
    if not new:
        raise SystemExit(f"{scenario}: no new incident appeared (did the server get it?)")
    return new[0]["event_id"]


def step(eid: str, status: str, note: str = "") -> None:
    call("POST", f"/api/incidents/{eid}/status", {"status": status, "note": note})


def main() -> None:
    global BASE, PAUSE
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--url", default=BASE)
    ap.add_argument("--fast", action="store_true")
    args = ap.parse_args()
    BASE, PAUSE = args.url.rstrip("/"), (1.5 if args.fast else PAUSE)
    os.system("")

    say("Resetting the demo (clears incidents, log and fleet)")
    call("DELETE", "/api/incidents")
    wait(0.5)

    say("1. SIMULATED car crash on NH48, 40 km/h Delta-V, sent over 4G (HTTP)")
    car = crash("car_red", "http")
    wait()
    say("   Dispatcher calls back to verify, then dispatches the suggested nearest unit")
    call("POST", f"/api/incidents/{car}/callback")
    wait(0.5)
    unit = call("GET", f"/api/incidents/{car}").get("suggested_unit")
    call("POST", f"/api/incidents/{car}/assign", {"unit_id": unit})
    wait()

    say("2. SIMULATED two-wheeler fall, no data coverage: arrives by SMS only")
    t_bike = int(time.time())
    crash("tw_fall", "sms", t_bike)
    wait()
    say("   Coverage returns: the unit's HTTP retry arrives for the same event and is merged")
    replay("tw_fall", "http", t_bike)
    wait()

    say("3. SIMULATED car rollover: RED, extrication and fire rescue suggested")
    roll = crash("car_rollover", "both")
    wait(0.5)
    free = call("GET", f"/api/incidents/{roll}").get("suggested_unit")
    call("POST", f"/api/incidents/{roll}/assign", {"unit_id": free})
    call("POST", f"/api/incidents/{roll}/note", {"text": "Caller (passer-by) confirms car on its roof, one trapped"})
    wait()

    say("4. First ambulance reaches the car crash and takes the patient to hospital")
    step(car, "on_scene")
    wait(0.7)
    step(car, "transporting", "one adult, conscious")
    wait(0.7)
    step(car, "at_hospital")
    wait(0.7)
    step(car, "closed", "handed over to emergency department")
    wait()

    say("5. Rider presses SOS (manual alert)")
    crash("manual_sos", "both")
    wait()
    say("Done. Everything above is in the admin page's live log and in each incident's timeline.")


if __name__ == "__main__":
    main()
