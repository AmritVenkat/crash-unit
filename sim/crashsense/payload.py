"""JSON alert payload, loosely modelled on the eCall Minimum Set of Data (EN 15722).

It is NOT an MSD encoder (no ASN.1 PER, no VIN). We borrow the idea: a small fixed set
of fields a dispatcher needs first - when, where, what vehicle, how bad, how triggered.
"""
from __future__ import annotations

import datetime as _dt
import zlib

PAYLOAD_VERSION = 1


def event_id(device_id: str, epoch_s: int, boot: int | None = None, seq: int | None = None) -> str:
    """8 hex chars, same on device and server: crc32("<device_id>:<epoch_s>").

    With boot and seq (firmware >= 0.4): crc32("<device_id>:<epoch_s>:b<boot>:s<seq>"), unique even when the
    clock is only seconds since power-on. Mirrors cs::makeEventIdEx."""
    key = f"{device_id}:{int(epoch_s)}" if boot is None else f"{device_id}:{int(epoch_s)}:b{int(boot)}:s{int(seq or 0)}"
    return f"{zlib.crc32(key.encode()):08x}"


def round_half_up(x: float) -> int:
    """Same rounding as the firmware (floor(x + 0.5))."""
    import math
    return int(math.floor(x + 0.5))


def build_payload(alert, device_id: str, epoch_s: int, boot: int | None = None, seq: int | None = None) -> dict:
    d = alert.data
    ts = _dt.datetime.fromtimestamp(int(epoch_s), _dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "v": PAYLOAD_VERSION,
        "event_id": event_id(device_id, epoch_s, boot, seq),
        "device_id": device_id,
        "ts_utc": ts,
        "epoch": int(epoch_s),
        "trigger": d["trigger"],
        "vehicle_type": d["profile"],
        "lat": None if d["lat"] is None else round(d["lat"], 6),
        "lon": None if d["lon"] is None else round(d["lon"], 6),
        "fix_age_s": None if d["fix_age_s"] is None else round(d["fix_age_s"], 1),
        "gps_fix": d["lat"] is not None and "no_fix" not in d["flags"],
        "severity": d["severity"],
        "severity_note": "heuristic; not validated for two-wheelers",
        "delta_v_kmh": round(d["delta_v_kmh"], 1),
        "peak_g": round(d["peak_g"], 1),
        "direction": d["direction"],
        "impacts": d["impacts"],
        "rollover": d["rollover"],
        "flags": list(d["flags"]),
        "speed_before_kmh": d.get("speed_before_kmh"),
        "channel": "http",
    }
