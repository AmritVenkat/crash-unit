"""Build data/hospitals.csv from a saved OpenStreetMap Overpass export.

Input : data/datasets/osm_hospitals.json (git-ignored raw download; query in data/SOURCES.md)
Output: data/hospitals.csv  (STATIC DATA - a snapshot, not live bed/ICU availability)

trauma_capable is never set to "yes" from OSM. OSM has no reliable trauma-level tag in India.
trauma_hint = "likely" marks names that suggest a tertiary/government centre (medical college,
government/district headquarters hospital). It is a guess for the demo, labelled as such.
"""
import csv
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
HINT = re.compile(r"medical college|government (general|head ?quarters?|district)|district head ?quarters?|"
                  r"\bgh\b|christian medical college|cmc|institute of medical|aiims|esic medical", re.I)
EXCLUDE = re.compile(r"eye|dental|maternity|psychiatr|ayurved|siddha|homoeo", re.I)


def main(src=HERE / "datasets" / "osm_hospitals.json", dst=HERE / "hospitals.csv"):
    raw = json.loads(pathlib.Path(src).read_text(encoding="utf-8"))
    date = raw["osm3s"]["timestamp_osm_base"][:10]
    rows = []
    for el in raw["elements"]:
        tags = el.get("tags", {})
        name = (tags.get("name:en") or tags.get("name") or "").strip()
        if not name:
            continue
        lat = el.get("lat", el.get("center", {}).get("lat"))
        lon = el.get("lon", el.get("center", {}).get("lon"))
        if lat is None or lon is None:
            continue
        emergency = tags.get("emergency", "unknown")
        if emergency not in ("yes", "no"):
            emergency = "unknown"
        rows.append({
            "osm_id": f"{el['type']}/{el['id']}",
            "name": name.replace(",", " "),
            "lat": round(lat, 6),
            "lon": round(lon, 6),
            "emergency": emergency,
            "trauma_capable": "unverified",
            "trauma_hint": "likely" if HINT.search(name) and not EXCLUDE.search(name) else "",
            "operator_type": tags.get("operator:type", ""),
            "beds": tags.get("beds", ""),
            "source": "OpenStreetMap contributors (ODbL 1.0)",
            "retrieved_on": date,
        })
    rows.sort(key=lambda r: r["name"].lower())
    with open(dst, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} named hospitals, {sum(r['emergency'] == 'yes' for r in rows)} tagged emergency=yes, "
          f"{sum(r['trauma_hint'] == 'likely' for r in rows)} trauma_hint=likely, OSM date {date}")


if __name__ == "__main__":
    main(*sys.argv[1:])
