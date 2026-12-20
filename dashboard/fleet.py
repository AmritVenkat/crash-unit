"""Ambulance fleet: positions, movement along a route, and the timing constants for offers.

Each unit is either
  * "sim": SIMULATED. It drives along the OSRM route at the route's average speed x SIM_SPEEDUP; or
  * "gps": a crew phone opened /crew/<id> and is sending its real position. The server never moves it.
"""
from __future__ import annotations

import os

from . import routing
from .hospitals import haversine_km

SIM_SPEEDUP = float(os.environ.get("CS_SIM_SPEED", "10"))  # ASSUMPTION: demo speed-up, shown on the page
OFFER_TIMEOUT_S = 60       # crew must accept within this, else the next nearest unit is notified
SIM_ACCEPT_S = 3           # a simulated crew accepts after this long
SCENE_DWELL_S = 300        # simulated time on scene (divided by SIM_SPEEDUP)
HANDOVER_DWELL_S = 300     # simulated hand-over time at hospital (divided by SIM_SPEEDUP)
GEOFENCE_KM = 0.2          # a GPS unit this close to the crash / hospital counts as arrived
DEFAULT_SPEED_KMH = 40.0   # used when the route has no duration (straight-line fallback)
GPS_STALE_S = 60
ALS_INDEX = (0, 2)         # ASSUMPTION: Sriperumbudur and Vellore carry Advanced Life Support crews


def new_fleet() -> list[dict]:
    # ASSUMPTION: one demo ambulance per demo base, two of them ALS. NOT a real 108 fleet.
    return [{"id": f"AMB-{i + 1:02d}", "type": "ALS" if i in ALS_INDEX else "BLS", "base": b["name"], "base_lat": b["lat"], "base_lon": b["lon"],
             "lat": b["lat"], "lon": b["lon"], "status": "available", "incident": None, "source": "sim",
             "offer": None, "leg": None, "eta_min": None, "returning": False, "last_fix": None,
             "path": None, "_cum": None, "_travelled": 0.0, "_speed": DEFAULT_SPEED_KMH, "_dwell_until": None,
             "_fix_mono": None, "_declined_by": None}
            for i, b in enumerate(routing.AMBULANCE_BASES)]


def public(unit: dict, now: float | None = None, with_path: bool = True) -> dict:
    out = {k: v for k, v in unit.items() if not k.startswith("_") and (with_path or k != "path")}
    if unit["offer"] and now is not None:
        out["offer"] = {"incident": unit["offer"]["incident"],
                        "expires_in_s": max(0, round(unit["offer"]["expires"] - now))}
    if unit["source"] == "gps" and unit["_fix_mono"] is not None and now is not None:
        out["gps_age_s"] = round(now - unit["_fix_mono"])
    return out


def set_path(unit: dict, route: dict, leg: str) -> None:
    coords = route["coords"]
    cum = [0.0]
    for a, b in zip(coords, coords[1:]):
        cum.append(cum[-1] + haversine_km(a[0], a[1], b[0], b[1]))
    total = cum[-1]
    dur = route.get("duration_min")
    unit.update(path=coords, _cum=cum, _travelled=0.0, leg=leg,
                _speed=(total / (dur / 60.0)) if dur and total > 0 else DEFAULT_SPEED_KMH)
    unit["eta_min"] = round(total / unit["_speed"] * 60.0, 1) if total else 0.0


def clear_path(unit: dict) -> None:
    unit.update(path=None, _cum=None, _travelled=0.0, leg=None, eta_min=None)


def advance(unit: dict, dt_s: float) -> bool:
    """Move a SIMULATED unit along its path. Returns True on arrival."""
    if not unit["path"]:
        return False
    cum, path = unit["_cum"], unit["path"]
    unit["_travelled"] += unit["_speed"] * SIM_SPEEDUP * dt_s / 3600.0
    total = cum[-1]
    if unit["_travelled"] >= total:
        unit["lat"], unit["lon"] = path[-1]
        unit["eta_min"] = 0.0
        return True
    d = unit["_travelled"]
    i = max(k for k in range(len(cum)) if cum[k] <= d)
    seg = cum[i + 1] - cum[i] or 1e-9
    f = (d - cum[i]) / seg
    unit["lat"] = path[i][0] + (path[i + 1][0] - path[i][0]) * f
    unit["lon"] = path[i][1] + (path[i + 1][1] - path[i][1]) * f
    unit["eta_min"] = round((total - d) / unit["_speed"] * 60.0, 1)
    return False
