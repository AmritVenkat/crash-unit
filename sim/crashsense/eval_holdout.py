"""Score the frozen detector on recordings it has never seen.

    python sim/crashsense/eval_holdout.py                       # everything in data/holdout/
    python sim/crashsense/eval_holdout.py --dir some/folder --json report.json

File name:  <label>__<profile>__<anything>.csv|.json|.log      e.g. speed_breaker__two_wheeler__ramesh_01.log
  label     fall, crash (must alert)  |  speed_breaker, pothole, hard_braking, sharp_turn, normal_driving,
            device_drop (must stay quiet)
  profile   two_wheeler, car, truck
  .csv      header row: t_s (or t_ms), ax_g, ay_g, az_g, gx_dps, gy_dps, gz_dps [, speed_kmh] [, hax_g, hay_g, haz_g]
  .json     {"samples": [{same keys}, ...]}
  .log      serial capture of the `logger` firmware build (lines "IMU,<ms>,ax,ay,az,gx,gy,gz,<speed or empty>")
How to record: hardware/README.md.

A recording counts as "alerted" when the 15 s cancel window opens (PRE_ALERT). There is no option to change a
threshold, on purpose. The report prints a fingerprint of the detector code: note it BEFORE recording. If it changes
after you have looked at the results, these files are no longer unseen and you need new ones.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import pathlib
import sys
from collections import defaultdict

if __package__ in (None, ""):
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from crashsense.config import FS, PROFILES  # noqa: E402
from crashsense.detector import Detector, Sample, run_trace  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[2]
POSITIVE = ("fall", "crash")
NEGATIVE = ("speed_breaker", "pothole", "hard_braking", "sharp_turn", "normal_driving", "device_drop")
AXES = ("ax_g", "ay_g", "az_g", "gx_dps", "gy_dps", "gz_dps")
HIGH_G = ("hax_g", "hay_g", "haz_g")
MIN_HZ = 50.0       # slower than this, a 100 ms crash pulse is only a few samples
MAX_GAP_S = 0.5
MIN_LEN_S = 5.0


def fingerprint() -> str:
    h = hashlib.sha256()
    for name in ("config", "detector", "filters", "ringbuffer", "severity"):
        text = (pathlib.Path(__file__).parent / f"{name}.py").read_text(encoding="utf-8")   # same on CRLF and LF
        h.update(text.encode())
    return h.hexdigest()[:12]


def parse_name(path: pathlib.Path) -> tuple[str, str]:
    part = path.stem.split("__")
    if len(part) < 2 or part[0] not in POSITIVE + NEGATIVE or part[1] not in PROFILES:
        raise ValueError("name must be <label>__<profile>__<anything>, with a label and profile from the list")
    return part[0], part[1]


def _text(path) -> str:
    raw = path.read_bytes()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):      # Windows PowerShell's ">" writes UTF-16
        return raw.decode("utf-16", errors="replace")
    return raw.decode("utf-8-sig", errors="replace")


def _rows(path) -> list[dict]:
    text = _text(path)
    if path.suffix == ".json":
        return json.loads(text)["samples"]
    if path.suffix == ".csv":
        return list(csv.DictReader(text.splitlines()))
    rows = []
    for line in text.splitlines():
        p = line[line.find("IMU,"):].strip().split(",") if "IMU," in line else []
        if len(p) == 9:                              # half lines at the start or end are skipped
            rows.append(dict(zip(("t_ms", *AXES, "speed_kmh"), p[1:])))
    return rows


def load(path: pathlib.Path) -> list[Sample]:
    """Read one recording and resample it to the detector's 200 Hz. Raises ValueError if it cannot be scored."""
    rows = _rows(path)
    if not rows:
        raise ValueError("no samples")

    def num(r, key):
        v = r.get(key)
        return None if v is None or str(v).strip() == "" else float(v)
    ms = "t_s" not in rows[0]
    if ms and "t_ms" not in rows[0]:
        raise ValueError("needs a t_s or t_ms column")
    keys = AXES + (HIGH_G if HIGH_G[0] in rows[0] else ())
    t, vals, speed = [], [], []
    for i, r in enumerate(rows):
        try:
            v = [num(r, k) for k in keys]
            ti = num(r, "t_ms" if ms else "t_s")
            sp = num(r, "speed_kmh")
        except ValueError as e:
            raise ValueError(f"row {i + 1}: {e}") from e
        if ti is None or None in v or not all(map(math.isfinite, [ti, *v])):
            raise ValueError(f"row {i + 1}: time or an axis is missing ({', '.join(keys)})")
        t.append(ti / 1000 if ms else ti)
        vals.append(v)
        speed.append(sp if sp is not None and math.isfinite(sp) else None)
    gaps = [b - a for a, b in zip(t, t[1:])]
    if not gaps or min(gaps) < 0:
        raise ValueError("time must increase")
    length = t[-1] - t[0]
    if length < MIN_LEN_S:
        raise ValueError(f"only {length:.1f} s long, needs {MIN_LEN_S:g} s or more")
    if len(gaps) / length < MIN_HZ:
        raise ValueError(f"{len(gaps) / length:.0f} Hz is too slow, needs {MIN_HZ:g} Hz or more")
    if max(gaps) > MAX_GAP_S:
        raise ValueError(f"{max(gaps):.1f} s of data missing in the middle")

    out, j = [], 0
    for n in range(int(length * FS) + 1):
        now = t[0] + n / FS
        while j < len(t) - 2 and t[j + 1] <= now:
            j += 1
        span = t[j + 1] - t[j]
        f = min(1.0, (now - t[j]) / span) if span > 0 else 0.0
        v = [a + (b - a) * f for a, b in zip(vals[j], vals[j + 1])]
        out.append(Sample(n / FS, *v[:6], *(v[6:] or v[:3]), speed[j], None, None))
    return out


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95 % interval for k out of n. Small samples give wide intervals: that is the point of printing it."""
    if n == 0:
        return 0.0, 1.0
    p, d = k / n, 1 + z * z / n
    mid, half = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (mid - half) / d), min(1.0, (mid + half) / d)


def evaluate(folder: pathlib.Path) -> dict:
    runs, skipped = [], []
    for path in sorted(p for p in folder.glob("*") if p.suffix in (".csv", ".json", ".log")):
        try:
            label, profile = parse_name(path)
            samples = load(path)
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            skipped.append({"file": path.name, "reason": str(e) or type(e).__name__})
            continue
        events = run_trace(Detector(profile), samples)
        pre = next((e for e in events if e.kind == "PRE_ALERT"), None)
        runs.append({"file": path.name, "label": label, "profile": profile, "seconds": round(samples[-1].t, 1),
                     "expected": label in POSITIVE, "alerted": pre is not None,
                     "alert_at_s": round(pre.t, 1) if pre else None, "severity": pre.severity if pre else None,
                     "has_speed": any(s.speed_kmh is not None for s in samples)})
    tp = sum(r["expected"] and r["alerted"] for r in runs)
    fn = sum(r["expected"] and not r["alerted"] for r in runs)
    fp = sum(not r["expected"] and r["alerted"] for r in runs)
    tn = len(runs) - tp - fn - fp
    quiet_h = sum(r["seconds"] for r in runs if not r["expected"]) / 3600
    return {"fingerprint": fingerprint(), "tp": tp, "fn": fn, "fp": fp, "tn": tn,
            "precision": tp / (tp + fp) if tp + fp else None, "recall": tp / (tp + fn) if tp + fn else None,
            "false_positive_rate": fp / (fp + tn) if fp + tn else None, "quiet_hours": round(quiet_h, 3),
            "runs": runs, "skipped": skipped}


def report(r: dict) -> str:
    def line(name, k, n):
        if n == 0:
            return f"  {name:<20} no recordings"
        lo, hi = wilson(k, n)
        return f"  {name:<20} {k}/{n} = {k / n:.0%}   (95 % interval {lo:.0%} to {hi:.0%})"
    tp, fn, fp, tn = (r[k] for k in ("tp", "fn", "fp", "tn"))
    out = [f"Holdout report. Detector fingerprint {r['fingerprint']}, thresholds frozen.", "",
           f"  {'recording type':<20}{'files':>6}{'alerted':>9}{'wrong':>7}"]
    by = defaultdict(list)
    for x in r["runs"]:
        by[x["label"]].append(x)
    for label in POSITIVE + NEGATIVE:
        if by[label]:
            alerted = sum(x["alerted"] for x in by[label])
            wrong = sum(x["alerted"] != x["expected"] for x in by[label])
            out.append(f"  {label:<20}{len(by[label]):>6}{alerted:>9}{wrong:>7}")
    out += ["", line("Precision", tp, tp + fp), line("Recall", tp, tp + fn), line("False-positive rate", fp, fp + tn),
            f"  False alerts: {fp} in {r['quiet_hours']:.2f} h of non-crash recording"]
    wrong = [x for x in r["runs"] if x["alerted"] != x["expected"]]
    if wrong:
        out += ["", "Wrong results:"]
        out += [f"  {x['file']}: " + (f"false alert at {x['alert_at_s']} s ({x['severity']})" if x["alerted"]
                                      else f"missed ({x['seconds']} s recording)") for x in wrong]
    if any(not x["has_speed"] for x in r["runs"]):
        out += ["", "Some recordings have no speed. The speed gate then stays open, as in a unit without a GPS fix."]
    if r["skipped"]:
        out += ["", "NOT scored:"] + [f"  {s['file']}: {s['reason']}" for s in r["skipped"]]
    return "\n".join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Score the frozen detector on unseen recordings.")
    ap.add_argument("--dir", type=pathlib.Path, default=ROOT / "data" / "holdout")
    ap.add_argument("--json", type=pathlib.Path, help="also write the full result here")
    a = ap.parse_args(argv)
    r = evaluate(a.dir)
    if a.json:
        a.json.write_text(json.dumps(r, indent=1), encoding="utf-8")
    if not r["runs"]:
        print(f"No usable recordings in {a.dir}. See hardware/README.md for how to make them.")
        for s in r["skipped"]:
            print(f"  {s['file']}: {s['reason']}")
        return 1
    print(report(r))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
