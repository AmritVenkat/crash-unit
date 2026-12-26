# Phone-tethered architecture for CrashGuard (ESP32 + MPU6050, no GPS, no SIM)

Research date: 2026-12-23. Budget-limited pass (~17 tool calls). Every cited line has a source; uncited engineering judgement is under "Inferences"; unverified items are under "Gaps".

## 1. Android background BLE: can the app hold a connection all ride and react in seconds with the screen off?

### Takeaway
Yes on stock Android, if the BLE link lives in a native foreground service of type `connectedDevice` (optionally combined with `location`) started while the app is visible, ideally on top of a CompanionDeviceManager association. The real risk is OEM battery killers (Xiaomi, OnePlus, Samsung rated worst; Oppo, Vivo, realme close behind), which need user-side settings plus an onboarding checklist.

### Cited Findings
- Since Android 14 (API 34), every foreground service (FGS) must declare a type in the manifest and hold the matching `FOREGROUND_SERVICE_*` permission — [Android FGS types](https://developer.android.com/develop/background-work/services/fgs/service-types)
- `connectedDevice` type: needs permission `FOREGROUND_SERVICE_CONNECTED_DEVICE`. Runtime prerequisite: one of `BLUETOOTH_CONNECT` / `BLUETOOTH_SCAN` / `BLUETOOTH_ADVERTISE` granted (or other options such as `CHANGE_NETWORK_STATE`). Described as "Interactions with external devices that require a Bluetooth … connection." — [Android FGS types](https://developer.android.com/develop/background-work/services/fgs/service-types)
- Google lists CompanionDeviceManager and the companion device presence API as the suggested alternative to keep an app running while a companion device is in range — [Android FGS types](https://developer.android.com/develop/background-work/services/fgs/service-types)
- `location` type: needs `FOREGROUND_SERVICE_LOCATION`, location services on, and coarse or fine location granted. It "cannot [be created] while your app is in the background" unless `ACCESS_BACKGROUND_LOCATION` is granted (while-in-use restriction) — [Android FGS types](https://developer.android.com/develop/background-work/services/fgs/service-types)
- `dataSync` and `mediaProcessing` have time limits (mediaProcessing: 6 h per 24 h). Targeting Android 15 blocks launching dataSync / mediaPlayback / phoneCall / mediaProjection FGS from `BOOT_COMPLETED`. `connectedDevice` lists no such time limit — [Android FGS types](https://developer.android.com/develop/background-work/services/fgs/service-types)
- `shortService` lasts about 3 minutes and cannot start other FGS. It could cover the post-crash send burst, but not the whole ride — [Android FGS types](https://developer.android.com/develop/background-work/services/fgs/service-types)
- `systemExempted` FGS is allowed for "Safety Apps that have the `ROLE_EMERGENCY` role" and for apps holding `SCHEDULE_EXACT_ALARM`/`USE_EXACT_ALARM`, among others. Without one of these it throws `ForegroundServiceTypeNotAllowedException` — [Android FGS types](https://developer.android.com/develop/background-work/services/fgs/service-types)
- Apps targeting Android 14+ must declare their FGS types in Play Console (Policy > App content) — [Android FGS types](https://developer.android.com/develop/background-work/services/fgs/service-types)
- CompanionDeviceManager (CDM): pairing scans for the device without `ACCESS_FINE_LOCATION` on Android 8+. After association, the app can use `REQUEST_COMPANION_RUN_IN_BACKGROUND` and `REQUEST_COMPANION_USE_DATA_IN_BACKGROUND` "to start the app from background", and `REQUEST_COMPANION_START_FOREGROUND_SERVICES_FROM_BACKGROUND` to start an FGS from background — [Android companion device pairing](https://developer.android.com/develop/connectivity/bluetooth/companion-device-pairing)
- CDM does not create connections itself; the app still uses normal GATT APIs. Use `<uses-feature android:name="android.software.companion_device_setup"/>` plus `BluetoothLeDeviceFilter` / `setSingleDevice(true)` — [Android companion device pairing](https://developer.android.com/develop/connectivity/bluetooth/companion-device-pairing)
- Android 16 (API 36) deprecates `startObservingDevicePresence(String)` and `onDeviceAppeared()`. The new call is `startObservingDevicePresence(ObservingDevicePresenceRequest)`. The system binds your `CompanionDeviceService` while the device is in BLE range or connected, and unbinds it when the device leaves. Callbacks arrive via `onDevicePresenceEvent()` — [Android companion device pairing](https://developer.android.com/develop/connectivity/bluetooth/companion-device-pairing)
- dontkillmyapp severity ranking (5 = worst): Huawei 5, Xiaomi 5 (except Android One), OnePlus 5, Samsung 5, Oppo 4, Vivo 3, realme 3, Motorola 3, Tecno 3. Pixel/AOSP, Nokia: 0 — [dontkillmyapp.com](https://dontkillmyapp.com/)
- Xiaomi (MIUI 10-14) user steps: lock the app in recents; enable Autostart (MIUI 14: Settings > Apps > app > App permissions > Background autostart); set App Battery Saver to "No restriction"; optionally turn off "MIUI optimizations" in developer options. A dev library (MIUI-autostart, `getAutoStartState()`) can detect autostart state so the app can prompt the user. The page does not cover HyperOS — [dontkillmyapp Xiaomi](https://dontkillmyapp.com/xiaomi)
- Third-party Flutter package README (ble_keeper): a native `connectedDevice` FGS holding the GATT link survives backgrounding and screen-off, but "some OEMs kill the service after the UI is swiped away" — [ble_keeper on pub.dev](https://pub.dev/packages/ble_keeper) (vendor claim, not independently verified)

### Inferences
- Recommended Android pattern:
  1. Associate the unit via CDM on first run.
  2. Start a `connectedDevice|location` FGS from the visible UI when the ride starts (or auto-start via CDM presence when the unit powers on).
  3. Hold `BluetoothGatt` with `autoConnect=true` for reconnects.
  4. Subscribe to an alert notify characteristic.
  5. On alert, the FGS already runs, so it can get location and send SMS/HTTP within seconds even in Doze.
- A visible ongoing FGS notification is also a UX feature: "CrashGuard armed — connected to unit".
- OEM killers are the #1 software bottleneck in India: Xiaomi/Redmi/POCO, Samsung, Vivo, Oppo, realme and OnePlus dominate the market. Build an onboarding "reliability checklist" screen that:
  - requests `REQUEST_IGNORE_BATTERY_OPTIMIZATIONS` (Play restricts this to acceptable use cases; verify),
  - deep-links to the OEM autostart and battery pages,
  - tells the user to lock the app in recents.
- Heartbeat both ways (section 7) is the only reliable way to *detect* that the OS killed the app. Do not trust "no error" as "connected".

### Gaps
- No primary source fetched on Doze effect on an already-connected GATT link (anecdotally, an FGS with an active connection keeps receiving notifications). Verify on test phones.
- HyperOS (Xiaomi 2024+), OriginOS (Vivo) and ColorOS 15 (Oppo) behaviour not covered by the dontkillmyapp pages read. Field-test on at least one Redmi and one Vivo/Oppo.
- Did not verify Play policy on `REQUEST_IGNORE_BATTERY_OPTIMIZATIONS`, or whether a third-party app can obtain `ROLE_EMERGENCY` (likely reserved for system/preinstalled safety apps).

## 2. iOS: background BLE, state restoration, automatic SMS

### Takeaway
iOS can keep a BLE link and wake the app on notifications (`bluetooth-central` background mode plus state restoration). A user force-quit kills relaunch, unless the accessory is set up with AccessorySetupKit on iOS 26+. iOS cannot send SMS without a user tap. Send alerts server-side (backend SMS gateway) instead.

### Cited Findings
- TN3115 relaunch table: app removed from memory = relaunched; app crashed = relaunched; **force quit by user = not relaunched** (see note 5); Bluetooth power toggled in Settings = not relaunched; device restarted = relaunched only after first unlock if a passcode is set — [Apple TN3115](https://developer.apple.com/documentation/technotes/tn3115-bluetooth-state-restoration-app-relaunch-rules)
- Note 5: "Starting in iOS 26 … only apps that use AccessorySetupKit to setup Bluetooth accessories will be relaunched" (applies to the force-quit / Control Center / Airplane Mode rows). The app is relaunched only if it waits on a specific event, e.g. a subscribed notify characteristic — [Apple TN3115](https://developer.apple.com/documentation/technotes/tn3115-bluetooth-state-restoration-app-relaunch-rules)
- Conflicting developer report: an AccessorySetupKit app on iOS 26 still did not relaunch after force-quit — [Apple Developer Forums 840468](https://developer.apple.com/forums/thread/840468) (unresolved)
- Apple's archived guide: even apps with Core Bluetooth background modes cannot run forever — [Core Bluetooth Background Processing](https://developer.apple.com/library/archive/documentation/NetworkingInternetWeb/Conceptual/CoreBluetooth_concepts/CoreBluetoothBackgroundProcessingForIOSApps/PerformingTasksWhileYourAppIsInTheBackground.html)
- Sending SMS without user interaction "is not supported". `MFMessageComposeViewController` pre-fills a message, but the user must tap Send. Apple forum replies suggest a server-side SMS provider instead — [Apple Developer Forums 42310](https://developer.apple.com/forums/thread/42310); [Apple Forums emergency-app thread 22598](https://developer.apple.com/forums/thread/22598); [MFMessageComposeViewController docs](https://developer.apple.com/documentation/messageui/mfmessagecomposeviewcontroller)

### Inferences
- iOS path = phone sends HTTPS POST to the FastAPI backend → backend sends SMS (Indian SMS gateway such as MSG91 / Twilio / Fast2SMS, DLT-registered) and pushes to the dashboard. This needs mobile data. With no data, the iOS app can only show a local notification with a "Send SOS" pre-filled composer, which needs a tap from the user or a bystander.
- Use AccessorySetupKit pairing on iOS 26+ to keep relaunch after force-quit (subject to the conflicting report above).
- For a hackathon, iOS is secondary: India's smartphone base is overwhelmingly Android. Ship Android first and show iOS as a "server-SMS" variant.

### Gaps
- Exact iOS 26 AccessorySetupKit behaviour is unresolved (doc vs. forum report).
- Did not verify whether Apple's TelephonyMessagingKit is open to third-party apps (likely carrier-only).

## 3. Automatic SMS on Android: SEND_SMS and Google Play policy

### Takeaway
Play has an explicit exception, "Physical safety/emergency alerts to send SMS", covering only `SEND_SMS`. It needs a Permissions Declaration Form and review approval. For the hackathon, a sideloaded APK with `SEND_SMS` works with no Play review.

### Cited Findings
- Play may grant a temporary exception to non-default-handler apps when the permission enables core functionality and "there's currently no alternative method". Listed exceptions with `SEND_SMS` include: "Physical safety/emergency alerts to send SMS" ("Apps that send SMS alerts in emergency situations"), "Connected device companion apps that enable sending/receiving of SMS or calls", and "Device automation". All are subject to review — [Google Play SMS & Call Log permissions](https://support.google.com/googleplay/android-developer/answer/10208820)

### Inferences
- The app needs `SEND_SMS` only, not `READ_SMS`/`RECEIVE_SMS`. Asking for fewer permissions improves approval odds.
- Sideloaded APK: `SEND_SMS` is a normal runtime "dangerous" permission. The user grants it once, then `SmsManager.sendTextMessage` / `sendMultipartTextMessage` sends silently from the FGS. Include a Maps link `https://maps.google.com/?q=lat,lon` plus severity. Keep it under 160 chars or use multipart.
- Dual-path delivery recommended:
  - Path (a): device SMS. Works with no data, needs signal and SIM balance or an SMS pack.
  - Path (b): HTTPS to the backend → dashboard plus server SMS/WhatsApp.
  - Fire both in parallel. Dedupe by event ID on the backend.
- Indian telecom caveat (uncited): commercial server-side SMS in India needs TRAI DLT registration of sender ID and templates. That takes days, so plan it early or use device SMS for the demo.

### Gaps
- No public data found on approval rates or timelines for the safety/emergency SMS exception.
- DLT requirement noted from general knowledge, not sourced in this pass.

## 4. Location: background fused location, permissions, fast fix after crash

### Takeaway
Run the FGS with type `location` during the ride and keep a low-rate location stream. You then always have a fresh last fix, and `getCurrentLocation()` at the crash only needs to refine it. Grant `ACCESS_FINE_LOCATION` plus `ACCESS_BACKGROUND_LOCATION` if the FGS must start while the app is not visible.

### Cited Findings
- `getLastLocation()` is fast and cheap but "might be out of date, if no other clients have actively used location recently". It can return null if location is off, the device never got a fix, or Play services restarted — [Android: get last known location](https://developer.android.com/develop/sensors-and-location/location/retrieve-current)
- `getCurrentLocation()` "is the recommended way to get a fresh location", safer than managing `requestLocationUpdates()` yourself — [Android: get last known location](https://developer.android.com/develop/sensors-and-location/location/retrieve-current)
- Background location use must be core to the app's function and properly disclosed to users — [Android: get last known location](https://developer.android.com/develop/sensors-and-location/location/retrieve-current)
- A `location`-type FGS cannot be created from the background without `ACCESS_BACKGROUND_LOCATION` — [Android FGS types](https://developer.android.com/develop/background-work/services/fgs/service-types)

### Inferences
- Crash-time algorithm in the FGS:
  1. Take the cached fix from the ride stream (e.g. 5-10 s interval, `PRIORITY_HIGH_ACCURACY` or balanced).
  2. Send the alert immediately with that fix and its age/accuracy.
  3. Call `getCurrentLocation(PRIORITY_HIGH_ACCURACY)` with a ~10 s timeout and send a follow-up update.
  4. Stream location to the dashboard every 30 s until the dispatcher closes the incident.
- Start the 15 s cancel window and the location refresh at the same time. By the time the window ends, a fresh fix is usually ready.
- Also send the location trail (the last 60 s of fixes). Dispatchers use heading and speed to find a rider who slid off the road.

### Gaps
- No primary source on the Android 8+ background location throttling numbers ("a few times per hour") for non-FGS apps. Not fetched.
- No measured time-to-fix data for Indian urban/rural conditions.

## 5. Web Bluetooth / PWA option

### Takeaway
Not viable for the safety path. Chrome on Android supports Web Bluetooth, but iOS Safari has no support and no plans. A PWA cannot hold a BLE connection or send SMS with the screen off or the tab backgrounded. Use it only for a config/demo page.

### Cited Findings
- caniuse: Safari on iOS not supported through 26.5. Chrome for Android and Samsung Internet supported; Firefox Android not supported — [caniuse Web Bluetooth](https://caniuse.com/web-bluetooth)
- WebKit: "Not supported and no plan to support it in the near future". iOS workarounds are the userland extension WebBLE (iOS 26+) and the third-party Bluefy browser — [Web Bluetooth implementation status](https://github.com/WebBluetoothCG/web-bluetooth/blob/main/implementation-status.md)

### Inferences
- Browsers suspend background tabs and freeze pages when the screen is off. Web Bluetooth also needs a user gesture for `requestDevice()`, and the web has no SMS-send API. So it cannot meet "react within seconds with the screen off". (Inference: background-tab behaviour was not found in a primary source this pass.)
- Good use: a Web Bluetooth page on the laptop or dashboard to configure thresholds and show live IMU data during the demo.

### Gaps
- No primary source on Chrome Android Web Bluetooth behaviour in a backgrounded tab.

## 6. Recommended frameworks and GATT design

### Takeaway
Native Kotlin (Android) is the most reliable choice, because the BLE link must live in a native FGS anyway. Flutter's `flutter_blue_plus` runs inside the Flutter engine and does not support background on its own. Use NimBLE-Arduino on the ESP32.

### Cited Findings
- flutter_blue_plus connection logic lives inside the Flutter engine; full background support is out of scope for the plugin — [flutter_blue_plus issue #846](https://github.com/boskokg/flutter_blue_plus/issues/846)
- Workarounds: a native `connectedDevice` FGS plugin (ble_keeper), or general FGS plugins such as `flutter_foreground_task` that could host the BLE code. The latter's docs do not address BLE specifically — [ble_keeper](https://pub.dev/packages/ble_keeper); [flutter_foreground_task](https://pub.dev/packages/flutter_foreground_task)

### Inferences (engineering recommendations, not sourced in this pass)
- **App stack (Android-first):**
  - Kotlin, Jetpack Compose UI.
  - `CompanionDeviceManager` for pairing.
  - `LifecycleService` FGS (`connectedDevice|location`).
  - BLE library: Nordic Android-BLE-Library, or raw `BluetoothGatt` with an operation queue.
  - Location: `FusedLocationProviderClient`.
  - SMS: `SmsManager`.
  - Backend: OkHttp/Retrofit to FastAPI, with WorkManager as an offline retry queue.
- If the team only knows Flutter, use Flutter for the UI and write the FGS, BLE and SMS in Kotlin behind a platform channel. Do not run the BLE link in Dart.
- **ESP32 side:** NimBLE-Arduino rather than the Bluedroid `BLEDevice` library: smaller flash/RAM footprint, more stable. The ESP32-C3 has BLE only (no classic BT), which is fine here.
- **GATT design (custom 128-bit service `CrashGuard`):**
  - `ALERT` (notify + indicate, read). Payload: event_id (u32), state (0 = pre-alert/countdown, 1 = confirmed, 2 = cancelled), severity (u8), peak_g (u16), tilt (i16), timestamp (u32 uptime ms). Use **indicate** for confirmed alerts so the unit gets an ATT-level ack. Retry until acked.
  - `HEARTBEAT` (notify, every 5 s): unit status, battery %, armed flag.
  - `PHONE_ACK` (write): the phone writes back {event_id, stage}. Stages: 1 = received, 2 = SMS sent, 3 = server acked. The unit buzzer changes pattern on each stage, so the rider/bystander knows help was called.
  - `PHONE_HB` (write-without-response, every 5-10 s): lets the unit detect a dead phone or killed app.
  - `CONFIG` (read/write, encrypted): thresholds, cancel window length.
  - Security: LE Secure Connections bonding (Just Works is acceptable with no display; Passkey if a code is printed on the unit). Require encryption on `CONFIG` and `PHONE_ACK`. Use a whitelist of bonded phones.
  - Connection parameters: interval ~100-500 ms and supervision timeout ~4-6 s. A dropped link is then detected fast at low power.
- Send the pre-alert at countdown start, not at the end. The phone can then start its own countdown UI, fetch location and wake the radio during the 15 s window.

### Gaps
- No library-maintainer docs fetched for NimBLE-Arduino, Nordic Android-BLE-Library, react-native-ble-plx or flutter_reactive_ble background behaviour.

## 7. Phone-unavailable failure modes (dead, broken in crash, out of range, app killed)

### Takeaway
Commercial tethered sensors (Quin, Specialized ANGi, Livall, Tocsen) do not solve the phone-dead case. They simply fail to alert, though Quin stores crash data on the sensor. This is the main architectural weakness of a tether design, and a strong argument for adding the SIM module later.

### Cited Findings
- Quin: "An active phone connection and reception are required to send crash alerts". With no reception, crash data is stored on the device. It uses phone GPS (no GPS of its own) and has a 10 s cancel countdown — [Quin FAQ (Lumos support)](https://support.lumoshelmet.co/hc/en-us/articles/27409937868183-FAQ-List-for-Quin) (summarised via search snippet; direct page fetch returned 403)
- Specialized ANGi: the sensor alerts the Ride app over Bluetooth. The app runs the countdown and sends the text. A ride must be in progress in the app and the phone in range — [Specialized ANGi FAQ](https://support.specialized.com/home/angi/topics/faqs); [DC Rainmaker review](https://dcrainmaker.com/2018/11/specialized-helmet-sensor.html)
- Livall: helmet fall detection sends SOS with GPS location to contacts preset in the LIVALL app, with a 90 s cancel window — [Halfords EVO21 listing](https://www.halfords.com/cycling/bike-helmets/adult-bike-helmets/livall-evo21-smart-leisure-helmet-536262.html?includeFitting=false)
- Tocsen: sensor alarm, then the phone asks the rider; if no answer, the alarm goes to emergency contacts and nearby Tocsen community users via the app — [Tocsen App Store listing](https://apps.apple.com/app/tocsen/id1478508378)
- Phone-only crash apps state their limits: OtoZen needs the phone on, location "Always" and a stable cellular network — [OtoZen FAQ](https://otozen.helpshift.com/hc/faq/235-why-a-crash-may-not-be-detected/). Life360 needs >20% battery and power saving off — [Life360](https://www.life360.com/?p=31678)

### Inferences
- Unit-side mitigations (all software, possible with the current hardware):
  1. **Heartbeat-loss warning:** when the phone heartbeat is missing for more than 30 s while armed, sound a distinct buzzer/LED pattern: "not protected". Prevents silent failure, the most important fix.
  2. **Store-and-forward:** keep crash events (IMU window, timestamp, severity) in NVS/flash. Deliver them when any bonded phone reconnects. Useful for insurance and analytics, not for rescue.
  3. **Loud local SOS:** after an unacked confirmed alert, run a continuous high-volume buzzer pattern (+ LED strobe if added) to attract bystanders. Print a QR code or sticker on the unit: "If beeping, call 112 / scan for owner contacts".
  4. **Multi-phone bonding:** bond a pillion's or co-driver's phone too. The unit indicates to whichever phone is connected or advertising. Also advertise an emergency flag in BLE adverts (manufacturer data), so any phone running the app nearby can relay it. Tocsen already does this kind of community alerting at app level.
  5. **ESP32 Wi-Fi fallback:** if a known Wi-Fi network or the phone's hotspot is reachable, POST directly to the backend. Rarely useful on the road, but cheap to add, and it reuses the existing demo code.
  6. **Pre-alert early:** send the pre-alert at countdown start. If the phone dies mid-countdown, the server already has an "unconfirmed" event, and the dashboard can flag "lost contact after impact".
- Phone-side mitigation: a dead-man's switch on the server. The app sends a "ride active" ping every N minutes. If a pre-alert arrives and then pings stop, the dashboard escalates.
- Hardware takeaway for later: a SIM module (e.g. A7670/SIM7600 4G with GNSS) removes the single point of failure. The tether stays a cheap tier.

### Gaps
- Tocsen and Livall behaviour when the phone is dead is not documented in sources found.
- No data on how often phones are destroyed or ejected in Indian two-wheeler crashes.

## 8. Prior art: commercial products, OS crash detection, India

### Takeaway
Every aftermarket helmet/bike sensor found is phone-tethered, with the same failure mode. OEM EV scooter crash alerts (Ather, TVS) use the vehicle's own built-in connectivity. Pixel car crash detection is available in India but needs a SIM, car context and a Pixel phone, so it does not cover most Indian two-wheeler riders.

### Cited Findings
- Pixel Car Crash Detection added India in Oct 2023 (20 countries then). Pixel 4a+ only. Needs a SIM and only works in the SIM's country. Calls 112 in India — [91mobiles](https://www.91mobiles.com/hub/google-pixels-car-crash-detection-available-india/amp/); [Pixel support](https://support.google.com/pixelphone/answer/7055029?hl=en-IN); [9to5Google](https://9to5google.com/2023/10/31/google-pixel-car-crash-detection-new-countries/)
- Apple Crash Detection on iPhone/Watch calls emergency services automatically after a countdown if the user does not respond — [Apple support](https://support.apple.com/en-mk/104959)
- Ather (Atherstack OTA): automatic crash detection shares live location with emergency contacts and separates minor from major crashes. "Fall Safe" cuts motor power on a fall — [Ather OTA updates](https://www.atherenergy.com/ota-updates); [NewsBytes](https://www.newsbytesapp.com/news/auto/atherstack-7-0-debuts-with-ai-powered-pothole-alerts-on-ather-scooters/story)
- TVS iQube SmartXonnect: emergency contacts receive messages automatically when the vehicle detects a crash or fall. TVS Orbiter "Crash & Fall Alert" sends an instant SMS with location — [TVS iQube SmartXonnect](https://tvsmotor.com/electric-scooters/tvs-iqube/smartxonnect-details); [TVS Orbiter safety](https://www.tvsmotor.com/electric-scooters/tvs-orbiter/safety-overview)
- Ola: only fall/tow alerts *to the rider* found (Roadster), not emergency contacts — [DriveSpark 2026](https://www.drivespark.com/two-wheelers/2026/ai-driven-electric-two-wheelers-india-revolt-matter-tvs-ola-ultraviolette-081553.html)
- Quin tech is licensed to Lumos, ABUS and others. MIPS acquired a 25% stake in Quin technology — [Cycling Weekly](https://www.cyclingweekly.com/products/mips-looks-to-broaden-its-appeal-with-crash-sensor-acquisition)

### Inferences
- Positioning for the pitch: OEM crash alerts exist only on new premium EVs (Ather/TVS). India's large base of ICE two-wheelers and older vehicles has no crash alerting. Phone-only detection (Pixel/iPhone) misses most riders: Pixel's India share is small, iPhone needs a recent model, and both are tuned for cars. A ₹500-1000 retrofit unit plus a phone tether fills that gap, with a clear upgrade path to a SIM tier.
- Unique angle vs. Western helmet sensors: dispatcher dashboard integration (emergency care theme), not only family SMS.

### Gaps
- 112 India app SOS features (panic button, location sharing to ERSS) not researched in this pass. Check the 112 India app listing and ERSS docs for any API or integration path. Most likely there is no public API.
- Indian aftermarket crash-sensor startups not found in this pass.
- ANGEL helmet sensor (Germany) not covered: search returned no results.
- Pixel crash detection country list may have grown since 2023. Re-check the Google support page.
