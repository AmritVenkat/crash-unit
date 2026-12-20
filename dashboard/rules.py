"""Dispatch recommendation rules. Advice for a human dispatcher, who decides.

RED    -> nearest trauma-capable centre (verified first, then name-hint 'likely', labelled unverified)
YELLOW -> nearest hospital tagged emergency=yes (within 30 km), else nearest hospital, labelled
GREEN  -> advisory only (no automatic dispatch suggestion; call back to verify)
two_wheeler -> ALS ambulance;  car/truck rollover -> extrication + fire/cargo rescue
"""
from __future__ import annotations

from .hospitals import nearest

YELLOW_EMERGENCY_MAX_KM = 30.0  # ASSUMPTION


def _hosp(h, d):
    if h is None:
        return None
    out = h.to_dict()
    out["straight_km"] = round(d, 1)
    return out


def recommend(inc: dict, hospitals) -> dict:
    notes, resources = [], []
    sev, veh = inc.get("severity"), inc.get("vehicle_type")
    flags = inc.get("flags") or []
    if veh == "two_wheeler":
        resources.append("ALS")
    if veh in ("car", "truck") and (inc.get("rollover") or "rollover" in flags):
        resources += ["EXTRICATION", "FIRE/CARGO RESCUE"]
    if "power_cut" in flags:
        notes.append("vehicle 12 V lost: unit ran on backup battery (possible severe damage or fire risk)")
    if "manual_sos" in flags:
        notes.append("occupant pressed SOS")
    if "stale_fix" in flags:
        notes.append("GPS fix is old: location may be off")
    if "no_fix" in flags or "speed_unknown" in flags or inc.get("lat") is None:
        notes.append("GPS_FIX=false: no speed check was possible, so the speed gate failed open (higher false-alarm risk)")
    rec = {"hospital": None, "advisory_only": False, "resources": resources, "notes": notes}

    lat, lon = inc.get("lat"), inc.get("lon")
    if lat is None or lon is None:
        notes.append("location unknown - call back to get location")
        rec["advisory_only"] = sev == "GREEN"
        return rec
    if sev == "GREEN":
        rec["advisory_only"] = True
        notes.append("advisory only: low estimated severity - call back to verify")
        return rec
    if sev == "RED":
        h, d = nearest(lat, lon, hospitals, lambda x: x.trauma_capable == "yes")
        if h is None:
            h, d = nearest(lat, lon, hospitals, lambda x: x.trauma_hint == "likely")
            if h is not None:
                notes.append("trauma capability unverified (name-based hint from static data)")
        if h is None:
            h, d = nearest(lat, lon, hospitals)
            notes.append("no trauma centre in static data: nearest hospital shown")
    else:  # YELLOW
        h, d = nearest(lat, lon, hospitals, lambda x: x.emergency == "yes")
        if h is None or d > YELLOW_EMERGENCY_MAX_KM:
            h, d = nearest(lat, lon, hospitals)
            notes.append("emergency status unknown (not tagged in static data)")
    rec["hospital"] = _hosp(h, d)
    return rec
