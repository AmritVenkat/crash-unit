"""Runtime inference: event class + severity for one window (synthetic or ESP32, same schema).

Uses the trained models in data/ml/models/ if present; otherwise the fixed-threshold baseline.
The result always says which one ran.
"""
from __future__ import annotations

import pathlib
import time

import numpy as np

from . import features as F
from . import imu_synth as S

MODELS = pathlib.Path(__file__).resolve().parents[2] / "data" / "ml" / "models"


class Scorer:
    def __init__(self, models_dir: pathlib.Path = MODELS, load: bool = True):
        self.clf = self.reg = None
        if load:
            try:
                import joblib
                self.clf = joblib.load(models_dir / "event_classifier.joblib")["model"]
                self.reg = joblib.load(models_dir / "severity_regressor.joblib")["model"]
                self.clf.set_params(n_jobs=1)
            except Exception:  # noqa: BLE001 - missing or unreadable models: use the baseline
                self.clf = self.reg = None

    @property
    def kind(self) -> str:
        return "ml" if self.clf is not None else "baseline"

    def score(self, w: dict) -> dict:
        t0 = time.perf_counter()
        f = F.from_window(w)
        direction = F.impact_direction(w["accel_g"], w["gyro_dps"], w.get("fs", F.FS))
        if self.clf is not None:
            proba = self.clf.predict_proba(f)[0]
            classes = list(self.clf.classes_)
            top = int(np.argmax(proba))
            p_crash = float(sum(p for c, p in zip(classes, proba) if c in S.CRASH_CLASSES))
            event = str(classes[top])
            sev = float(np.clip(self.reg.predict(f)[0], 0, 100)) if p_crash >= 0.5 else 0.0
            probs = {str(c): round(float(p), 3) for c, p in sorted(zip(classes, proba), key=lambda kv: -kv[1])[:4]}
        else:
            crash = bool(F.baseline_is_crash(f)[0])
            p_crash = 1.0 if crash else 0.0
            event = "crash (threshold)" if crash else "no crash (threshold)"
            sev = float(F.baseline_severity(f)[0]) if crash else 0.0
            probs = {}
        is_crash = p_crash >= 0.5
        if direction == "rollover" and event == "rollover":
            sev = max(sev, 55.0)
        return {
            "model": self.kind,
            "event": event,
            "p_crash": round(p_crash, 3),
            "is_crash": is_crash,
            "top_probs": probs,
            "severity_score": round(sev, 1),
            "severity_class": S.severity_class(sev, is_crash),
            "direction": direction if is_crash else "none",
            "features": {k: round(float(v), 2) for k, v in zip(F.NAMES, f[0])},
            "inference_ms": round((time.perf_counter() - t0) * 1000, 2),
            "note": S.LABEL_NOTE,
        }
