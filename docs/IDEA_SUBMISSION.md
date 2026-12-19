# Idea submission

**Theme 3:** Emergency care that saves crash victims.
**Title:** Chassis-mounted crash detection and severity unit, with a dispatcher and ambulance dashboard.

## Problem

- **Scale:** India recorded about 1.73 lakh road deaths in 2023. About 45 % were two-wheeler riders, and about 68 % happened in rural areas.
  - Source: MoRTH, Road Accidents in India 2023, as reported by ThePrint and Vikaspedia. Team: confirm the figures in the MoRTH PDF.
- **Delay:** after a solo two-wheeler fall, a night-time highway crash or a truck rollover, help often waits until someone finds the victim and calls 108/112.
- **Severity:** the dispatcher also does not know how severe the crash is, so they cannot choose between a basic ambulance, an ALS ambulance or rescue equipment, or between the nearest clinic and a trauma centre.

## Users and place

- **Primary:** riders and drivers on **rural highways and district roads**, where crashes are least likely to be witnessed.
- **Vehicles:** **two-wheelers**, **older cars** without OEM telematics, and **trucks** (fleet-operated).
- **Receivers:** EMS dispatchers (108 control rooms) and ambulance crews. Fleet operators can see the alert at the same time.

## Solution

- **The unit:** an ESP32 with a ±16 g IMU, a ±200 g accelerometer, GPS and a 4G modem with SMS fallback, plus a backup battery.
  1. It detects crashes and two-wheeler falls.
  2. It estimates severity (GREEN/YELLOW/RED) from peak g, Delta-V, direction, impact count and rollover.
  3. It gives occupants **15 s to cancel**, then sends a compact alert.
- **The dashboard:**
  - shows severity, vehicle type, Delta-V and the map pin;
  - suggests the right hospital class and resources: ALS for two-wheelers, extrication and fire/cargo rescue for rollovers;
  - offers a call-back-to-verify button;
  - has a read-only ambulance view.

## Novelty

1. **Severity, not just location.** It sends a triage estimate (Delta-V over the impact window only, two sensor ranges so peak g is not clipped). Most low-cost trackers send only a location.
2. **Two-wheeler logic.** An impact, then fall, then rider-not-moving chain, plus a tilt-only path for low-side slides. It was tested on a real public fall dataset.
3. **Works when coverage is poor.** A single 160-character SMS with a CRC carries the full alert, with retries and duplicate suppression. The dashboard merges the SMS and HTTP copies of the same event.
4. **Survives the crash.** A power-path board and backup cell keep it running when the 12 V supply is cut, and the alert says so.
5. **One logic, verified twice.** A Python reference and the ESP32 firmware produce the same events and the byte-identical SMS on shared test vectors.

## Impact and how we would measure it

- **What to expect (honest range):** the closest evidence is European eCall.
  - Studies before the mandate estimated a **2–10 % reduction in fatalities** (for example Sihvola et al. 2009 for Finland: 5–10 % of motor vehicle deaths).
  - Real-world evidence is mixed. A 2026 Traficom study of 2019–2023 Finnish data found the effect so far was about one prevented death. Traficom also reports that about 80 % of eCalls are false.
  - So we claim **faster notification and better-matched response**, not a proven death reduction.
- **What a pilot would measure:**
  - time from crash to dispatcher notification, compared with matched crashes without the unit;
  - time to the correct hospital class;
  - false-alarm rate per 1,000 vehicle-hours, and cancel rate;
  - detection of real crashes that EMS records independently;
  - severity class against the injury severity recorded at hospital.

## Feasibility

- **Already built (software):** detector, comms, dashboard and validation.
  - 90 automated tests.
  - On the real dataset: 4/4 falls detected, 0/7 false alarms, after fixes tuned on that same data.
  - On simulated crashes: 320/320 detected.
- **Not yet done:** the hardware (ESP32 + modules, about ₹6,400 retail) still has to be built and bench-tested. The firmware already compiles.
- **Next steps:**
  1. Build 5 units and run bench and drop tests.
  2. Install on 2 fleet trucks and 3 two-wheelers for 4 weeks on the NH48 corridor.
  3. Tune thresholds using the logged false alarms.

## Who deploys it

- **Fleet operators (trucks, buses, logistics two-wheelers):** they already pay for telematics and carry liability for drivers.
- **AIS-140 add-on:** commercial vehicles in India must carry AIS-140 tracking devices with an emergency button. Our crash-and-severity logic can be offered as an add-on for those device makers, or as a companion unit.
- **Later:** insurers (premium incentive), two-wheeler dealers, and state EMS (108) integration through the dashboard API.

## Rough cost

| item | estimate |
|---|---|
| Unit, single-unit retail parts | about ₹6,400 (about ₹4,100 without the ±200 g sensor) |
| At 1,000+ units, custom PCB | ASSUMPTION: under ₹3,000 (not quoted) |
| SIM / data | ASSUMPTION: ₹50–150 per month (M2M plan, not quoted) |
| Dashboard hosting | one small cloud VM, or a state data centre |

## Sources

- MoRTH, Road Accidents in India 2023 (figures via ThePrint, 2025, and Vikaspedia): https://morth.nic.in/sites/default/files/Road-Accident-in-India-2023-Publications.pdf
- WHO, Global status report on road safety 2023 (1.19 million deaths per year): https://www.who.int/publications/i/item/9789240086517
- Sihvola et al. 2009, eCall in Finland, European Transport Research Review: https://link.springer.com/doi/10.1007/s12544-009-0016-3
- Traficom 2026, eCall effects study: https://static.traficom.fi/en/news/internationally-pioneering-study-ecall-emergency-call-system-prevents-road-deaths-false-calls
- RAC Foundation 2025, eCall review: https://www.racfoundation.org/research/safety/spoiler-alert-is-the-ecall-emergency-alerting-system-fulfilling-its-road-safety-promise
- Boubezoul et al. 2019, PTW fall dataset, Data in Brief, doi:10.1016/j.dib.2019.103828
