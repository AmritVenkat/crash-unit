"""AI model v2: features without GPS, the vboard-physics data source, anomaly + fusion layer."""
import math

import numpy as np

from ml import features as F
from ml import vboard_data as V
from ml.model import Scorer, fuse


def test_features_drop_seatbelt_and_occupants_and_mark_missing_speed():
    assert "belts_frac" not in F.NAMES and "occupants" not in F.NAMES
    acc = np.zeros((200, 3)); acc[:, 2] = 1.0
    gyr = np.zeros((200, 3))
    f_none = F.extract(acc, gyr, float("nan"), float("nan"))[0]
    f_gps = F.extract(acc, gyr, 50.0, 10.0)[0]
    i = F.NAMES.index
    assert f_none[i("speed_known")] == 0 and f_none[i("speed_before_kmh")] == 0
    assert f_gps[i("speed_known")] == 1 and f_gps[i("speed_drop_kmh")] == 40
    assert not np.isnan(f_none).any()


def test_from_window_without_speed_means_unknown():
    w = {"fs": 100, "accel_g": [[0, 0, 1]] * 200, "gyro_dps": [[0, 0, 0]] * 200}
    assert F.from_window(w)[0][F.NAMES.index("speed_known")] == 0


def test_vboard_windows_have_labels_and_hide_speed_on_some():
    acc, gyr, meta = V.generate(60, seed=3)
    assert acc.shape == (60, 200, 3) and gyr.shape == (60, 200, 3)
    assert np.isfinite(acc).all()
    assert set(meta["label"]) - set(V.MIX) - {"minor_crash", "moderate_crash", "severe_crash", "rollover"} == set()
    assert np.isnan(meta["speed_before_kmh"]).any() and (~np.isnan(meta["speed_before_kmh"])).any()


def test_parked_tipover_is_labelled_not_a_crash():
    w = V.make_window("parked_tipover", np.random.default_rng(1))
    assert w["label"] == "parked_tipover" and w["severity_score"] == 0


def test_fusion_needs_imu_plus_one_more():
    assert fuse(0.9, 0.95)["confirmed"]
    assert not fuse(0.9, 0.2)["confirmed"]
    assert fuse(0.9, 0.2, mic_db=120)["signals"] == ["imu", "mic"]
    assert fuse(0.9, None, baro_jump_hpa=3.0)["confirmed"]
    one = fuse(0.9, None)
    assert not one["confirmed"] and "no second sensor" in one["verdict"]
    assert not fuse(0.1, 0.95)["confirmed"]


def test_scorer_returns_fusion_even_on_baseline():
    s = Scorer(load=False)
    w = {"fs": 100, "accel_g": [[0, 0, 1]] * 200, "gyro_dps": [[0, 0, 0]] * 200, "mic_db": 70.0}
    r = s.score(w)
    assert r["model"] == "baseline" and r["fusion"]["available"] == ["imu", "mic"]
    assert r["anomaly"] is None and not r["fusion"]["confirmed"]
