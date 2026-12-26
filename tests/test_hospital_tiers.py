"""Trauma-level routing: RED goes to a Level 1 centre by road ETA, YELLOW to the nearest emergency-capable hospital."""
import pytest

from dashboard import routing
from dashboard.app import DEFAULT_CSV, DEMO_LEVELS_CSV
from dashboard.hospitals import Hospital, apply_demo_levels, load_hospitals
from dashboard.rules import RED_MAX_ETA_MIN, recommend

CRASH = (13.0000, 80.2000)


def hosp(name, dlat, level="UNVERIFIED", **over):
    d = {"emergency": "unknown", "trauma_capable": "unverified", "trauma_hint": ""} | over
    return Hospital(name, name, CRASH[0] + dlat, CRASH[1], source="test", retrieved_on="-", trauma_level=level,
                    trauma_level_source="csv" if level != "UNVERIFIED" else "", **d)


CLINIC, ER = hosp("Clinic", 0.005), hosp("ER", 0.02, "GENERAL_ER")
L1_NEAR, L1_FAR = hosp("L1 near", 0.05, "LEVEL_1"), hosp("L1 far", 0.08, "LEVEL_1")
ALL = [CLINIC, ER, L1_NEAR, L1_FAR]


def rec(sev, hospitals=ALL, eta=None, **over):
    return recommend({"severity": sev, "vehicle_type": "car", "lat": CRASH[0], "lon": CRASH[1], **over}, hospitals, eta)


def road(minutes):
    """Fake OSRM: minutes by hospital latitude."""
    return lambda origin, dests: {"minutes": [minutes[round(d[0] - CRASH[0], 3)] for d in dests], "source": "osrm"}


def test_red_skips_closer_lower_tiers():
    assert rec("RED")["hospital"]["name"] == "L1 near"


def test_red_ranks_level_1_by_road_eta_not_distance():
    h = rec("RED", eta=road({0.05: 40.0, 0.08: 15.0}))["hospital"]
    assert (h["name"], h["eta_min"], h["eta_source"]) == ("L1 far", 15.0, "osrm")


def test_red_ignores_unreachable_level_1():
    assert rec("RED", eta=road({0.05: None, 0.08: 15.0}))["hospital"]["name"] == "L1 far"


def test_red_falls_back_to_nearest_when_level_1_is_too_far():
    r = rec("RED", eta=road({0.05: RED_MAX_ETA_MIN + 1, 0.08: 90.0}))
    assert r["hospital"]["name"] == "Clinic" and r["hospital"]["eta_min"] is None
    assert any("nearest hospital shown" in n for n in r["notes"])


def test_red_uses_a_distance_limit_without_road_eta():
    assert rec("RED", [CLINIC, hosp("L1 60 km", 0.54, "LEVEL_1")])["hospital"]["name"] == "Clinic"


def test_yellow_takes_nearest_er_or_level_1_but_never_an_untagged_clinic():
    assert rec("YELLOW")["hospital"]["name"] == "ER"
    assert rec("YELLOW", [CLINIC, L1_NEAR])["hospital"]["name"] == "L1 near"


def test_green_stays_advisory():
    assert rec("GREEN")["hospital"] is None


def test_demo_tags_match_the_osm_snapshot_and_are_labelled():
    plain = load_hospitals(DEFAULT_CSV)
    assert all(h.trauma_level == "UNVERIFIED" for h in plain)
    tagged = [h for h in apply_demo_levels(plain, DEMO_LEVELS_CSV) if h.trauma_level != "UNVERIFIED"]
    assert len(tagged) == 6 and sum(h.trauma_level == "LEVEL_1" for h in tagged) == 4
    assert all("DEMO TAG" in h.trauma_label and "VERIFIED" not in h.trauma_label for h in tagged)
    r = recommend({"severity": "RED", "vehicle_type": "car", "lat": 13.075, "lon": 80.27}, tagged)
    assert r["hospital"]["name"] == "Rajiv Gandhi Government General Hospital"
    assert any("demo tag" in n for n in r["notes"])


def test_bad_level_is_refused(tmp_path):
    p = tmp_path / "t.csv"
    p.write_text("osm_id,name,trauma_level\nway/1,X,LEVEL_9\n")
    with pytest.raises(ValueError, match="LEVEL_9"):
        apply_demo_levels([], p)


def test_eta_from_asks_osrm_once_for_all_hospitals():
    urls = []

    def fetch(url, timeout):
        urls.append(url)
        return {"code": "Ok", "durations": [[600.0, None, 120.0]]}

    r = routing.eta_minutes_from(CRASH, [(13.1, 80.1), (13.2, 80.1), (13.3, 80.1)], fetch)
    assert r == {"minutes": [10.0, None, 2.0], "source": "osrm"}
    assert len(urls) == 1 and "sources=0&destinations=1;2;3" in urls[0]
