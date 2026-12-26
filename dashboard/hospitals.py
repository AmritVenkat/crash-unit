"""Static hospital list (data/hospitals.csv), trauma levels and nearest-hospital search.

trauma_level is LEVEL_1, GENERAL_ER or UNVERIFIED. India has no public register to read it from, so it comes from
  1. an optional trauma_level column in the CSV (set by hand), or
  2. data/trauma_levels_demo.csv: a few Chennai hospitals tagged FOR THE DEMO, on unless CS_TRAUMA_DEMO=0.
Demo tags are assumptions. They are always labelled "DEMO TAG", never "verified".
"""
from __future__ import annotations

import csv
import math
from dataclasses import asdict, dataclass, replace

LEVELS = ("LEVEL_1", "GENERAL_ER", "UNVERIFIED")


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
    trauma_level: str = "UNVERIFIED"
    trauma_level_source: str = ""        # "csv" (set by hand) or "demo"

    @property
    def tier(self) -> str:
        """Level used for routing: trauma_level if set, else what the older columns say."""
        if self.trauma_level != "UNVERIFIED":
            return self.trauma_level
        if self.trauma_capable == "yes":
            return "LEVEL_1"
        return "GENERAL_ER" if self.emergency == "yes" else "UNVERIFIED"

    @property
    def trauma_label(self) -> str:
        """Only a hospital someone has confirmed by hand (trauma_capable = yes in the CSV) is called a trauma centre.
        OpenStreetMap tags and name hints are never treated as proof."""
        if self.trauma_capable == "yes":
            return "TRAUMA: VERIFIED"
        if self.trauma_level != "UNVERIFIED":
            name = "LEVEL 1" if self.trauma_level == "LEVEL_1" else "GENERAL ER"
            return f"{name} (DEMO TAG, unverified)" if self.trauma_level_source == "demo" else f"{name} (set by operator)"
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
        out = []
        for r in csv.DictReader(f):
            level = _level(r.get("trauma_level"), r["name"])
            out.append(Hospital(r["osm_id"], r["name"], float(r["lat"]), float(r["lon"]), r["emergency"],
                                r["trauma_capable"], r["trauma_hint"], r["source"], r["retrieved_on"],
                                level, "csv" if level != "UNVERIFIED" else ""))
        return out


def _level(value: str | None, name: str) -> str:
    level = (value or "UNVERIFIED").strip().upper()
    if level not in LEVELS:
        raise ValueError(f"trauma_level {value!r} for {name}: use one of {', '.join(LEVELS)}")
    return level


def apply_demo_levels(hospitals, path) -> list[Hospital]:
    """Add the demo tags by OSM id. A level set by hand in the main CSV wins."""
    with open(path, newline="", encoding="utf-8") as f:
        tags = {r["osm_id"]: _level(r["trauma_level"], r["name"]) for r in csv.DictReader(f)}
    return [replace(h, trauma_level=tags[h.osm_id], trauma_level_source="demo")
            if h.osm_id in tags and h.trauma_level == "UNVERIFIED" else h for h in hospitals]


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
