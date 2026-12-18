"""Generate shared Python/C++ test vectors (SIMULATED traces).

Run:  python tests/gen_vectors.py
Writes tests/vectors/<name>.csv (sensor rows), <name>.expected (Python detector events)
and index.txt. The C++ Unity test (firmware/test/test_vectors) replays the CSVs through
the firmware detector and checks it produces the same events.
The CSV is read back before the Python run, so both sides see identical numbers.
"""
from __future__ import annotations

import math
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "sim"), str(ROOT)]

from crashsense.detector import Detector, Sample, run_trace  # noqa: E402
from crashsense.flags import flags_to_bits  # noqa: E402
from crashsense.payload import build_payload  # noqa: E402
from crashsense.sms import encode_sms  # noqa: E402
from synth import crash, hard_brake, pothole, unit_drop  # noqa: E402

OUT = ROOT / "tests" / "vectors"
COLS = "t,ax,ay,az,gx,gy,gz,hax,hay,haz,speed,lat,lon,fix_age,ext_power,btn"
BTN = {None: 0, "cancel": 1, "sos": 2}
DEVICE_ID = "CU-0001"
EPOCH0 = 1797000000  # fixed fake GPS epoch at t = 0 (2026-12-11 UTC)


def _pre_t(profile, trace):
    ev = run_trace(Detector(profile), trace)
    return next(e.t for e in ev if e.kind == "PRE_ALERT")


def scenarios():
    yield "car_red", "car", crash("car", 40, 25, seed=1), []
    tr = crash("car", 40, 25, seed=1)
    yield "car_cancel", "car", tr, [(_pre_t("car", tr) + 5.0, "cancel")]
    yield "car_sos_in_window", "car", tr, [(_pre_t("car", tr) + 2.0, "sos")]
    yield "car_late_cancel", "car", tr, [(_pre_t("car", tr) + 16.0, "cancel")]
    yield "car_rollover", "car", crash("car", 12, 6, rollover=True, seed=4), []
    yield "car_multi", "car", crash("car", 25, 15, seed=5, second_impact_after_s=1.5), []
    yield "car_clip", "car", crash("car", 60, 45, seed=6), []
    yield "car_nofix", "car", crash("car", 40, 25, seed=1, gps_fix=False), []
    yield "car_powercut", "car", crash("car", 40, 25, seed=1, power_cut_after_s=0.5), []
    yield "car_side_R", "car", crash("car", 20, 12, direction="R", seed=7), []
    yield "tw_fall", "two_wheeler", crash("two_wheeler", 25, 12, fall=True, seed=1), []
    yield "tw_nofall", "two_wheeler", crash("two_wheeler", 20, 10, fall=False, seed=2), []
    yield "tw_slide", "two_wheeler", crash("two_wheeler", 4, 2.5, fall=True, seed=3), []
    yield "truck_yellow", "truck", crash("truck", 20, 9, seed=1), []
    yield "truck_rollover", "truck", crash("truck", 10, 5, rollover=True, seed=4), []
    yield "car_pothole_deep", "car", pothole("car", seed=0, deep=True), []
    yield "tw_pothole_deep", "two_wheeler", pothole("two_wheeler", seed=1, deep=True), []
    yield "tw_unit_drop", "two_wheeler", unit_drop("two_wheeler", seed=0), []
    yield "car_idle_sos", "car", hard_brake("car", seed=0), [(20.0, "sos")]


def _fmt(v):
    if v is None:
        return "nan"
    if isinstance(v, bool):
        return "1" if v else "0"
    return repr(float(v))


def write_csv(path, samples, buttons):
    pend = sorted(buttons)
    with open(path, "w", newline="\n") as f:
        f.write(COLS + "\n")
        for s in samples:
            b = 0
            if pend and pend[0][0] <= s.t + 1e-9:
                b = BTN[pend.pop(0)[1]]
            f.write(",".join(_fmt(x) for x in (s.t, s.ax, s.ay, s.az, s.gx, s.gy, s.gz, s.hax, s.hay, s.haz,
                                               s.speed_kmh, s.lat, s.lon, s.fix_age_s, s.ext_power)) + f",{b}\n")


def read_csv(path):
    samples, buttons = [], []
    with open(path) as f:
        next(f)
        for line in f:
            v = line.strip().split(",")
            x = [float(a) for a in v[:15]]
            opt = lambda k: None if math.isnan(x[k]) else x[k]  # noqa: E731
            samples.append(Sample(x[0], *x[1:10], opt(10), opt(11), opt(12), x[13], x[14] != 0.0))
            if v[15] != "0":
                buttons.append((x[0], {"1": "cancel", "2": "sos"}[v[15]]))
    return samples, buttons


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    index = []
    for name, profile, trace, buttons in scenarios():
        csv = OUT / f"{name}.csv"
        write_csv(csv, trace.samples, buttons)
        samples, btns = read_csv(csv)
        ev = run_trace(Detector(profile), samples, buttons=btns)
        with open(OUT / f"{name}.expected", "w", newline="\n") as f:
            f.write("kind,t,severity,impacts,direction,dv,peak,flags,prebuffer_len\n")
            for e in ev:
                d = e.data
                if e.kind == "ALERT":
                    f.write(f"ALERT,{e.t!r},{e.severity},{d['impacts']},{d['direction']},{d['delta_v_kmh']!r},"
                            f"{d['peak_g']!r},{flags_to_bits(d['flags'])},{len(d['prebuffer'])}\n")
                else:
                    f.write(f"{e.kind},{e.t!r},{e.severity},0,-,0,0,0,0\n")
        sms = [encode_sms(build_payload(e, DEVICE_ID, EPOCH0 + int(e.t))) for e in ev if e.kind == "ALERT"]
        (OUT / f"{name}.sms").write_text("".join(x + "\n" for x in sms), newline="\n")
        index.append(f"{name} {profile}")
        print(f"{name:20s} {profile:12s} {[e.kind + ':' + e.severity for e in ev]}")
    (OUT / "index.txt").write_text("\n".join(index) + "\n")


if __name__ == "__main__":
    main()
