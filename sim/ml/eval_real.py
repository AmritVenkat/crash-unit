"""False-alarm rate on REAL road recordings (phone /record page, or ESP32 windows saved in the same schema).

Every recording is a non-crash event, so every "crash" verdict is a false alarm. Prints, per label, how often the
ML classifier and the fixed-threshold baseline would raise one, and writes data/real/eval.json.

Run (repo root):  .venv/Scripts/python sim/ml/eval_real.py [--file data/real/recordings.jsonl] [--min 30]

Limits printed with the result: a phone is not the chassis unit (different mount, axis and vibration path), and the
speed gate in the firmware would ignore many slow events that are counted here.
"""
from __future__ import annotations

import argparse
import collections
import json
import pathlib
import sys

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sim"))
sys.path.insert(0, str(ROOT))

from dashboard.recordings import DEFAULT_FILE, RecordingStore  # noqa: E402
from ml import features as F  # noqa: E402
from ml.model import Scorer  # noqa: E402


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95 % interval for a rate: honest error bars when n is small."""
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (round(max(0.0, c - h), 3), round(min(1.0, c + h), 3))


def evaluate(windows: list[dict], scorer: Scorer | None = None) -> dict:
    scorer = scorer or Scorer()
    rows = collections.defaultdict(lambda: {"n": 0, "ml": 0, "baseline": 0, "ml_classes": collections.Counter()})
    for w in windows:
        r = rows[w["label"]]
        r["n"] += 1
        res = scorer.score(w)
        r["ml"] += int(res["is_crash"])
        r["ml_classes"][res["event"]] += 1
        r["baseline"] += int(bool(F.baseline_is_crash(F.from_window(w))[0]))
    out = {}
    tot = {"n": 0, "ml": 0, "baseline": 0}
    for label, r in sorted(rows.items()):
        out[label] = {"n": r["n"], "ml_false_alarms": r["ml"], "ml_rate": round(r["ml"] / r["n"], 3),
                      "ml_rate_95ci": wilson(r["ml"], r["n"]), "baseline_false_alarms": r["baseline"],
                      "baseline_rate": round(r["baseline"] / r["n"], 3),
                      "baseline_rate_95ci": wilson(r["baseline"], r["n"]),
                      "ml_predicted_as": dict(r["ml_classes"].most_common(3))}
        for k in tot:
            tot[k] += r[k]
    return {"model": scorer.kind, "total_windows": tot["n"],
            "overall": {"ml_rate": round(tot["ml"] / tot["n"], 3) if tot["n"] else None,
                        "ml_rate_95ci": wilson(tot["ml"], tot["n"]),
                        "baseline_rate": round(tot["baseline"] / tot["n"], 3) if tot["n"] else None,
                        "baseline_rate_95ci": wilson(tot["baseline"], tot["n"])},
            "by_label": out,
            "limits": ["REAL roads, but a phone, not the chassis unit",
                       "no crashes in this data: it measures false alarms only, not detection",
                       "the firmware speed gate is not applied here"]}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default=str(DEFAULT_FILE))
    ap.add_argument("--min", type=int, default=30, help="warn when a label has fewer windows than this")
    a = ap.parse_args(argv)
    windows = RecordingStore(a.file).load()
    if not windows:
        print(f"No recordings in {a.file}. Record some with the /record page first.")
        return 1
    rep = evaluate(windows)
    out = pathlib.Path(a.file).with_name("eval.json")
    out.write_text(json.dumps(rep, indent=1), encoding="utf-8")
    print(f"REAL road windows: {rep['total_windows']}   model: {rep['model']}")
    print(f"{'label':16} {'n':>5} {'ML false alarms':>22} {'threshold false alarms':>26}")
    for label, r in rep["by_label"].items():
        lo, hi = r["ml_rate_95ci"]
        blo, bhi = r["baseline_rate_95ci"]
        flag = "  (few samples)" if r["n"] < a.min else ""
        print(f"{label:16} {r['n']:>5} {r['ml_rate']:>8.1%} [{lo:.0%}-{hi:.0%}]{'':>4} "
              f"{r['baseline_rate']:>10.1%} [{blo:.0%}-{bhi:.0%}]{flag}")
    print("Limits: " + "; ".join(rep["limits"]))
    print(f"Written: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
