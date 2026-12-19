# Wokwi simulation (SIMULATED)

This runs the **real firmware** (`firmware/src`, built with `-DCS_WOKWI`) on Wokwi's simulated ESP32.

## What is real and what is mocked

| part | in Wokwi | how |
|---|---|---|
| ESP32 DevKit | simulated | Wokwi `board-esp32-devkit-c-v4` |
| MPU6050 | simulated | Wokwi part. Its sliders set acceleration and rotation |
| Buzzer, LED, CANCEL and SOS buttons | simulated | Wokwi parts, same pins as `firmware/include/hw_pins.h` |
| 12 V present (power-cut sense) | **mocked** | slide switch on GPIO34. Left = 3.3 V = "12 V present" |
| ADXL375 high-g sensor | **mocked** | Wokwi has no ADXL375. The MPU6050 reading is used instead |
| NEO-6M GPS | **mocked** | Wokwi has no NEO-6M. Press `g` in the serial monitor to toggle a fake 40 km/h speed |
| 4G modem | **mocked** | Wokwi has no modem. HTTP always "fails", so the SMS fallback runs. The SMS text is printed to the serial monitor |
| Crash pulse | **mocked** | press `c` to add a 90 ms, 20 g frontal pulse to the MPU stream |

On the real board the buzzer needs a transistor driver. Wokwi lets the pin drive it directly. See `hardware/WIRING.md`.

## Run it (VS Code + Wokwi extension)

1. Build: `cd firmware && pio run -e wokwi`
   - If your path contains spaces, set `PLATFORMIO_BUILD_DIR` and edit `wokwi.toml` to match.
2. Open `hardware/wokwi/diagram.json` in VS Code and start the simulator. A free Wokwi licence is needed.
3. Try these:
   - **Crash:** press `g` (moving), then `c`. You should get `PRE_ALERT RED`, buzzer and LED blink. Wait 15 s and the alert goes out.
     The serial monitor shows the failed HTTP attempts and, after the second failure, the SMS.
   - **Cancel:** repeat the crash and click CANCEL within 15 s. You should see `CANCELLED` and nothing is sent.
   - **SOS:** hold SOS for 2 s. You should get an immediate GREEN manual alert.
   - **Rollover:** press `g`, then drag the MPU6050 `accelZ` slider to -1 g (upside down). You should get `PRE_ALERT` with the rollover flag.
   - **Power cut:** flip the slide switch to the right during the 15 s window. The alert then carries the `power_cut` flag (`f…` bit 0x10 in the SMS).

**Status:** the Wokwi build compiles (`pio run -e wokwi`). **We have not run it in the Wokwi simulator.** The headless
Wokwi CLI needs a token we do not have, so the run is left for the team. If a step above behaves differently,
note it in `docs/RESULTS.md`.
