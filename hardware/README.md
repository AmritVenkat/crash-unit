# Hardware

| file | what it is |
|---|---|
| [STARTER_BUILD.md](STARTER_BUILD.md) | the Starter Kit: ESP32 + MPU6050, Wi-Fi, phone link. Start here |
| [BOM.md](BOM.md) | parts and prices of the Full Unit (about ₹6,400) |
| [WIRING.md](WIRING.md), [schematic.svg](schematic.svg) | pins, power budget, circuit |
| [SAFETY.md](SAFETY.md) | read this before any drop or road test |
| [wokwi/](wokwi/README.md) | the Starter Kit in a browser simulator |

## Record unseen data for the holdout test

The detector was tuned on the 11 runs of the public dataset we have, so its score on them proves little. The holdout
test runs the **unchanged** detector on recordings it has never seen.

**1. Freeze the detector.** Run the tool once and write down the fingerprint in its first line. With an empty folder it
prints none, so use the example file:

```bash
python sim/crashsense/eval_holdout.py --dir hardware/holdout_example
```

**2. Flash the logger build.** It is the Starter Kit firmware plus one line of raw data per sample (200 a second).

```bash
cd firmware
pio run -e logger -t upload
```

**3. Record.** Keep the board connected to a laptop by USB. Mount it as it will be mounted on the vehicle.
Wait 5 s at rest, do one event, then wait **at least 20 s** before you stop: a two-wheeler fall is only confirmed after
the bike has gone down and stayed still for 3 s.

```bash
pio device monitor -e logger --quiet > ../data/holdout/speed_breaker__two_wheeler__01.log
```

Press Ctrl+C to stop. Flash `-e starter` again when you have finished.

- Never record while riding or driving alone. A passenger holds the laptop.
- Never stage a fall with a rider. Push over an unridden, padded bike, or drop a test frame. See [SAFETY.md](SAFETY.md).

**4. Name each file** `<label>__<profile>__<anything>`:

| part | values |
|---|---|
| label, must alert | `fall`, `crash` |
| label, must stay quiet | `speed_breaker`, `pothole`, `hard_braking`, `sharp_turn`, `normal_driving`, `device_drop` |
| profile | `two_wheeler`, `car`, `truck` |

**5. Score them.**

```bash
python sim/crashsense/eval_holdout.py
```

It prints precision, recall and false-positive rate with 95 % intervals, and names every wrong file. Files it cannot
score are listed with the reason, never dropped silently. `--json report.json` saves the details.

**Rules that keep the result honest**

- Report the first run, including the failures.
- If you change the detector after you have seen the results, the fingerprint changes and these files are no longer
  unseen. Record new ones.
- Four falls caught out of four still means "somewhere between 51 % and 100 %". Aim for 30 or more of each kind.
- A pushed-over bike is not a road crash. Say how the data was made when you quote the numbers.

`data/holdout/` is git-ignored. The files hold motion and speed, no position.

### File formats

`.log` is the serial capture above: `IMU,<ms>,<ax>,<ay>,<az>,<gx>,<gy>,<gz>,<speed or empty>`. Other lines are ignored.

`.csv` from any other logger needs this header ([example](holdout_example/normal_driving__two_wheeler__example.csv)):

| column | unit | needed |
|---|---|---|
| `t_s` or `t_ms` | seconds or milliseconds, increasing | yes |
| `ax_g`, `ay_g`, `az_g` | g, gravity included (X forward, Y left, Z up) | yes |
| `gx_dps`, `gy_dps`, `gz_dps` | degrees per second | yes |
| `speed_kmh` | km/h, empty when unknown | no |
| `hax_g`, `hay_g`, `haz_g` | g, from the ±200 g sensor | no: the ±16 g values are used |

`.json` holds the same names: `{"samples": [{"t_s": 0.0, "ax_g": 0.01, ...}, ...]}`.

At least 50 samples a second (200 is best), 5 s long, and no gap over 0.5 s. Other rates are resampled to 200 Hz.
