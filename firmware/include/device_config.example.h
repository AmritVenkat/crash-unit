// Copy to device_config.h (git-ignored) and fill in. main.cpp falls back to these
// placeholders if device_config.h is missing, so the firmware still builds.
#pragma once
#define CS_DEVICE_ID "CU-0001"
#define CS_PROFILE cs::CAR            // cs::TWO_WHEELER, cs::CAR or cs::TRUCK
#define CS_ALERT_URL "http://YOUR-SERVER:8000/api/incidents"
#define CS_SMS_NUMBER "+910000000000"  // dispatcher SMS gateway number (placeholder)
