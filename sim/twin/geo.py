"""Cities, a road-like street grid per city, fake hospitals, and movement along polylines.

ASSUMPTION / SIMULATED: the street grids are generated, not real roads; hospitals and ambulance
stations are FAKE demo points inside each city's box.
"""
from __future__ import annotations

import math

import numpy as np

# Boxes drawn on land in each city (lat0, lat1, lon0, lon1); altitude in metres; traffic = speed factor.
CITIES = {
    "Chennai":   {"code": "CHE", "box": (12.95, 13.13, 80.17, 80.27), "alt_m": 7,   "traffic": 0.85, "plate": "TN"},
    "Bengaluru": {"code": "BLR", "box": (12.88, 13.05, 77.52, 77.68), "alt_m": 920, "traffic": 0.70, "plate": "KA"},
    "Hyderabad": {"code": "HYD", "box": (17.34, 17.49, 78.39, 78.55), "alt_m": 540, "traffic": 0.80, "plate": "TS"},
    "Mumbai":    {"code": "BOM", "box": (19.02, 19.20, 72.84, 72.92), "alt_m": 14,  "traffic": 0.65, "plate": "MH"},
    "Delhi":     {"code": "DEL", "box": (28.53, 28.70, 77.12, 77.28), "alt_m": 216, "traffic": 0.75, "plate": "DL"},
}
STEP_DEG = 0.011        # street spacing, about 1.2 km


def haversine_km(lat1, lon1, lat2, lon2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(min(1.0, a)))


def bearing_deg(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    x = math.sin(dl) * math.cos(p2)
    y = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(x, y)) + 360) % 360


class Grid:
    """Street grid with slightly jittered junctions, so paths look like city roads."""

    def __init__(self, city: str, rng: np.random.Generator):
        c = CITIES[city]
        lat0, lat1, lon0, lon1 = c["box"]
        self.city = city
        self.rows = int((lat1 - lat0) / STEP_DEG) + 1
        self.cols = int((lon1 - lon0) / STEP_DEG) + 1
        jit = rng.uniform(-0.0018, 0.0018, (self.rows, self.cols, 2))
        ii, jj = np.meshgrid(np.arange(self.rows), np.arange(self.cols), indexing="ij")
        self.lat = lat0 + ii * STEP_DEG + jit[..., 0]
        self.lon = lon0 + jj * STEP_DEG + jit[..., 1]

    def node(self, i, j):
        return float(self.lat[i, j]), float(self.lon[i, j])

    def random_node(self, rng):
        return int(rng.integers(0, self.rows)), int(rng.integers(0, self.cols))

    def nearest_node(self, lat, lon):
        d = (self.lat - lat) ** 2 + (self.lon - lon) ** 2
        i, j = np.unravel_index(int(np.argmin(d)), d.shape)
        return int(i), int(j)

    def path(self, a, b, rng=None):
        """Road-like staircase path between junctions a and b: [(lat, lon), ...]."""
        (i, j), (ti, tj) = a, b
        pts = [self.node(i, j)]
        while (i, j) != (ti, tj):
            move_row = (i != ti) and (j == tj or (rng.random() < 0.5 if rng is not None else abs(ti - i) >= abs(tj - j)))
            if move_row:
                i += 1 if ti > i else -1
            else:
                j += 1 if tj > j else -1
            pts.append(self.node(i, j))
        return pts

    def manhattan_km(self, a, b):
        return (abs(a[0] - b[0]) + abs(a[1] - b[1])) * STEP_DEG * 111.0 * 0.98


class Mover:
    """Position along a polyline at a given speed."""

    def __init__(self, pts):
        self.set_path(pts)

    def set_path(self, pts):
        self.pts = [tuple(p) for p in pts] if pts else []
        self.cum = [0.0]
        for k in range(1, len(self.pts)):
            self.cum.append(self.cum[-1] + haversine_km(*self.pts[k - 1], *self.pts[k]))
        self.s = 0.0
        self.heading = self.heading if hasattr(self, "heading") else 0.0
        if len(self.pts) >= 2:
            self.heading = bearing_deg(*self.pts[0], *self.pts[1])

    @property
    def length_km(self):
        return self.cum[-1] if self.cum else 0.0

    @property
    def remaining_km(self):
        return max(0.0, self.length_km - self.s)

    @property
    def done(self):
        return self.s >= self.length_km - 1e-9

    def advance(self, km):
        self.s = min(self.length_km, self.s + km)
        return self.done

    def position(self):
        if not self.pts:
            return None
        if len(self.pts) == 1:
            return self.pts[0]
        k = 1
        while k < len(self.cum) - 1 and self.cum[k] < self.s:
            k += 1
        seg = self.cum[k] - self.cum[k - 1]
        f = 0.0 if seg <= 0 else (self.s - self.cum[k - 1]) / seg
        (a1, o1), (a2, o2) = self.pts[k - 1], self.pts[k]
        if seg > 0:
            self.heading = bearing_deg(a1, o1, a2, o2)
        return a1 + (a2 - a1) * f, o1 + (o2 - o1) * f


HOSPITAL_NAMES = ["City General Hospital", "Trauma & Emergency Centre", "Lakeview Multispeciality",
                  "St. Demo Medical College", "Riverside Community Hospital"]


def fake_hospitals(city: str, grid: Grid, rng) -> list[dict]:
    """5 FAKE hospitals per city. Two have trauma capability."""
    out = []
    for k, name in enumerate(HOSPITAL_NAMES):
        i, j = grid.random_node(rng)
        lat, lon = grid.node(i, j)
        total = int(rng.integers(20, 70))
        out.append({"id": f"{CITIES[city]['code']}-H{k + 1}", "name": f"{name}, {city} (FAKE)", "city": city,
                    "lat": round(lat, 6), "lon": round(lon, 6), "node": (i, j),
                    "trauma": k in (1, 3), "trauma_level": "LEVEL_1" if k in (1, 3) else "GENERAL_ER",
                    "trauma_label": "TRAUMA: SIMULATED" if k in (1, 3) else "GENERAL (SIMULATED)", "beds_total": total, "beds_free": int(rng.integers(2, max(3, total // 4))),
                    "source": "SIMULATED"})
    return out
