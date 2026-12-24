// Phone link over Bluetooth LE (Nordic UART Service, text lines). Starter build only (CS_PHONE_LINK).
// The phone gives the board what the starter kit lacks: position, speed, real time, and a way to send alerts
// (HTTP over mobile data and a real SMS). Protocol, one line each, "\n"-terminated:
//   board -> phone  S,<state>,<boot>,<pending>        status, every 2 s
//                   A,<CS1 SMS text>                  alert to deliver; repeated on each retry until acked
//   phone -> board  P,<epoch>,<lat>,<lon>,<acc_m>,<speed_kmh>   fix and time (speed -1 = unknown)
//                   K,<event_id>                      alert delivered (posted to the dashboard or sent by SMS)
// UNTESTED ON REAL HARDWARE.
#pragma once
#ifdef CS_PHONE_LINK
#include <cstdint>

namespace phone {
void begin(const char* device_id);
void poll();                                    // comms task: read lines from the phone
bool connected();
// A fix from the phone no older than max_age_s. Speed is NAN when the phone does not know it.
bool fix(double* lat, double* lon, double* speed_kmh, double* age_s, double max_age_s = 5.0);
// True once the phone acked this event; otherwise (re)sends it and returns false.
bool deliver(const char* event_id, const char* sms_text);
void status(const char* state, uint32_t boot, int pending);
}  // namespace phone
#endif
