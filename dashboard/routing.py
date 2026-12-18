"""Route estimate: ambulance base -> crash -> hospital.

Uses the public OSRM demo server (router.project-osrm.org). Its usage policy allows light
use only, with no guarantees. A real deployment must self-host OSRM: the crash location is
sent to the routing server. Falls back to straight lines after a 3 s timeout or any error.
Always labelled "estimate, dispatcher decides".
"""
from __future__ import annotations

import json
import urllib.request

from .hospitals import haversine_km

OSRM_URL = "https://router.project-osrm.org/route/v1/driving/"
LABEL = "estimate, dispatcher decides"
TIMEOUT_S = 3.0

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
        return straight_line(points)
