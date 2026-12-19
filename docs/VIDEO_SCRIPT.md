# Demo video script (2:00)

Everything shown runs from this repo. Any shot of simulated data carries an on-screen label: **"SIMULATED"**.
No shots of hardware until it exists. If the team builds it before recording, replace shot 4 with the real unit and say so.

**Setup before recording:**
1. Run `uvicorn dashboard.app:app --port 8000`.
2. Open the dispatcher view (`/`) in one browser window and the ambulance view (`/ambulance`) in another.
3. Open one terminal in the repo root.
4. To reset between takes, run `curl -X DELETE localhost:8000/api/incidents`.

## 0:00–0:20 Problem (20 s)

| time | screen | voice-over |
|---|---|---|
| 0:00 | Title card: "1.73 lakh road deaths in India in 2023. 45 % were two-wheeler riders." (source on screen: MoRTH 2023) | "In 2023, India lost about one lakh seventy-three thousand people on its roads. Nearly half were on two-wheelers, and most died on rural roads." |
| 0:10 | Map of an empty NH48 stretch at night (OSM screenshot) | "After a solo fall at night, nobody calls. And when someone does, the dispatcher doesn't know how bad it is." |

## 0:20–1:30 Working demo (70 s)

| time | screen | command / action | voice-over |
|---|---|---|---|
| 0:20 | README animated circuit (`docs/animated-circuit.svg`) | — | "Our unit bolts to the chassis. It detects the crash, estimates severity, waits fifteen seconds for a cancel, then alerts by 4G, or SMS if data fails." |
| 0:30 | Terminal, label SIMULATED | `python sim/replay.py --scenario tw_fall --post http://localhost:8000 --channel sms --realtime` | "Here's a simulated two-wheeler crash. Impact, the bike goes down, the rider doesn't move. The buzzer starts the fifteen-second cancel window." |
| 0:50 | Terminal countdown finishes, SMS line visible | — | "No cancel, so it sends this: one SMS, seventy characters, with location, severity and a checksum." |
| 0:58 | Dispatcher view: YELLOW two-wheeler appears | click it | "The dispatcher sees YELLOW, rider down, ALS ambulance suggested, nearest emergency hospital, and the route estimate." |
| 1:08 | Terminal | `python sim/replay.py --scenario car_rollover --post http://localhost:8000` | "A car rollover: RED, with extrication and fire rescue flagged, routed to a trauma-capable centre. That capability is marked unverified, because we refuse to guess." |
| 1:18 | Dispatcher: click "Call-back to verify". Then switch to the ambulance window | — | "One click logs a call-back. The ambulance crew gets the same job, read-only." |
| 1:24 | Terminal | `python sim/replay.py --scenario car_cancel` | "And if it's a false alarm, the occupant cancels and nothing is sent." |

## 1:30–2:00 Impact and next steps (30 s)

| time | screen | voice-over |
|---|---|---|
| 1:30 | `docs/RESULTS.md` table | "On a public dataset of real motorcycle falls we caught four of four, with no false alarms in seven hard-riding runs. We tuned two fixes on that same data, and the README says so." |
| 1:42 | `hardware/BOM.md` total | "Parts cost about six thousand four hundred rupees. Fleet operators and AIS-140 device makers can deploy it first." |
| 1:52 | Closing card: "Next: build 5 units, a 4-week fleet pilot on NH48" | "Next: build five units and run a four-week pilot that measures time to notification." |

**Recording notes:**
- 1080p screen capture.
- Increase the terminal font size.
- Keep each shot's command visible for at least 2 s.
- Do not speed up the 15 s countdown without a "sped up" label.
