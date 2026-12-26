"""The holdout tool, on SIMULATED traces written in each supported file format."""
import json

import pytest

from crashsense.eval_holdout import AXES, HIGH_G, evaluate, load, main, report, wilson
from synth import crash, pothole, speed_bump


def write_csv(path, trace, every=1, high_g=True, speed=True):
    cols = ["t_s", *AXES, *(HIGH_G if high_g else ()), *(["speed_kmh"] if speed else [])]
    lines = [",".join(cols)]
    for s in trace.samples[::every]:
        v = [s.t, s.ax, s.ay, s.az, s.gx, s.gy, s.gz] + ([s.hax, s.hay, s.haz] if high_g else [])
        lines.append(",".join(f"{x:.5f}" for x in v) + ("," + ("" if s.speed_kmh is None else str(s.speed_kmh)) if speed else ""))
    path.write_text("\n".join(lines))


def write_log(path, trace, encoding="utf-8"):
    lines = ["boot: unrelated text", "0.1,0.2,0.3,0.4,0.5,"]           # noise and a half line
    for s in trace.samples:
        sp = "" if s.speed_kmh is None else f"{s.speed_kmh:.1f}"
        lines.append(f"IMU,{int(s.t * 1000)},{s.ax:.3f},{s.ay:.3f},{s.az:.3f},{s.gx:.2f},{s.gy:.2f},{s.gz:.2f},{sp}")
    path.write_text("\n".join(lines), encoding=encoding)


def test_counts_and_report(tmp_path):
    write_csv(tmp_path / "crash__car__a.csv", crash("car", 40, 25))
    write_log(tmp_path / "fall__two_wheeler__b.log", crash("two_wheeler", 40, 25, fall=True), "utf-16")
    write_csv(tmp_path / "speed_breaker__car__c.csv", speed_bump("car"))
    write_log(tmp_path / "pothole__car__d.log", pothole("car"))
    write_csv(tmp_path / "pothole__car__really_a_crash.csv", crash("car", 40, 25))     # must count as a false alert
    write_csv(tmp_path / "crash__car__really_a_bump.csv", speed_bump("car"))           # must count as a miss
    (tmp_path / "holiday.csv").write_text("a,b\n1,2")
    r = evaluate(tmp_path)
    assert (r["tp"], r["fn"], r["fp"], r["tn"]) == (2, 1, 1, 2)
    assert r["precision"] == r["recall"] == pytest.approx(2 / 3) and r["false_positive_rate"] == pytest.approx(1 / 3)
    assert [s["file"] for s in r["skipped"]] == ["holiday.csv"]
    text = report(r)
    assert "pothole__car__really_a_crash.csv: false alert" in text and "really_a_bump.csv: missed" in text
    assert "holiday.csv" in text


def test_json_and_100_hz_are_resampled_to_200_hz(tmp_path):
    tr = crash("car", 40, 25)
    p = tmp_path / "crash__car__x.json"
    p.write_text(json.dumps({"samples": [dict(zip(("t_ms", *AXES), (s.t * 1000, s.ax, s.ay, s.az, s.gx, s.gy, s.gz)))
                                         for s in tr.samples[::2]]}))
    s = load(p)
    assert s[1].t - s[0].t == pytest.approx(0.005) and abs(len(s) - len(tr.samples)) <= 2
    assert s[0].hax == s[0].ax and s[0].speed_kmh is None          # no high-g sensor, no GPS
    assert evaluate(tmp_path)["tp"] == 1


@pytest.mark.parametrize("change, why", [
    (lambda ls: ls[:200], "long"),
    (lambda ls: ls[:1] + ls[1::10], "too slow"),
    (lambda ls: ls[:1000] + ls[1300:], "missing in the middle"),
    (lambda ls: ls[:50] + ["1,,,,,,"] + ls[50:], "row 50"),
])
def test_bad_recordings_are_refused_not_scored(tmp_path, change, why):
    p = tmp_path / "pothole__car__x.csv"
    write_csv(p, pothole("car"), high_g=False, speed=False)
    p.write_text("\n".join(change(p.read_text().splitlines())))
    r = evaluate(tmp_path)
    assert not r["runs"] and why in r["skipped"][0]["reason"]


def test_empty_folder_fails_with_a_hint(tmp_path, capsys):
    assert main(["--dir", str(tmp_path)]) == 1
    assert "hardware/README.md" in capsys.readouterr().out


def test_interval_is_wide_for_few_recordings():
    lo, hi = wilson(4, 4)
    assert lo < 0.55 and hi == 1.0
