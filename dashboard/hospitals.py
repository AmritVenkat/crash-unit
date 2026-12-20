"""Static hospital list (data/hospitals.csv) and nearest-hospital search."""
from __future__ import annotations

import csv
import math
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Hospital:
    osm_id: str
    name: str
    lat: float
    lon: float
    emergency: str
    trauma_capable: str
    trauma_hint: str
    source: str
    retrieved_on: str

    @property
    def trauma_label(self) -> str:
        """Only a hospital someone has confirmed by hand (trauma_capable = yes in the CSV) is called a trauma centre.
        OpenStreetMap tags and name hints are never treated as proof."""
        if self.trauma_capable == "yes":
            return "TRAUMA: VERIFIED"
        if self.trauma_hint == "likely":
            return "TRAUMA: UNVERIFIED (name hint only)"
        return "TRAUMA: UNVERIFIED"

    def to_dict(self) -> dict:
        return asdict(self) | {"trauma_label": self.trauma_label}


def haversine_km(lat1, lon1, lat2, lon2) -> float:
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def load_hospitals(path) -> list[Hospital]:
    with open(path, newline="", encoding="utf-8") as f:
        return [Hospital(r["osm_id"], r["name"], float(r["lat"]), float(r["lon"]), r["emergency"],
                         r["trauma_capable"], r["trauma_hint"], r["source"], r["retrieved_on"])
                for r in csv.DictReader(f)]


def nearest(lat, lon, hospitals, predicate=None):
    """Returns (hospital, straight-line km) or (None, None)."""
    best, best_d = None, None
    for h in hospitals:
        if predicate and not predicate(h):
            continue
        d = haversine_km(lat, lon, h.lat, h.lon)
        if best_d is None or d < best_d:
            best, best_d = h, d
    return best, best_d
