"""The C++ constants in firmware/include/cs_config.h must equal the Python ones."""
import pathlib
import re

from crashsense import config, filters, severity
from crashsense.flags import FLAG_BITS

HDR = (pathlib.Path(__file__).resolve().parents[1] / "firmware" / "include" / "cs_config.h").read_text()


def test_scalar_constants_match():
    consts = dict(re.findall(r"constexpr double (\w+) = ([\d.]+);", HDR))
    assert len(consts) >= 30
    for name, val in consts.items():
        py = next(getattr(m, name) for m in (config, filters, severity) if hasattr(m, name))
        assert float(val) == py, name


def test_profiles_match():
    rows = re.findall(r'\{"(\w+)", ([\d.]+), ([\d.]+), ([\d.]+), (true|false), ([\d.]+)\}', HDR)
    assert len(rows) == len(config.PROFILES)
    for name, ig, dur, roll, fall, dv in rows:
        p = config.PROFILES[name]
        assert (p.impact_g, p.min_duration_ms, p.rollover_deg, p.needs_fall, p.min_dv_kmh) == (
            float(ig), float(dur), float(roll), fall == "true", float(dv)), name


def test_flag_bits_match():
    bits = {k.lower(): 1 << int(v) for k, v in re.findall(r"F_(\w+) = 1u << (\d+)", HDR)}
    assert bits == FLAG_BITS
