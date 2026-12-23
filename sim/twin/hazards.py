"""Road hazards reported by the fleet: potholes, unmarked speed breakers, harsh-braking spots (near misses).

Every crash unit already sees these: a pothole is the most common false trigger. Instead of throwing those
events away, the unit reports where they happened and the server pools them into a map the city can act on.

SIMULATED here: each city gets fixed bad spots on its street grid; a simulated vehicle that drives over one
reports it with a probability (not every wheel hits the hole). Twin false triggers the classifier labels
pothole / speed breaker / hard braking are added at their location too. Real units would send the same
record from their own classifier.
"""
from __future__ import annotations

import collections
import math

import numpy as np

KINDS = ("pothole", "speed_breaker", "hard_braking")
SPOTS_PER_CITY = {"pothole": 14, "speed_breaker": 6, "hard_braking": 8}
NEAR_M = 35.0
REPEAT_S = 180.0          # one unit reports the same spot at most once in this time
KEEP = 20000


def _m(lat1, lon1, lat2, lon2) -> float:
    k = 111_320.0
    return math.hypot((lat2 - lat1) * k, (lon2 - lon1) * k * math.cos(math.radians(lat1)))


class HazardMap:
    def __init__(self, grids: dict, rng: np.random.Generator, now: float = 0.0, history_h: float = 24.0):
        self.rng = rng
        self.spots: list[dict] = []
        for city, g in grids.items():
            for kind, n in SPOTS_PER_CITY.items():
                for k in range(n):
                    i, j = g.random_node(rng)
                    lat, lon = g.node(i, j)
                    if kind != "hard_braking":            # mid-block: between this junction and the next one
                        i2, j2 = min(i + 1, g.rows - 1), j
                        if rng.random() < 0.5:
                            i2, j2 = i, min(j + 1, g.cols - 1)
                        lat2, lon2 = g.node(i2, j2)
                        f = float(rng.uniform(0.3, 0.7))
                        lat, lon = lat + (lat2 - lat) * f, lon + (lon2 - lon) * f
                    self.spots.append({"id": f"{city[:3].upper()}-{kind[:2].upper()}{k + 1}", "city": city,
                                       "kind": kind, "lat": lat, "lon": lon,
                                       "p": float(rng.uniform(0.25, 0.9))})    # chance a passing vehicle reports it
        self.events: collections.deque = collections.deque(maxlen=KEEP)
        self._last: dict[tuple[str, str], float] = {}
        if history_h:
            self._backfill(grids, now, history_h)

    def _backfill(self, grids, now, hours):
        """A SIMULATED day of past reports, so the map is useful from the first minute: spots get reports in
        proportion to how often they are felt, plus scattered one-off jolts that never repeat (noise)."""
        r = self.rng
        span = hours * 3600
        for s in self.spots:
            for _ in range(int(r.poisson(s["p"] * 40 * hours / 24))):
                self.add(s["kind"], s["city"], s["lat"] + float(r.normal(0, 4e-5)), s["lon"] + float(r.normal(0, 4e-5)),
                         now - float(r.uniform(0, span)), f"fleet-{int(r.integers(1, 400)):03d}", "fleet history (SIMULATED)")
        for city, g in grids.items():
            for _ in range(int(25 * hours / 24)):
                i, j = g.random_node(r)
                lat, lon = g.node(i, j)
                self.add(str(r.choice(KINDS)), city, lat + float(r.normal(0, 3e-4)), lon + float(r.normal(0, 3e-4)),
                         now - float(r.uniform(0, span)), f"fleet-{int(r.integers(1, 400)):03d}", "fleet history (SIMULATED)")
        self.events = collections.deque(sorted(self.events, key=lambda e: e["t"]), maxlen=KEEP)

    def observe(self, unit, now: float) -> list[dict]:
        """A simulated vehicle drove past: report the spots it hit."""
        if unit.speed_kmh < 8:
            return []
        out = []
        for s in self.spots:
            if s["city"] != unit.city or abs(s["lat"] - unit.lat) > 0.0006 or abs(s["lon"] - unit.lon) > 0.0006:
                continue
            if _m(unit.lat, unit.lon, s["lat"], s["lon"]) > NEAR_M:
                continue
            key = (unit.id, s["id"])
            if now - self._last.get(key, -1e9) < REPEAT_S:
                continue
            self._last[key] = now
            if self.rng.random() < s["p"]:
                out.append(self.add(s["kind"], unit.city, s["lat"] + float(self.rng.normal(0, 4e-5)),
                                    s["lon"] + float(self.rng.normal(0, 4e-5)), now, unit.id, "fleet (SIMULATED)",
                                    speed_kmh=round(unit.speed_kmh)))
        return out

    def add(self, kind: str, city: str, lat: float, lon: float, now: float, unit_id: str, source: str,
            **extra) -> dict:
        ev = {"kind": kind, "city": city, "lat": round(lat, 6), "lon": round(lon, 6), "t": now, "unit": unit_id,
              "source": source, **extra}
        self.events.append(ev)
        return ev

    def cells(self, now: float, city: str | None = None, kinds=KINDS, since_s: float = 3600.0,
              cell_m: float = 90.0) -> list[dict]:
        """Reports pooled into cells about cell_m wide. Many units agreeing is what makes a spot real."""
        size = cell_m / 111_320.0
        acc: dict[tuple, dict] = {}
        for e in self.events:
            if now - e["t"] > since_s or e["kind"] not in kinds or (city and e["city"] != city):
                continue
            key = (e["city"], round(e["lat"] / size), round(e["lon"] / size))
            c = acc.get(key)
            if c is None:
                c = acc[key] = {"city": e["city"], "lat": 0.0, "lon": 0.0, "n": 0, "kinds": {}, "units": set(),
                                "last": 0.0}
            c["n"] += 1
            c["lat"] += e["lat"]
            c["lon"] += e["lon"]
            c["kinds"][e["kind"]] = c["kinds"].get(e["kind"], 0) + 1
            c["units"].add(e["unit"])
            c["last"] = max(c["last"], e["t"])
        out = []
        for c in acc.values():
            kind = max(c["kinds"], key=c["kinds"].get)
            n_units = len(c["units"])
            out.append({"city": c["city"], "lat": round(c["lat"] / c["n"], 6), "lon": round(c["lon"] / c["n"], 6),
                        "n": c["n"], "units": n_units, "kind": kind, "kinds": c["kinds"],
                        "age_s": round(now - c["last"]),
                        "confidence": "confirmed" if n_units >= 3 else ("likely" if n_units == 2 else "single report")})
        out.sort(key=lambda c: (-c["units"], -c["n"]))
        return out
