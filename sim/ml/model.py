"""Runtime inference: event class + severity for one window (synthetic or ESP32, same schema).

Uses the trained models in data/ml/models/ if present; otherwise the fixed-threshold baseline.
The result always says which one ran.

v2 adds two layers on top of the classifier:
- anomaly: IsolationForest trained on normal riding only. 0 = looks like the road, 1 = nothing like it.
- fusion: independent signals that agree. The IMU classifier is one; the anomaly score, a loud bang on the
  microphone and the cabin pressure pulse of an airbag are the others (the last two only when fitted).
  "confirmed" needs the classifier plus at least one other signal. It never cancels an alert the board sent:
  it ranks and explains, the 15 s cancel window stays the safety net.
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
        self.clf = self.reg = self.iso = None
        self.iso_scale = (0.0, 1.0)
        if load:
            try:
                import joblib
                self.clf = joblib.load(models_dir / "event_classifier.joblib")["model"]
                self.reg = joblib.load(models_dir / "severity_regressor.joblib")["model"]
                self.clf.set_params(n_jobs=1)
            except Exception:  # noqa: BLE001 - missing or unreadable models: use the baseline
                self.clf = self.reg = None
            try:
                import joblib
                d = joblib.load(models_dir / "anomaly_detector.joblib")
                if self.clf is not None and getattr(self.clf, "n_features_in_", 0) == len(F.NAMES):
                    self.iso, self.iso_scale = d["model"], tuple(d["scale"])
                    self.iso.set_params(n_jobs=1)
            except Exception:  # noqa: BLE001 - optional layer
                self.iso = None
            if self.clf is not None and getattr(self.clf, "n_features_in_", len(F.NAMES)) != len(F.NAMES):
                self.clf = self.reg = None   # models from an older feature set: retrain (python -m ml.train)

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
        anomaly = None
        if self.iso is not None:
            raw = float(-self.iso.score_samples(f)[0])
            lo, hi = self.iso_scale
            anomaly = round(float(np.clip((raw - lo) / max(hi - lo, 1e-9), 0, 1)), 3)
        fusion = fuse(p_crash, anomaly, w.get("mic_db"), w.get("baro_jump_hpa"))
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
            "anomaly": anomaly,
            "fusion": fusion,
            "inference_ms": round((time.perf_counter() - t0) * 1000, 2),
            "note": S.LABEL_NOTE,
        }


MIC_BANG_DB = 110.0       # impact bang + glass, well above traffic (~85-95 dB at the unit)
BARO_AIRBAG_HPA = 1.5     # closed-cabin pressure pulse when airbags fire


def fuse(p_crash: float, anomaly: float | None, mic_db: float | None = None, baro_jump_hpa: float | None = None) -> dict:
    """Independent signals that agree. Only fitted sensors take part; a missing one is not a "no"."""
    signals, available = [], ["imu"]
    if p_crash >= 0.5:
        signals.append("imu")
    if anomaly is not None:
        available.append("anomaly")
        if anomaly >= 0.8:
            signals.append("anomaly")
    if mic_db is not None:
        available.append("mic")
        if mic_db >= MIC_BANG_DB:
            signals.append("mic")
    if baro_jump_hpa is not None:
        available.append("baro")
        if baro_jump_hpa >= BARO_AIRBAG_HPA:
            signals.append("baro")
    confirmed = "imu" in signals and len(signals) >= 2
    if confirmed:
        verdict = "confirmed by " + " + ".join(signals)
    elif "imu" in signals:
        verdict = "IMU only" + ("" if len(available) > 1 else " (no second sensor fitted)")
    elif len(signals):
        verdict = "IMU says no crash; " + " + ".join(signals) + " disagree"
    else:
        verdict = "no crash signal"
    return {"signals": signals, "available": available, "confirmed": confirmed, "verdict": verdict}
