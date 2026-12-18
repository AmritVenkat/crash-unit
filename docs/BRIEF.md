# Project brief (verbatim copy of the brief, 2026-12-19)

PROJECT: Chassis-mounted crash detection and severity unit + dispatcher/ambulance dashboard.
Event: IIT Madras Road Safety Innovation Challenge & Hackathon 2027, Theme 3 (Emergency Care that Saves Crash Victims). Submission deadline 20 Dec 2026. Goal: get shortlisted.
Judging: road safety impact 25, proof of concept 20 (works as claimed, tested realistically, reproducible, low cost, safe), novelty 10, technical soundness 10, problem evidence 10, feasibility/pilot readiness 10, demo video 10, scalability/cost 5.
Honesty rules (strict): never invent results, never claim hardware was built or tested unless confirmed by the team, mark every simulated part as simulated, document failures and limits in the README. Flag every assumption.

PHASE 1 - Detection core (Python reference + C++ firmware, same logic)
- SMV filtering, stationary auto-zero (GPS speed 0), gravity compensation, 10 s pre-crash ring buffer.
- Vehicle profiles in config: two_wheeler, car, truck (thresholds, rollover angle).
- State machine: impact spike -> roll angle -> post-impact inactivity (two-wheeler), then 15 s cancel window (buzzer + LED + cancel button), plus manual SOS button.
- Severity GREEN/YELLOW/RED from peak G (MPU6050 +-16g plus ADXL375 high-g), Delta-V integrated only over the impact window, impact direction from ax/ay, multi-impact count. Label it a heuristic, calibrated to the CDC/AACN 20%-severe-injury-risk idea, not validated for two-wheelers.
- pytest: each profile, pothole non-trigger, cancel, timeout, power-cut flag.

PHASE 2 - Comms
- JSON payload (eCall MSD-inspired) and a compact single-SMS format (<=160 chars) with retry queue and duplicate suppression. Encode/decode tests.

PHASE 3 - Dispatcher + ambulance dashboard (FastAPI + Leaflet, no driver app)
- Severity badge, vehicle type, Delta-V, peak G, map pin, "call-back to verify" button.
- Scenario rules: RED -> nearest trauma-capable centre; YELLOW -> nearest hospital with emergency care; GREEN -> advisory only; two_wheeler -> flag ALS; truck/car rollover -> flag extrication + fire/cargo rescue.
- Static hospital CSV (record source, licence, date; spot-check coordinates; label "static data"). Route line ambulance base -> crash -> hospital via OSRM/Leaflet Routing Machine with straight-line fallback, labelled "estimate, dispatcher decides". Read-only ambulance view.

PHASE 4 - Validation
- Replay harness: public powered-two-wheeler fall dataset (Boubezoul et al., Data in Brief 2019) if the format fits, plus synthetic crash/pothole/drop traces. Output detection rate, false alarms per hour, latency, failure cases to docs/RESULTS.md. If a dataset cannot be used, say so.

PHASE 5 - Hardware documentation
- BOM, WIRING (pin map, power budget, bus assignments, level shifting, datasheet checks, assumptions), schematic.svg, Wokwi diagram + sketch (mock missing parts), photos/ placeholder, SAFETY.md.

PHASE 6 - Animated circuit SVG for README (SMIL/CSS only, < ~300 KB).

PHASE 7 - Submission pack: README, IDEA_SUBMISSION.md, 10-slide deck, 2-minute video script.

FINAL CHECK: run all tests; list real / simulated / unverified; checklist of team-only tasks.
