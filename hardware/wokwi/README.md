# Wokwi simulation (SIMULATED)

This runs the **real firmware** (`firmware/src`, built with `-DCS_WOKWI`) on Wokwi's simulated ESP32.

This diagram matches the **starter kit** in [../STARTER_BUILD.md](../STARTER_BUILD.md):
- ESP32 30-pin
- MPU6050
- buzzer
- LED + 220 Ω
- CANCEL and SOS buttons

The firmware runs with the two-wheeler profile.

## What is real and what is mocked

| part | in Wokwi | how |
|---|---|---|
| ESP32 DevKit 30-pin | simulated | Wokwi `wokwi-esp32-devkit-v1` |
| MPU6050 | simulated | Wokwi part. Click it during the run to set acceleration and rotation |
| Buzzer, LED, CANCEL and SOS buttons | simulated | same pins as `firmware/include/hw_pins.h` |
| GPS | **mocked** | press `g` in the serial monitor to toggle a fake 40 km/h speed. Without it, speed is unknown and the speed gate fails open |
| Wi-Fi alert | **mocked** | HTTP always "fails", so the SMS fallback runs. Both are printed to the serial monitor; nothing is sent |
| Crash pulse | **mocked** | press `c` to add a 90 ms, 20 g frontal pulse to the MPU stream |

## Run it (VS Code + Wokwi extension)

1. Install the **Wokwi Simulator** extension in VS Code. Run `Wokwi: Request a New License` (free, needs a browser sign-in).
2. Build: `hardware/wokwi/build.sh`. It runs `pio run -e wokwi` and copies the firmware into `hardware/wokwi/build/`.
3. Open `hardware/wokwi/diagram.json` in VS Code and click the green play button.
4. Leave the MPU6050 untouched for 5 s. If its `accelZ` reads 0 rather than 1 g, set it to 1 first: the firmware needs to see gravity to learn which way is down.
5. Try these:
   - **Fall:** click the MPU6050 and set `accelZ` = 0, `accelY` = 1 (bike on its side), then wait.
     - About 3 s later: `PRE_ALERT YELLOW`, buzzer and LED blink.
     - 15 s after that: `ALERT`, two failed HTTP attempts, then the SMS text.
   - **Cancel:** repeat the fall and click CANCEL within 15 s. You should see `CANCELLED`.
   - **Rider gets up:** repeat the fall and set the board back flat within 3 s. There should be no alert.
   - **SOS:** hold SOS for 2 s. You should get a GREEN manual alert.
   - **Impact first:** press `c`, then tip it over as in the fall test. Peak g and Delta-V now appear in the alert.

**Status:** the Wokwi build compiles (`pio run -e wokwi`). **We have not run it in the Wokwi simulator.** The headless
Wokwi CLI needs a token we do not have, so the run is left for the team. If a step above behaves differently,
note it in `docs/RESULTS.md`.
