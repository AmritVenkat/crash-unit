# Demo video script (2:32)

This matches `docs/video/crashguard_demo.mp4`. The captions are in the video, and also in
`docs/video/crashguard_demo.srt`. There is no sound: read the lines below over it. Each line fits its time slot.

| time | screen | say |
|---|---|---|
| 0:00 | Title card | In 2023, India lost about one lakh seventy-three thousand people on its roads. |
| 0:06 | Title card | When a rider falls alone at night, nobody may see it. Help waits for a phone call. |
| 0:12 | Animated circuit | CrashGuard is a small unit fixed to the vehicle. It detects the crash and rates how bad it is. |
| 0:19 | Animated circuit | The rider has 15 seconds to cancel. If nobody does, it sends the location by 4G, or by SMS. |
| 0:27 | Test bench (`/lab`) | This is our test bench: a virtual board running the same detector as the real unit. |
| 0:33 | Test bench (`/lab`) | Top: a bike slides out on a night highway. Below: another bike rides over potholes. |
| 0:44 | Test bench (`/lab`) | The bike goes down. The unit checks that the rider is not moving. |
| 0:54 | Test bench (`/lab`) | Now the buzzer sounds, and the 15-second countdown starts. |
| 1:01 | Test bench (`/lab`) | Potholes do not set it off. Nobody presses CANCEL on the bike that fell. |
| 1:12 | Test bench (`/lab`) | The alert goes out and reaches the control room. |
| 1:18 | Control room (`/control`) | The dispatcher sees the severity, the location and who to send. |
| 1:24 | Control room (`/control`) | The server offers the job to the ambulance that is fastest by road. The crew has 60 seconds to accept. |
| 1:31 | Control room (`/control`) | It also suggests a hospital by severity. The dispatcher always makes the final decision. |
| 1:39 | Family page (`/track`) | The family gets a private link with live status: ambulance, hospital and location. |
| 1:48 | Digital twin (`/admin`) | The digital twin tests this at scale: five cities, 100 simulated ambulances. |
| 1:55 | Digital twin (`/admin`) | On the server, a machine-learning model adds a second opinion on every crash. |
| 2:02 | Android app | The Android app rings the phone when a crash is reported, and guides you through building the unit. |
| 2:10 | Results | On a public dataset of real falls it caught four of four, with no false alarms in seven hard rides. |
| 2:17 | Results | We tuned it on that same data, and no hardware is built yet. So the next step is proof on the road. |
| 2:24 | Closing card | Next, we build five units and measure how fast help is told. CrashGuard: when nobody sees the crash. |

## Replace the app card with your phone (from the line "The Android app rings the phone")

1. Start the dashboard. In the app, turn on alerts with the code from `/phone`.
2. Lock the phone. Film it with a second phone, held sideways.
3. In `/lab`, launch "Night highway: bike slides out, rider down". The phone should ring after about 35 seconds.
4. Cut to about 8 seconds: the locked phone, then the red crash screen.

## Before you submit

- Check the 2023 road-death numbers against the MoRTH PDF.
- Keep the lines "we tuned it on that same data" and "no hardware is built yet". Judges can read both in the README.
- If you build the starter kit first, film it and change that line.
- Everything marked SIMULATED DATA comes from the simulator. Do not call it a real crash.
