# Data sources

## hospitals.csv: STATIC DATA

- **What:** named `amenity=hospital` features (nodes, plus the centre points of ways) from OpenStreetMap.
  - Area: bounding box 12.75–13.15 N, 79.05–80.30 E.
  - Covers the NH48 corridor from Chennai through Sriperumbudur and Kanchipuram district to Vellore.
  - ASSUMPTION: this demo corridor was our choice; the team can change it.
- **Licence:** © OpenStreetMap contributors, [ODbL 1.0](https://opendatacommons.org/licenses/odbl/). The dashboard map shows this attribution.
- **Retrieved:** 2026-12-19 from `https://overpass-api.de/api/interpreter`. The OSM database snapshot is dated 2026-12-18T20:36:21Z.
- **Query:**
  ```
  [out:json][timeout:90];
  (node["amenity"="hospital"](12.75,79.05,13.15,80.30);
   way["amenity"="hospital"](12.75,79.05,13.15,80.30););
  out center tags;
  ```
- **Rebuild:**
  1. Save the query result to `data/datasets/osm_hospitals.json`.
  2. Run `python data/build_hospitals.py`.
- **Counts:** 1098 features. 1075 have a name. 53 are tagged `emergency=yes`.

### Columns and their limits

| column | meaning | limit |
|---|---|---|
| `emergency` | OSM `emergency` tag: yes / no / unknown | Most hospitals are untagged (`unknown`), and the tag is volunteer-entered. |
| `trauma_capable` | Always `unverified` | OSM has no reliable trauma-level tag for India. We did not confirm any centre's trauma capability. |
| `trauma_hint` | `likely` if the name suggests a medical college, government general hospital or district HQ hospital (eye/dental/maternity names excluded) | This is a name-pattern guess for the demo, **not** a capability check. |

How the dashboard uses these columns (see `dashboard/rules.py`):

- **RED:** route to the fastest `LEVEL_1` hospital by road. If none is within 60 min, use the nearest `trauma_hint=likely` hospital, labelled "trauma capability unverified".
- **YELLOW:** route to the nearest `emergency=yes` hospital. If none is within 30 km, route to the nearest hospital, labelled "emergency status unknown".

Before any pilot, replace both columns with a verified list from the state health department or the 108 EMS operator.

### Coordinate spot-check

We compared OSM coordinates with Wikipedia's coordinates for the same institution. The Wikipedia values came from the API on 2026-12-19. Wikipedia is an independent volunteer source, not an authoritative survey.

| hospital | OSM (this CSV) | Wikipedia | distance |
|---|---|---|---|
| Christian Medical College, Vellore | 12.924940, 79.135875 | 12.924815, 79.136013 | 20 m |
| Kilpauk Medical College Hospital | 13.078320, 80.243753 | 13.078347, 80.243722 | 5 m |
| Rajiv Gandhi Govt General Hospital | 13.080897, 80.277328 | 13.081417, 80.277194 | 60 m |
| Stanley Medical College Hospital | 13.106387, 80.284145 | 13.106225, 80.286745 | 282 m (large campus; the points fall in different parts of it) |

Saveetha Medical College has no coordinates on Wikipedia, so it was not checked. All four checked points are within the hospital campus. Small hospitals were **not** spot-checked.

## Validation dataset: Boubezoul et al. 2019 (powered two-wheeler falls)

- **Citation:** A. Boubezoul, F. Dufour, S. Bouaziz, B. Larnaudie, S. Espié. "Dataset on powered two wheelers fall and
  critical events detection". *Data in Brief* 25 (2019) 103828. doi:10.1016/j.dib.2019.103828. PMCID PMC6660605.
- **Licence:** CC BY (Europe PMC metadata).
- **Downloaded:** 2026-12-19 from the Elsevier supplementary-file CDN. The PubMed Central page blocked automated download with a CAPTCHA.
  - `https://ars.els-cdn.com/content/image/1-s2.0-S2352340919301799-mmc2.zip` (7 extreme-manoeuvre runs)
  - `https://ars.els-cdn.com/content/image/1-s2.0-S2352340919301799-mmc3.zip` (4 fall runs + ReadMe)
- **Where it goes:** unzip both into `data/datasets/boubezoul/`. The folder is git-ignored, so the data is not redistributed here.
- **How it is used:** `sim/datasets/boubezoul.py`. Results and caveats are in `docs/RESULTS.md`.

## trauma_levels_demo.csv: DEMO TAGS, NOT VERIFIED

Six Chennai hospitals from `hospitals.csv`, matched by OSM id, with a `trauma_level` of `LEVEL_1` or `GENERAL_ER`.
We chose the levels so the RED and YELLOW routing can be shown. They do **not** come from a register or from the
hospitals, and every page labels them "DEMO TAG, unverified". `CS_TRAUMA_DEMO=0` turns them off.

To use a level you have confirmed yourself, add a `trauma_level` column to `hospitals.csv` (`LEVEL_1`, `GENERAL_ER` or
`UNVERIFIED`). It wins over the demo tag. `build_hospitals.py` does not write this column, so keep a copy.
