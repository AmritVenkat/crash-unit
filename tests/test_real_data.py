"""Phone road-data recorder: conversion to the shared window schema, storage, the upload route and the evaluator.

The phone recordings here are synthetic stand-ins (no real data ships with the repo).
"""
import numpy as np
import pytest
from fastapi.testclient import TestClient

from dashboard.app import create_app
from dashboard.recordings import G, N, RecordingStore, to_window
from ml.eval_real import evaluate, wilson
from test_dashboard import hosp_csv, no_net_router  # noqa: F401


def phone_rec(label="pothole", seconds=4.0, hz=60, bump_at=2.5, bump_g=2.5, tilt=True, rid="r1"):
    """A phone lying tilted in a holder (gravity not on z), riding, with one vertical bump."""
    t = np.arange(0, seconds, 1 / hz)
    rng = np.random.default_rng(0)
    g_dir = np.array([0.0, 0.6, 0.8]) if tilt else np.array([0.0, 0.0, 1.0])
    acc = np.tile(g_dir * G, (len(t), 1)) + rng.normal(0, 0.15, (len(t), 3))
    acc += np.outer(np.exp(-((t - bump_at) / 0.05) ** 2) * bump_g * G, g_dir)
    gyr = rng.normal(0, 2, (len(t), 3))
    samples = np.column_stack([t * 1000 + 5000, acc, gyr]).tolist()
    return {"id": rid, "label": label, "samples": samples, "speed_kmh": 32.0, "lat": 12.97123, "lon": 80.04567,
            "vehicle": "two_wheeler", "mount": "handlebar_holder"}


def test_window_is_gravity_aligned_resampled_and_centred_on_the_bump():
    w = to_window(phone_rec())
    acc = np.asarray(w["accel_g"])
    assert acc.shape == (N, 3) and len(w["gyro_dps"]) == N and w["fs"] == 100
    assert np.mean(acc[:40, 2]) == pytest.approx(1.0, abs=0.05)          # gravity now on +z
    assert abs(np.mean(acc[:40, 1])) < 0.05
    assert 70 <= int(np.argmax(np.linalg.norm(acc, axis=1))) <= 90         # peak 0.8 s into the window
    assert w["lat"] == 12.9712 and w["speed_before_kmh"] == 32.0           # position coarsened to ~10 m


@pytest.mark.parametrize("bad, msg", [
    ({"label": "severe_crash"}, "label"),                  # crashes can never be recorded
    ({"seconds": 1.5}, "at least 2 s"),
    ({"hz": 20}, "at least 2 s"),
])
def test_bad_recordings_are_rejected(bad, msg):
    kw = {k: v for k, v in bad.items() if k != "label"}
    rec = phone_rec(**kw)
    if "label" in bad:
        rec["label"] = bad["label"]
    with pytest.raises(ValueError, match=msg):
        to_window(rec)


def test_store_dedupes_resent_uploads(tmp_path):
    st = RecordingStore(tmp_path / "r.jsonl")
    out = st.add([phone_rec(rid="a"), phone_rec(rid="b", label="speed_breaker"), {"label": "pothole"}])
    assert out["saved"] == ["a", "b"] and len(out["rejected"]) == 1
    assert st.add([phone_rec(rid="a")])["saved"] == ["a"]                   # re-sent: acknowledged, not duplicated
    assert st.summary()["total"] == 2 and st.summary()["by_label"] == {"pothole": 1, "speed_breaker": 1}


def test_upload_route_and_page(hosp_csv, tmp_path):  # noqa: F811
    c = TestClient(create_app(hosp_csv, router=no_net_router, recordings=RecordingStore(tmp_path / "r.jsonl")))
    assert c.get("/record").status_code == 200
    assert c.post("/api/recordings", json=[phone_rec()]).json()["saved"] == ["r1"]
    assert c.get("/api/recordings/summary").json()["total"] == 1
    assert c.post("/api/recordings", json={"not": "a list"}).status_code == 422


def test_evaluator_counts_false_alarms_with_intervals():
    ws = [to_window(phone_rec(rid=str(i), bump_g=1.0 + i * 0.4)) for i in range(6)]
    rep = evaluate(ws)
    r = rep["by_label"]["pothole"]
    assert r["n"] == 6 and 0 <= r["ml_rate"] <= 1 and 0 <= r["baseline_rate"] <= 1
    assert rep["limits"] and rep["total_windows"] == 6
    lo, hi = wilson(0, 30)
    assert lo == 0.0 and 0.1 < hi < 0.13            # 0 of 30 still allows up to ~11 %
