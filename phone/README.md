# CrashGuard phone app (Android)

Three pages:

- **Alerts:** the phone rings when a unit reports a crash and nobody pressed CANCEL. A false alarm marked by the control
  room replaces the crash notification.

- **Hardware:** a 2D picture of the wired unit (starter kit or full unit). Tap a part for what it does, how it works,
  its pins, price and what to watch for. Below it: a wiring checklist, all parts, build and test steps, and limits.
  Works offline. The content is in `Hardware.kt`; `HardwareTest` fails if a pin differs from `firmware/include/hw_pins.h`.
- **Ride:** links the phone to the starter kit, shows the unit's state and calls 112. The full unit does not need it.

## Crash alerts

1. On the dashboard, open **Phone alerts** (`/phone`). It shows an alert code and a QR code.
2. In the app, open **Alerts**, type the code (or scan the QR code with the camera), and turn on alerts.
3. Press **Send a test alert** in the app, then the same button on the dashboard page. Both must ring.

`AlertService` keeps one connection open to the ntfy server (`https://ntfy.sh/<code>/json`), reconnects by itself, asks
for what it missed, and starts again after a reboot. It needs only the notification permission. The phone does not have
to be on the dashboard's Wi-Fi, but both need internet.

- What rings: every alert that reaches `/api/incidents` or `/api/sms` (real units, `/lab` boards) and crashes started by
  hand in `/admin`. The twin's random background crashes do not ring. Simulated ones say SIMULATED, at most 6 a minute.
- Privacy: anyone with the code can read the alerts. They carry no name, vehicle or position. A link to the tracking page
  is added only if `CS_PUBLIC_URL` is an address a phone can open.
- On a locked phone the alert fills the screen (`CrashActivity`). If Android refuses that, it stays a loud notification.
- **Make sure it rings** in the app lists every setting that can silence an alert (notifications, alarm volume, Do Not
  Disturb, full screen, battery saving), each with a button to the right settings page.

## Phone link

Links the phone to the starter board over Bluetooth LE. The board has no GPS and no SIM; the phone fills both gaps:

- every 2 s it sends the board its position, speed and the real time (so the speed gate and the alert location work)
- when the board raises an alert and Wi-Fi fails, the phone posts the CS1 text to the dashboard's `/api/sms`
  over mobile data, or sends it as a real SMS from its own SIM, then acks so the board stops retrying

Protocol (Nordic UART Service, one text line each):

| Direction | Line |
|---|---|
| board to phone | `S,<state>,<boot>,<pending>` every 2 s; `A,<CS1 SMS text>` alert to deliver |
| phone to board | `P,<epoch>,<lat>,<lon>,<acc_m>,<speed_kmh>`; `K,<event_id>` delivered |

The firmware side is `firmware/src/phone_link.cpp` (starter build, `CS_PHONE_LINK`). The board advertises as
`CrashGuard-<device id>`. You can test the board without the app from nRF Connect (UART).

## Build

Needs JDK 17 and the Android SDK (platform 34, build-tools 34). On this laptop they are in
`C:\Program Files\Eclipse Adoptium\jdk-17*` and `C:\tools\android`.

```
cd phone/android
echo sdk.dir=C\:\\tools\\android > local.properties
set JAVA_HOME=C:\Program Files\Eclipse Adoptium\jdk-17.0.21.10002-hotspot
gradlew assembleDebug        # app/build/outputs/apk/debug/app-debug.apk
gradlew testDebugUnitTest    # checks pins and draws every screen into app/build/screens (no phone needed)
```

On Samsung phones, turn off **Auto Blocker** (Settings, Security and privacy) before you install, or the APK is refused.
If SMS stays blocked, the Ride page shows how to allow restricted settings.

Install: copy the APK to the phone and open it (allow installs from that source), or `adb install app-debug.apk`.

## Android 14 to 16

The app targets Android 14 (API 34) and is written so that raising the target to 35 needs no service changes:

- `AlertService` uses the `specialUse` type. `dataSync` may not start at boot, and is time-limited, when targeting 35.
  A Google Play release would have to justify `specialUse` and the full-screen permission.
- `LinkService` uses `connectedDevice|location`. If Android restarts it in the background, it runs without location until
  the app is opened.
- The Bluetooth scan filters on the unit's service, so it goes on with the screen off. After 3 failed tries the phone waits
  for the unit (`autoConnect`) instead of scanning.
- Precise location stays in the manifest for all versions: the phone is the Starter Kit's GPS.
- Not done: targeting 35 also draws the app behind the system bars, which the layout does not handle yet.

**Check on a real phone** (none of this has been done yet):

1. Allow everything. Lock the phone, start a `/lab` crash: it fills the screen and rings.
2. Turn off "Full screen notifications" for the app: the same crash shows as a normal, loud notification.
3. Turn on Do Not Disturb, with and without "Let alerts through".
4. Deny notifications, SMS, location, then Bluetooth: each shows what to do, and nothing crashes.
5. Restart the phone and do not open the app: a crash still rings.
6. Link to a unit, lock the screen, switch the unit off for 5 minutes and on again: it links by itself.
7. Turn Bluetooth off and on while linked: it links again.
8. A Play Store install removes the full-screen right by default. A copied APK does not show this.

## Limits

- Android only. iOS cannot send an SMS without the user tapping Send.
- The SMS goes out from the rider's SIM: a normal text message charge.
- Tested on a PC against a stand-in for the ntfy server. NOT yet run on a real phone or against a real board.
- Google Play publishing would need the SEND_SMS permission declaration (emergency exception) and review.
