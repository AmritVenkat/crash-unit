"""Train the event classifier and severity regressor on SIMULATED windows; write metrics for the admin UI.

Run (repo root):  .venv/Scripts/python -m ml.train            (pythonpath includes sim/, see pyproject)
   or            python sim/ml/train.py --n 50000
Outputs:
  data/ml/metrics.json           accuracy, per-class F1, confusion matrix, FPR, ROC, importances, latency
  data/ml/models/*.joblib        models used live by the dashboard (git-ignored, re-create with this script)
  data/ml/sample_windows.json    3 windows per class in the telemetry JSON schema
  firmware/include/cs_model.h    small random forest as C (emlearn), optional
Every number is measured on SIMULATED data. NOT validated on real crashes.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib
import sys
import time

import numpy as np

if __package__ in (None, ""):
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import joblib  # noqa: E402
from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestClassifier  # noqa: E402
from sklearn.metrics import (accuracy_score, confusion_matrix, mean_absolute_error,  # noqa: E402
                             precision_recall_fscore_support, r2_score, roc_auc_score, roc_curve)
from sklearn.model_selection import train_test_split  # noqa: E402

from ml import features as F  # noqa: E402
from ml import imu_synth as S  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[2]
OUT = ROOT / "data" / "ml"
SEED = 42


def _binary(y_labels):
    return np.isin(y_labels, list(S.CRASH_CLASSES))


def _roc_points(y, score, keep=60):
    fpr, tpr, thr = roc_curve(y, score)
    idx = np.unique(np.linspace(0, len(fpr) - 1, min(keep, len(fpr))).astype(int))
    return {"fpr": np.round(fpr[idx], 4).tolist(), "tpr": np.round(tpr[idx], 4).tolist(),
            "auc": round(float(roc_auc_score(y, score)), 4)}


def _bin_metrics(y, pred):
    tp = int((pred & y).sum()); fp = int((pred & ~y).sum()); tn = int((~pred & ~y).sum()); fn = int((~pred & y).sum())
    prec = tp / max(tp + fp, 1); rec = tp / max(tp + fn, 1)
    return {"accuracy": round((tp + tn) / len(y), 4), "precision": round(prec, 4), "recall": round(rec, 4),
            "f1": round(2 * prec * rec / max(prec + rec, 1e-9), 4), "false_positive_rate": round(fp / max(fp + tn, 1), 4),
            "tp": tp, "fp": fp, "tn": tn, "fn": fn}


def train(n: int = 50_000, seed: int = S.SEED, out: pathlib.Path = OUT, export_c: bool = True,
          n_trees: int = 120, verbose: bool = True) -> dict:
    t0 = time.time()
    log = print if verbose else (lambda *a, **k: None)
    log(f"generating {n} SIMULATED windows (seed {seed}) ...")
    acc, gyr, meta = S.generate(n, seed)
    X = F.extract(acc, gyr, meta["speed_before_kmh"], meta["speed_after_kmh"], meta["belts_frac"], meta["occupants"])
    y = meta["label"]
    sev = meta["severity_score"].astype(float)
    idx_tr, idx_te = train_test_split(np.arange(n), test_size=0.2, random_state=SEED, stratify=y)
    log(f"  generated + features in {time.time() - t0:.0f} s; training ...")

    clf = RandomForestClassifier(n_estimators=n_trees, max_depth=16, min_samples_leaf=2, class_weight="balanced",
                                 n_jobs=-1, random_state=SEED)
    clf.fit(X[idx_tr], y[idx_tr])
    crash_tr = idx_tr[_binary(y[idx_tr])]
    crash_te = idx_te[_binary(y[idx_te])]
    reg = HistGradientBoostingRegressor(max_iter=300, learning_rate=0.08, random_state=SEED)
    reg.fit(X[crash_tr], sev[crash_tr])

    # ---- classifier metrics
    Xte, yte = X[idx_te], y[idx_te]
    pred = clf.predict(Xte)
    proba = clf.predict_proba(Xte)
    classes = list(clf.classes_)
    order = [c for c in S.CLASSES if c in classes]
    p, r, f1, sup = precision_recall_fscore_support(yte, pred, labels=order, average=None, zero_division=0)
    per_class = {c: {"precision": round(float(p[i]), 4), "recall": round(float(r[i]), 4), "f1": round(float(f1[i]), 4),
                     "support": int(sup[i])} for i, c in enumerate(order)}
    cm = confusion_matrix(yte, pred, labels=order).tolist()
    crash_cols = [classes.index(c) for c in classes if c in S.CRASH_CLASSES]
    p_crash = proba[:, crash_cols].sum(1)
    yb = _binary(yte)
    ml_bin = _bin_metrics(yb, p_crash >= 0.5)
    base_pred = F.baseline_is_crash(Xte)
    base_bin = _bin_metrics(yb, base_pred)
    neg_classes = [c for c in S.CLASSES if c not in S.CRASH_CLASSES]
    false_alarms = {c: {"ml": round(float((p_crash[yte == c] >= 0.5).mean()), 4),
                        "baseline": round(float(base_pred[yte == c].mean()), 4)} for c in neg_classes}

    # ---- regressor metrics (on crash windows)
    sev_pred = np.clip(reg.predict(X[crash_te]), 0, 100)
    sev_true = sev[crash_te]
    sev_base = F.baseline_severity(X[crash_te])
    cls_true = [S.severity_class(s) for s in sev_true]
    cls_pred = [S.severity_class(s) for s in sev_pred]
    cls_base = [S.severity_class(s) for s in sev_base]
    regm = {"mae": round(float(mean_absolute_error(sev_true, sev_pred)), 2),
            "r2": round(float(r2_score(sev_true, sev_pred)), 4),
            "severity_class_accuracy": round(float(accuracy_score(cls_true, cls_pred)), 4),
            "baseline_mae": round(float(mean_absolute_error(sev_true, sev_base)), 2),
            "baseline_r2": round(float(r2_score(sev_true, sev_base)), 4),
            "baseline_severity_class_accuracy": round(float(accuracy_score(cls_true, cls_base)), 4),
            "severity_confusion": confusion_matrix(cls_true, cls_pred, labels=S.SEVERITY_CLASSES[1:]).tolist(),
            "severity_labels": S.SEVERITY_CLASSES[1:],
            "scatter": [[round(float(a), 1), round(float(b), 1)] for a, b in
                        list(zip(sev_true, sev_pred))[:400]]}

    # ---- direction rule on crash test windows
    dir_true = meta["direction"][crash_te]
    sub = crash_te[:2000]
    dir_pred = np.array([F.impact_direction(acc[i], gyr[i]) for i in sub])
    dir_acc = float((dir_pred == meta["direction"][sub]).mean())

    # ---- latency: one window, features + both models, single thread
    clf.set_params(n_jobs=1)
    one = idx_te[0]
    times = []
    for _ in range(200):
        s = time.perf_counter()
        f = F.extract(acc[one], gyr[one], meta["speed_before_kmh"][one], meta["speed_after_kmh"][one],
                      meta["belts_frac"][one], meta["occupants"][one])
        clf.predict_proba(f)
        reg.predict(f)
        times.append((time.perf_counter() - s) * 1000)
    s = time.perf_counter()
    F.extract(acc[idx_te[:2000]], gyr[idx_te[:2000]], 50, 0, 1, 1)
    feat_batch_us = (time.perf_counter() - s) / 2000 * 1e6

    imp = sorted(zip(F.NAMES, clf.feature_importances_), key=lambda kv: -kv[1])
    metrics = {
        "note": S.LABEL_NOTE,
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "dataset": {"windows": n, "fs_hz": S.FS, "window_s": S.N / S.FS, "seed": seed, "split_seed": SEED,
                    "train": int(len(idx_tr)), "test": int(len(idx_te)),
                    "class_counts": {c: int((y == c).sum()) for c in S.CLASSES}},
        "classifier": {"model": f"RandomForest ({n_trees} trees, depth 16, balanced classes)",
                       "accuracy": round(float(accuracy_score(yte, pred)), 4),
                       "macro_f1": round(float(np.mean(f1)), 4), "per_class": per_class,
                       "labels": order, "confusion_matrix": cm},
        "crash_vs_not": {"ml": ml_bin, "baseline": base_bin,
                         "baseline_rule": "peak >= 4 g for >= 20 ms, or tilt >= 60 deg with gyro >= 100 deg/s",
                         "roc_ml": _roc_points(yb, p_crash),
                         "roc_baseline_peak_g": _roc_points(yb, Xte[:, F.NAMES.index("peak_g")]),
                         "false_alarm_rate_by_class": false_alarms},
        "severity": {"model": "HistGradientBoosting regressor (crash windows only)", **regm},
        "direction_rule_accuracy": round(dir_acc, 4),
        "feature_importance": [{"feature": k, "importance": round(float(v), 4)} for k, v in imp],
        "latency_ms": {"single_window_median": round(float(np.median(times)), 3),
                       "single_window_p95": round(float(np.percentile(times, 95)), 3),
                       "features_per_window_batched_us": round(feat_batch_us, 1),
                       "where": "laptop CPU, Python, 1 thread (not the ESP32)"},
        "train_seconds": None,
    }

    out.mkdir(parents=True, exist_ok=True)
    (out / "models").mkdir(exist_ok=True)
    joblib.dump({"model": clf, "features": F.NAMES, "note": S.LABEL_NOTE}, out / "models" / "event_classifier.joblib",
                compress=3)
    joblib.dump({"model": reg, "features": F.NAMES, "note": S.LABEL_NOTE}, out / "models" / "severity_regressor.joblib",
                compress=3)
    rng = np.random.default_rng(seed + 1)
    samples = [S.to_json(S.make_window(c, rng)) for c in S.CLASSES for _ in range(3)]
    (out / "sample_windows.json").write_text(json.dumps({"note": S.LABEL_NOTE, "windows": samples}))

    if export_c:
        metrics["esp32_export"] = _export_c(X[idx_tr], y[idx_tr], Xte, yte, log)
    metrics["train_seconds"] = round(time.time() - t0, 1)
    (out / "metrics.json").write_text(json.dumps(metrics, indent=1))
    log(f"done in {metrics['train_seconds']} s: accuracy {metrics['classifier']['accuracy']}, "
        f"crash FPR ml {ml_bin['false_positive_rate']} vs baseline {base_bin['false_positive_rate']}, "
        f"severity MAE {regm['mae']} (baseline {regm['baseline_mae']})")
    return metrics


def _export_c(Xtr, ytr, Xte, yte, log):
    """Small forest for the ESP32 as a C header (emlearn). Optional: skipped if emlearn is missing."""
    try:
        import emlearn
    except Exception as e:  # noqa: BLE001
        return {"exported": False, "reason": f"emlearn not available: {e}"}
    small = RandomForestClassifier(n_estimators=10, max_depth=8, class_weight="balanced", random_state=SEED)
    labels = sorted(set(ytr))
    small.fit(Xtr, np.array([labels.index(v) for v in ytr]))
    acc = float((small.predict(Xte) == np.array([labels.index(v) for v in yte])).mean())
    path = ROOT / "firmware" / "include" / "cs_model.h"
    try:
        cmodel = emlearn.convert(small, method="inline")
        cmodel.save(file=str(path), name="cs_event_model")
        text = path.read_text()
        hdr = ("// GENERATED by sim/ml/train.py (emlearn). SIMULATED training data, NOT validated on real crashes.\n"
               f"// Classes (index order): {', '.join(labels)}\n"
               f"// Features (order): {', '.join(F.NAMES)}\n")
        path.write_text(hdr + text)
        log(f"  ESP32 model: {path.relative_to(ROOT)} ({path.stat().st_size // 1024} KB, accuracy {acc:.3f})")
        return {"exported": True, "path": str(path.relative_to(ROOT)).replace("\\", "/"), "trees": 10, "max_depth": 8,
                "accuracy": round(acc, 4), "size_kb": round(path.stat().st_size / 1024, 1), "class_order": labels,
                "note": "header only: not yet called from the firmware"}
    except Exception as e:  # noqa: BLE001
        return {"exported": False, "reason": repr(e)}


def main():
    ap = argparse.ArgumentParser(description="Train classifier + severity regressor on SIMULATED IMU windows")
    ap.add_argument("--n", type=int, default=50_000)
    ap.add_argument("--seed", type=int, default=S.SEED)
    ap.add_argument("--trees", type=int, default=120)
    ap.add_argument("--no-c", action="store_true", help="skip the emlearn C header export")
    a = ap.parse_args()
    train(a.n, a.seed, OUT, not a.no_c, a.trees)


if __name__ == "__main__":
    main()
