// Copy to device_config.h (git-ignored) and fill in. main.cpp falls back to these
// placeholders if device_config.h is missing, so the firmware still builds.
#pragma once
#define CS_DEVICE_ID "CU-0001"
#ifdef CS_STARTER
#define CS_PROFILE cs::TWO_WHEELER    // bench demo: tip the board past 60 deg and leave it still
#else
#define CS_PROFILE cs::CAR            // cs::TWO_WHEELER, cs::CAR or cs::TRUCK
#endif
#define CS_ALERT_URL "http://YOUR-SERVER:8000/api/incidents"
#define CS_SMS_NUMBER "+910000000000"  // dispatcher SMS gateway number (placeholder)

// Starter kit only (pio run -e starter): Wi-Fi instead of the 4G modem.
// Your laptop's LAN IP goes in CS_ALERT_URL and CS_SMS_SIM_URL (run `ipconfig`, use the IPv4 address).
#define CS_WIFI_SSID "YOUR-WIFI"
#define CS_WIFI_PASS "YOUR-WIFI-PASSWORD"
#define CS_SMS_SIM_URL "http://YOUR-SERVER:8000/api/sms"  // SIMULATED SMS gateway on the dashboard
#define CS_TELEMETRY_URL "http://YOUR-SERVER:8000/api/telemetry"  // starter heartbeat (twin, /lab)
// Optional: per-device key for signed alerts (dashboard CS_DEVICE_AUTH=warn|enforce).
// Make one with: python -m dashboard.security new-device <device_id>   (device_id must match CS_DEVICE_ID)
// #define CS_DEVICE_KEY "64 hex characters"
