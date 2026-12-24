# CrashGuard phone companion (Android)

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
```

Install: copy the APK to the phone and open it (allow installs from that source), or `adb install app-debug.apk`.

## Limits

- Android only. iOS cannot send an SMS without the user tapping Send.
- The SMS goes out from the rider's SIM: a normal text message charge.
- Built and linted, NOT yet run against a real board.
- Google Play publishing would need the SEND_SMS permission declaration (emergency exception) and review.
