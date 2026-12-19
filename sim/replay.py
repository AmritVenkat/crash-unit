"""Replay harness: run SIMULATED (or dataset) traces through the Python reference detector.

Demo one scenario and send it to the dashboard:
  python sim/replay.py --scenario car_red --post http://localhost:8000
  python sim/replay.py --scenario tw_fall --post http://localhost:8000 --channel sms --realtime
Validation suite (writes docs/RESULTS.md):
  python sim/replay.py --suite all --out docs/RESULTS.md
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
import time
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "sim"), str(ROOT)]

from crashsense.detector import Detector, run_trace  # noqa: E402
from crashsense.payload import build_payload  # noqa: E402
from crashsense.sms import encode_sms  # noqa: E402
from synth import crash, hard_brake, pothole  # noqa: E402

SCENARIOS = {
    # name: (profile, trace factory, buttons relative to PRE_ALERT, description)
    "car_red": ("car", lambda: crash("car", 40, 25, seed=1), [], "car frontal crash, dV 40 km/h, 25 g"),
    "car_rollover": ("car", lambda: crash("car", 12, 6, rollover=True, seed=4), [], "car side impact then rollover"),
    "car_cancel": ("car", lambda: crash("car", 40, 25, seed=1), [(5.0, "cancel")], "crash, occupant cancels after 5 s"),
    "car_nofix": ("car", lambda: crash("car", 40, 25, seed=1, gps_fix=False), [], "crash with no GPS fix"),
    "car_powercut": ("car", lambda: crash("car", 40, 25, seed=1, power_cut_after_s=0.5), [],
                     "crash that cuts the 12 V supply"),
    "tw_fall": ("two_wheeler", lambda: crash("two_wheeler", 25, 12, fall=True, seed=1), [],
                "two-wheeler hit, falls, rider not moving"),
    "tw_slide": ("two_wheeler", lambda: crash("two_wheeler", 4, 2.5, fall=True, seed=3), [],
                 "two-wheeler low-side slide, no impact spike"),
    "truck_yellow": ("truck", lambda: crash("truck", 20, 9, seed=1), [], "truck frontal, dV 20 km/h"),
    "truck_rollover": ("truck", lambda: crash("truck", 10, 5, rollover=True, seed=4), [], "truck tips over"),
    "car_pothole": ("car", lambda: pothole("car", seed=0, deep=True), [], "deep pothole (should NOT alert)"),
    "manual_sos": ("car", lambda: hard_brake("car", seed=0), [("abs", 20.0, "sos")], "occupant holds SOS, no crash"),
}


def _post(url, body, content_type):
    req = urllib.request.Request(url, data=body, headers={"Content-Type": content_type}, method="POST")
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.status


def run_scenario(name, post=None, channel="http", device="CU-0001", realtime=False, epoch=None, at=None):
    profile, make, rel_buttons, desc = SCENARIOS[name]
    trace = make()
    if at is not None:  # move the whole simulated trace to another place (GPS track shifted, motion unchanged)
        first = next((x for x in trace.samples if x.lat is not None), None)
        if first is not None:
            dlat, dlon = at[0] - first.lat, at[1] - first.lon
            for x in trace.samples:
                if x.lat is not None:
                    x.lat += dlat
                    x.lon += dlon
    print(f"[SIMULATED] {name}: {desc} (profile {profile}, {len(trace.samples) / 200:.0f} s of 200 Hz data)")
    first = run_trace(Detector(profile), trace)
    pre = next((e for e in first if e.kind == "PRE_ALERT"), None)
    buttons = []
    for b in rel_buttons:
        if b[0] == "abs":
            buttons.append((b[1], b[2]))
        elif pre is not None:
            buttons.append((pre.t + b[0], b[1]))
    det = Detector(profile)
    events = run_trace(det, trace, buttons=buttons)
    sent = []
    for e in events:
        if e.kind == "PRE_ALERT":
            print(f"  t={e.t:6.2f} s  PRE_ALERT ({e.severity}, provisional): buzzer + LED on, 15 s to cancel")
            if realtime:
                for s in range(15, 0, -1):
                    print(f"\r  cancel window: {s:2d} s ", end="", flush=True)
                    time.sleep(1)
                print()
        elif e.kind == "CANCELLED":
            print(f"  t={e.t:6.2f} s  CANCELLED by occupant: nothing sent")
        elif e.kind == "ALERT":
            p = build_payload(e, device, int(epoch if epoch is not None else time.time()))
            sms = encode_sms(p)
            print(f"  t={e.t:6.2f} s  ALERT {e.severity}  dV={e.data['delta_v_kmh']:.1f} km/h  "
                  f"peak={e.data['peak_g']:.1f} g  dir={e.data['direction']}  impacts={e.data['impacts']}  "
                  f"flags={e.data['flags']}")
            print(f"  SMS ({len(sms)} chars): {sms}")
            if post:
                if channel in ("http", "both"):
                    print(f"  POST {post}/api/incidents -> {_post(post + '/api/incidents', json.dumps(p).encode(), 'application/json')}")
                if channel in ("sms", "both"):
                    print(f"  POST {post}/api/sms -> {_post(post + '/api/sms', sms.encode(), 'text/plain')}")
            sent.append(p)
    if not any(e.kind in ("PRE_ALERT", "ALERT") for e in events):
        print("  no alert (correct for non-crash events)")
        for line in det.log[-3:]:
            print(f"  log: {line}")
    return events, sent


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scenario", choices=sorted(SCENARIOS))
    ap.add_argument("--post", help="dashboard base URL, e.g. http://localhost:8000")
    ap.add_argument("--channel", choices=["http", "sms", "both"], default="http")
    ap.add_argument("--device", default="CU-0001")
    ap.add_argument("--realtime", action="store_true", help="show the 15 s cancel countdown in real time")
    ap.add_argument("--suite", choices=["all", "synthetic", "dataset"])
    ap.add_argument("--out", default=str(ROOT / "docs" / "RESULTS.md"))
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--at", help="move the crash to LAT,LON (e.g. 12.93,79.15)")
    ap.add_argument("--epoch", type=int, help="fixed alert time (Unix s); same epoch = same event_id, to show a retry merge")
    a = ap.parse_args(argv)
    if a.list or not (a.scenario or a.suite):
        for k, v in SCENARIOS.items():
            print(f"{k:15s} {v[3]}")
        return
    if a.scenario:
        run_scenario(a.scenario, a.post, a.channel, a.device, a.realtime, a.epoch,
                     tuple(float(v) for v in a.at.split(",")) if a.at else None)
    if a.suite:
        from validate import run_suite  # noqa: PLC0415
        run_suite(a.suite, a.out)


if __name__ == "__main__":
    main()
