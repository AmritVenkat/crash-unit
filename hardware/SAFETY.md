# Safety

This is a prototype for a hackathon. It is not certified to AIS-140, AIS-004 (EMC) or any automotive
standard. Install it only on test vehicles, and only with the owner's permission.

## Battery handling (Li-ion 18650 backup cell)

- **Cell:** use a **protected** cell, or a holder with a protection board (over-charge, over-discharge, short circuit). Never use bare unbranded cells.
- **Heat:** a closed vehicle cabin in Indian summer can pass 60 °C, which is above most Li-ion **charging** limits (about 45 °C).
  - Mount the unit out of direct sun.
  - Choose a charger with a thermistor (NTC) input.
  - Consider **LiFePO4**: it is safer when hot, but needs a matching charger.
- **Protection:** no cell in a crushed or punctured enclosure. After any crash, treat the unit as damaged; inspect the cell before re-use.
- **Charging:** charge only through the power-path board, never directly from 12 V.
- **Transport:** cells in hand luggage only. Tape the terminals.

## 12 V wiring

- **Connection:** use an add-a-fuse tap on a spare fuse slot (ignition-switched, unless parked monitoring is needed; see the drain note in WIRING.md).
  Do not splice airbag, ABS or ECU wiring.
- **Protection:** reverse-polarity diode or P-MOSFET, plus a TVS (SMBJ24A) at the input. Vehicle supplies carry spikes and load-dump transients well above 12 V.
- **Wire:** 0.75 mm² or thicker for the 12 V feed, in a sleeve. Use a grommet wherever it passes through metal.
- **Ground:** a single ground to clean chassis metal near the tap.

## Fusing

| point | fuse | why |
|---|---|---|
| 12 V tap | 2 A blade, inline, as close to the tap as possible | protects the vehicle wiring if the unit's input shorts |
| battery cell | protection board (about 3 A trip) | short-circuit protection on the backup cell |

## Mounting

- **Rigid mount** on the chassis or frame: bolted, not taped, not velcro. A loose mount rattles and produces false impact spikes, and it would fly in a crash.
- **Orientation:** X arrow forward, level. Re-run auto-zero (park the vehicle for more than 5 s) after mounting.
- **Two-wheelers:** under the seat or on the frame, away from the exhaust. Keep the buttons on the handlebar within reach.
- **Placement:** keep it clear of airbag deployment zones, pedals and steering. Do not block the driver's view.
- **Antennas:** GPS antenna with a sky view; LTE antenna away from the GPS antenna.
- **Enclosure:** IP65 with cable glands, sealed against water and dust.

## Using the alert system

- A false "no alert" is possible: the detector is a heuristic and has not been tested in real crashes. It must
  not replace calling 112/108.
- Occupants must know the 15 s cancel window and the SOS button. Put a label on the unit.
- **Privacy:** the unit sends location only in an alert. The dashboard demo keeps incidents in memory only.
  A real deployment needs a privacy notice, data retention rules and secure transport (HTTPS, or an authenticated MQTT broker).
