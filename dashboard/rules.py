"""Dispatch recommendation rules. Advice for a human dispatcher, who decides.

RED    -> LEVEL_1 hospital reached first by road, if within 60 min; else name-hint 'likely'; else nearest (labelled)
YELLOW -> nearest LEVEL_1 or GENERAL_ER hospital (within 30 km), else nearest hospital, labelled
GREEN  -> advisory only (no automatic dispatch suggestion; call back to verify)
two_wheeler -> ALS ambulance;  car/truck rollover -> extrication + fire/cargo rescue
"""
from __future__ import annotations

from .hospitals import haversine_km, nearest
from .routing import straight_eta_from

YELLOW_EMERGENCY_MAX_KM = 30.0  # ASSUMPTION
RED_MAX_ETA_MIN = 60.0          # ASSUMPTION: do not pass closer hospitals for a Level 1 centre over an hour away
RED_MAX_KM = 50.0               # the same limit when no road ETA is available
RED_SHORTLIST = 5


def _hosp(h, d, rec):
    if h is None:
        return None
    out = h.to_dict()
    out["straight_km"] = round(d, 1)
    out.update(rec.pop("hospital_eta", {"eta_min": None, "eta_source": None}))
    return out


def _fastest_level_1(lat, lon, hospitals, eta, rec):
    """The Level 1 hospital reached first by road: the 5 nearest by straight line, ranked by one ETA request."""
    level_1 = sorted(((haversine_km(lat, lon, h.lat, h.lon), h) for h in hospitals if h.tier == "LEVEL_1"),
                     key=lambda x: x[0])[:RED_SHORTLIST]
    if not level_1:
        return None, None
    t = eta((lat, lon), [(h.lat, h.lon) for _, h in level_1])
    by_road = t["source"] == "osrm"
    ok = [(m, d, h) for m, (d, h) in zip(t["minutes"], level_1)
          if m is not None and (m <= RED_MAX_ETA_MIN if by_road else d <= RED_MAX_KM)]
    if not ok:
        return None, None
    m, d, h = min(ok, key=lambda x: x[0])
    rec["hospital_eta"] = {"eta_min": m, "eta_source": t["source"]}
    return h, d


def recommend(inc: dict, hospitals, eta=None) -> dict:
    """eta(origin, destinations) -> {"minutes", "source"}; straight-line estimate if not given."""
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
        h, d = _fastest_level_1(lat, lon, hospitals, eta or straight_eta_from, rec)
        if h is None:
            h, d = nearest(lat, lon, hospitals, lambda x: x.trauma_hint == "likely")
            if h is not None and d <= RED_MAX_KM:
                notes.append("no Level 1 hospital in reach; trauma capability unverified (name-based hint from static data)")
            else:
                h, d = nearest(lat, lon, hospitals)
                notes.append("no trauma centre in reach in static data: nearest hospital shown")
        elif h.trauma_level_source == "demo":
            notes.append("Level 1 is a demo tag, not verified: confirm trauma capability by phone")
    else:  # YELLOW
        h, d = nearest(lat, lon, hospitals, lambda x: x.tier in ("LEVEL_1", "GENERAL_ER"))
        if h is None or d > YELLOW_EMERGENCY_MAX_KM:
            h, d = nearest(lat, lon, hospitals)
            notes.append("emergency status unknown (not tagged in static data)")
    rec["hospital"] = _hosp(h, d, rec)
    return rec
