"""Run every scenario through the virtual board, offline and fast, and print what a correct unit should do
versus what it did. All SIMULATED.

    .venv/Scripts/python -m vboard.eval                      # starter kit, 3 seeds per scenario
    .venv/Scripts/python -m vboard.eval --hw standalone --seeds 5
    .venv/Scripts/python -m vboard.eval --all-hw             # compare starter / tethered / standalone / pro
(run from sim/, or with sim/ on PYTHONPATH as pytest does)
"""
from __future__ import annotations

import argparse
import collections
import json
import pathlib
import sys
import time

if __package__ in (None, ""):
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from vboard.board import VirtualBoard  # noqa: E402
from vboard.scenarios import SCENARIOS  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[2]
OUT = ROOT / "data" / "vboard"


def run(hw: str, seeds: int, only: list[str] | None = None, quiet: bool = False) -> dict:
    rows, t0 = [], time.perf_counter()
    km = 0.0
    false_alerts_long = 0
    for sid, sc in SCENARIOS.items():
        if only and sid not in only:
            continue
        for seed in range(seeds):
            b = VirtualBoard(sc, hw, seed=seed)
            o = b.run()
            if "long" in sc.tags:
                km += b.plan.cruise_kmh * b.plan.duration_s / 3600 * 0.8
                false_alerts_long += o.result in ("alert", "cancelled", "pre_alert", "stuck_pre_alert")
            rows.append(o.public() | {"seed": seed, "hw": hw})
    by = collections.defaultdict(list)
    for r in rows:
        by[r["scenario"]].append(r)
    if not quiet:
        print(f"\nVirtual board eval  hw={hw}  seeds={seeds}  (SIMULATED)\n")
        print(f"{'scenario':24} {'expect':9} {'pass':>5}  results")
        for sid, rs in by.items():
            ok = sum(r["passed"] for r in rs)
            res = collections.Counter(r["result"] for r in rs)
            sev = collections.Counter(r["severity"] for r in rs if r["severity"])
            extra = ""
            if rs[0]["expected"] == "alert":
                dl = [r["delivered_t"] - (r["truth"][0]["t"] if r["truth"] else 0) for r in rs if r["delivered_t"]]
                extra = f" sev={dict(sev)}" + (f" crash->delivered {min(dl):.0f}-{max(dl):.0f}s" if dl else "")
            flags = collections.Counter(f for r in rs for f in r["flags"])
            mark = "OK " if ok == len(rs) else ("~  " if ok else "XX ")
            print(f"{mark}{sid:21} {rs[0]['expected']:9} {ok}/{len(rs):<3}  {dict(res)}{extra}"
                  + (f" flags={dict(flags)}" if flags else ""))
    total = len(rows)
    passed = sum(r["passed"] for r in rows)
    crash_rows = [r for r in rows if r["expected"] == "alert"]
    quiet_rows = [r for r in rows if r["expected"] == "none"]
    summary = {
        "hw": hw, "seeds": seeds, "runs": total, "passed": passed,
        "crash_detected_and_delivered": f"{sum(r['passed'] for r in crash_rows)}/{len(crash_rows)}",
        "false_triggers_on_quiet_scenarios": f"{sum(r['result'] != 'none' for r in quiet_rows)}/{len(quiet_rows)}",
        "commute_km": round(km, 1), "commute_false_triggers": false_alerts_long,
        "seconds": round(time.perf_counter() - t0, 1),
    }
    if not quiet:
        print(f"\n{passed}/{total} runs passed | crashes delivered {summary['crash_detected_and_delivered']}"
              f" | false triggers {summary['false_triggers_on_quiet_scenarios']}"
              f" | commute: {false_alerts_long} triggers in {km:.1f} km | {summary['seconds']} s")
    return {"summary": summary, "rows": rows}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--hw", default="starter", choices=["starter", "tethered", "standalone", "pro"])
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--all-hw", action="store_true")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    hws = ["starter", "tethered", "standalone", "pro"] if args.all_hw else [args.hw]
    summaries = []
    for hw in hws:
        res = run(hw, args.seeds, args.only)
        summaries.append(res["summary"])
        (OUT / f"eval_{hw}.json").write_text(json.dumps(res, indent=1, default=str))
    if len(hws) > 1:
        print("\nhardware comparison")
        for s in summaries:
            print(f"  {s['hw']:10} pass {s['passed']}/{s['runs']}  crashes {s['crash_detected_and_delivered']}"
                  f"  false {s['false_triggers_on_quiet_scenarios']}  commute {s['commute_false_triggers']}")


if __name__ == "__main__":
    main()
