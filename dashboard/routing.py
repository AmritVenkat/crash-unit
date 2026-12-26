"""Route estimate: ambulance base -> crash -> hospital.

Uses the public OSRM demo server (router.project-osrm.org). Its usage policy allows light
use only, with no guarantees. A real deployment must self-host OSRM: the crash location is
sent to the routing server. Falls back to straight lines after a 3 s timeout or any error.
Always labelled "estimate, dispatcher decides".
"""
from __future__ import annotations

import json
import time
import urllib.request

from .hospitals import haversine_km

OSRM_URL = "https://router.project-osrm.org/route/v1/driving/"
OSRM_TABLE_URL = "https://router.project-osrm.org/table/v1/driving/"
FALLBACK_KMH = 30.0        # ASSUMPTION: straight-line km at 30 km/h when no road ETA is available
LABEL = "estimate, dispatcher decides"
TIMEOUT_S = 3.0
BREAKER_S = 60.0          # after a failure, skip OSRM for this long: offline demos never wait on the network
_down_until = 0.0


def _osrm_up() -> bool:
    return time.monotonic() >= _down_until


def _osrm_failed() -> None:
    global _down_until
    _down_until = time.monotonic() + BREAKER_S

# ASSUMPTION: demo ambulance bases at town centres. NOT real 108 ambulance locations.
AMBULANCE_BASES = [
    {"name": "Demo base - Sriperumbudur", "lat": 12.9675, "lon": 79.9419},
    {"name": "Demo base - Kanchipuram", "lat": 12.8342, "lon": 79.7036},
    {"name": "Demo base - Vellore", "lat": 12.9165, "lon": 79.1325},
    {"name": "Demo base - Poonamallee", "lat": 13.0473, "lon": 80.0945},
    {"name": "Demo base - Arakkonam", "lat": 13.0843, "lon": 79.6706},
]


def nearest_base(lat, lon) -> dict:
    return min(AMBULANCE_BASES, key=lambda b: haversine_km(lat, lon, b["lat"], b["lon"]))


def _http_get_json(url, timeout):
    req = urllib.request.Request(url, headers={"User-Agent": "crash-unit-demo/0.1"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def straight_line(points) -> dict:
    dist = sum(haversine_km(*points[i], *points[i + 1]) for i in range(len(points) - 1))
    return {"coords": [list(p) for p in points], "source": "straight_line", "distance_km": round(dist, 1),
            "duration_min": None, "label": LABEL}


def route(points, fetch=_http_get_json) -> dict:
    """points: [(lat, lon), ...]. Returns coords as [[lat, lon], ...]."""
    if fetch is _http_get_json and not _osrm_up():
        return straight_line(points)
    try:
        coords = ";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in points)
        data = fetch(f"{OSRM_URL}{coords}?overview=full&geometries=geojson", TIMEOUT_S)
        if data.get("code") != "Ok" or not data.get("routes"):
            raise ValueError(data.get("code"))
        r = data["routes"][0]
        return {"coords": [[c[1], c[0]] for c in r["geometry"]["coordinates"]], "source": "osrm",
                "distance_km": round(r["distance"] / 1000.0, 1), "duration_min": round(r["duration"] / 60.0, 1),
                "label": LABEL}
    except Exception:  # noqa: BLE001 - any failure -> straight line, never block the dispatcher
        if fetch is _http_get_json:
            _osrm_failed()
        return straight_line(points)


def straight_eta(origins, dest) -> dict:
    mins = [round(haversine_km(*o, *dest) / FALLBACK_KMH * 60, 1) for o in origins]
    return {"minutes": mins, "source": "straight_line"}


def straight_eta_from(origin, dests) -> dict:
    return straight_eta(dests, origin)      # a straight line has the same length both ways


def eta_minutes_from(origin, dests, fetch=_http_get_json) -> dict:
    """Road driving time from origin to each destination (crash to hospitals), in ONE OSRM table request."""
    return _table([origin], dests, fetch, lambda: straight_eta_from(origin, dests))


def eta_minutes(origins, dest, fetch=_http_get_json) -> dict:
    """Road driving time from each origin to dest, in ONE OSRM table request; straight-line fallback on any error."""
    return _table(origins, [dest], fetch, lambda: straight_eta(origins, dest))


def _table(origins, dests, fetch, fallback) -> dict:
    if not origins or not dests:
        return {"minutes": [], "source": "none"}
    if fetch is _http_get_json and not _osrm_up():
        return fallback()
    try:
        pts = list(origins) + list(dests)
        coords = ";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in pts)
        src = ";".join(str(i) for i in range(len(origins)))
        dst = ";".join(str(len(origins) + i) for i in range(len(dests)))
        data = fetch(f"{OSRM_TABLE_URL}{coords}?sources={src}&destinations={dst}&annotations=duration",
                     TIMEOUT_S)
        if data.get("code") != "Ok":
            raise ValueError(data.get("code"))
        mins = [None if s is None else round(s / 60.0, 1) for row in data["durations"] for s in row]
        if all(m is None for m in mins):
            raise ValueError("no route")
        return {"minutes": mins, "source": "osrm"}
    except Exception:  # noqa: BLE001 - never block the dispatcher
        if fetch is _http_get_json:
            _osrm_failed()
        return fallback()
