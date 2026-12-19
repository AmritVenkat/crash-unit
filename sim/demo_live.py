"""Scripted live demo: SIMULATED crashes at different places on the NH48 / Vellore corridor.

    python sim/demo_live.py               # needs the dashboard running on http://localhost:8000
    python sim/demo_live.py --fast        # shorter pauses

Watch /control while it runs:
  * each crash is offered to the nearest FREE ambulance (from where that ambulance is right now);
  * simulated crews accept after 3 s and drive along the road route (sped up, shown on the page);
  * the crew of AMB-03 "declines" one job so you can see the offer move to the next nearest unit.
Open /crew/AMB-02 on a phone (or another tab) to accept or decline a job yourself.
Crash data comes from sim/replay.py (simulated sensor traces through the real detector). Crash
coordinates are approximate demo points, chosen by us.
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
PAUSE = 6.0

# ASSUMPTION: approximate demo crash points near roads in the corridor (not real incidents)
PLACES = {
    "NH48 near Sriperumbudur": (12.9600, 79.9490),
    "SH58 east of Kanchipuram": (12.8420, 79.7400),
    "NH48 near Ranipet": (12.9300, 79.3300),
    "Poonamallee bypass": (13.0380, 80.0560),
    "Arakkonam road": (13.0650, 79.7050),
}


def call(method: str, path: str, body: dict | None = None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(BASE + path, data=data, method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.load(r)


def say(text: str) -> None:
    print(f"\n\033[1m>>> {text}\033[0m", flush=True)


def wait(k: float = 1.0) -> None:
    time.sleep(PAUSE * k)


def replay(scenario: str, channel: str, place: str, epoch: int | None = None) -> None:
    lat, lon = PLACES[place]
    cmd = [sys.executable, str(HERE / "replay.py"), "--scenario", scenario, "--post", BASE, "--channel", channel,
           "--at", f"{lat},{lon}"]
    if epoch is not None:
        cmd += ["--epoch", str(epoch)]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)


def crash(scenario: str, channel: str, place: str, epoch: int | None = None) -> dict:
    before = {i["event_id"] for i in call("GET", "/api/incidents")}
    replay(scenario, channel, place, epoch)
    new = [i for i in call("GET", "/api/incidents") if i["event_id"] not in before]
    if not new:
        raise SystemExit(f"{scenario}: no new incident appeared (is the server running?)")
    inc = new[0]
    who = inc.get("offer_unit") or inc.get("unit") or "nobody yet"
    print(f"    {inc['severity']} {inc['vehicle_type']} at {place}: offered to {who}", flush=True)
    return inc


def main() -> None:
    global BASE, PAUSE
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--url", default=BASE)
    ap.add_argument("--fast", action="store_true")
    args = ap.parse_args()
    BASE, PAUSE = args.url.rstrip("/"), (2.5 if args.fast else PAUSE)
    os.system("")

    say("Reset: clears incidents, log and fleet. Auto-notify nearest ambulance: ON")
    call("DELETE", "/api/incidents")
    call("POST", "/api/settings", {"auto_dispatch": True})
    wait(0.5)

    say("1. Car crash on NH48 near Sriperumbudur (4G): nearest is AMB-01 at the Sriperumbudur base")
    crash("car_red", "http", "NH48 near Sriperumbudur")
    wait()

    say("2. Two-wheeler fall near Ranipet, SMS only (no data coverage): nearest is AMB-03 (Vellore)")
    t_bike = int(time.time())
    crash("tw_fall", "sms", "NH48 near Ranipet", t_bike)
    wait(0.3)
    say("   Coverage returns: the unit's 4G retry for the same event arrives and is merged")
    replay("tw_fall", "http", "NH48 near Ranipet", t_bike)
    wait()

    say("3. Truck rollover on the Poonamallee bypass: AMB-04 crew declines on its phone, so the offer moves on")
    u3 = next(u for u in call("GET", "/api/fleet") if u["id"] == "AMB-04")
    call("POST", "/api/units/AMB-04/position", {"lat": u3["lat"], "lon": u3["lon"]})  # AMB-04 now 'has a phone'
    inc = crash("truck_rollover", "both", "Poonamallee bypass")
    wait(0.5)
    if inc.get("offer_unit") == "AMB-04":
        print("    AMB-04 crew presses Decline on its phone", flush=True)
        call("POST", "/api/units/AMB-04/decline")
    call("POST", "/api/units/AMB-04/simulate")
    wait()

    say("4. Car crash on SH58 east of Kanchipuram: nearest free unit is chosen from where units are NOW")
    crash("car_rollover", "both", "SH58 east of Kanchipuram")
    wait()

    say("5. Rider presses SOS on the Arakkonam road (GREEN): not auto-dispatched, dispatcher calls back")
    sos = crash("manual_sos", "both", "Arakkonam road")
    call("POST", f"/api/incidents/{sos['event_id']}/callback")
    wait()

    say("Done. Ambulances keep driving: crash -> hospital -> back to base. Watch the map and the log.")


if __name__ == "__main__":
    main()
