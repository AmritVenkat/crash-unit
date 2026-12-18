"""Compact single-SMS alert (<= 160 GSM-7 characters). firmware/src/cs_comms.cpp mirrors encode.

Format (fields separated by ';'):
  CS1;<event_id>;<G|Y|R>;<W|C|T>;<lat>,<lon>|NOFIX;<epoch>;dv<int>;pg<int>;<dir>;n<int>;f<hex>;a<int>|a-;<CRC>
  W/C/T = two-wheeler / car / truck. lat, lon with 5 decimals (~1 m).
  f = flag bits (crashsense.flags). a = GPS fix age in s. CRC = CRC-16/CCITT-FALSE
  (poly 0x1021, init 0xFFFF) over every character before it, as 4 upper-case hex digits.
Example: CS1;1a2b3c4d;R;C;12.96000,79.94899;1797000015;dv39;pg25;F;n1;f8;a0;9F3C
"""
from __future__ import annotations

from .flags import bits_to_flags, flags_to_bits
from .payload import round_half_up

GSM7 = set("@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?¡ABCDEFGHIJKLMNOPQRSTUVWXYZ"
           "ÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà")
SEV = {"GREEN": "G", "YELLOW": "Y", "RED": "R"}
VEH = {"two_wheeler": "W", "car": "C", "truck": "T"}
_SEV_R = {v: k for k, v in SEV.items()}
_VEH_R = {v: k for k, v in VEH.items()}


def crc16_ccitt(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else (crc << 1)
            crc &= 0xFFFF
    return crc


def encode_sms(p: dict) -> str:
    loc = "NOFIX" if p["lat"] is None else f"{p['lat']:.5f},{p['lon']:.5f}"
    age = "a-" if p.get("fix_age_s") is None else f"a{round_half_up(p['fix_age_s'])}"
    body = (f"CS1;{p['event_id']};{SEV[p['severity']]};{VEH[p['vehicle_type']]};{loc};{p['epoch']};"
            f"dv{round_half_up(p['delta_v_kmh'])};pg{round_half_up(p['peak_g'])};{p['direction']};"
            f"n{p['impacts']};f{flags_to_bits(p['flags']):x};{age};")
    return body + f"{crc16_ccitt(body.encode('ascii')):04X}"


def decode_sms(text: str) -> dict:
    text = text.strip()
    if not text.startswith("CS1;") or text.count(";") != 12:
        raise ValueError("not a CS1 alert SMS")
    body, crc = text[: text.rfind(";") + 1], text[text.rfind(";") + 1:]
    if f"{crc16_ccitt(body.encode('ascii')):04X}" != crc.upper():
        raise ValueError("SMS CRC mismatch (corrupted or edited)")
    f = body.split(";")[:-1]
    _, eid, sev, veh, loc, epoch, dv, pg, direction, n, flags, age = f
    if loc == "NOFIX":
        lat = lon = None
    else:
        lat_s, lon_s = loc.split(",")
        lat, lon = float(lat_s), float(lon_s)
    return {
        "event_id": eid,
        "severity": _SEV_R[sev],
        "vehicle_type": _VEH_R[veh],
        "lat": lat,
        "lon": lon,
        "epoch": int(epoch),
        "delta_v_kmh": int(dv[2:]),
        "peak_g": int(pg[2:]),
        "direction": direction,
        "impacts": int(n[1:]),
        "flags": bits_to_flags(int(flags[1:], 16)),
        "fix_age_s": None if age == "a-" else int(age[1:]),
        "channel": "sms",
    }
