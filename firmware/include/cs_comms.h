// Alert payload (JSON), compact SMS and retry outbox.
// Mirrors sim/crashsense/payload.py, sms.py and outbox.py. Hardware-free.
#pragma once
#include <cstddef>
#include <cstdint>

#include "cs_detector.h"

namespace cs {

struct AlertMsg {
  char event_id[9];
  char device_id[24];
  long epoch;
  ProfileId profile;
  Severity severity;
  AlertData d;
};

uint32_t crc32(const uint8_t* data, size_t n);
uint16_t crc16Ccitt(const uint8_t* data, size_t n);
void makeEventId(const char* device_id, long epoch, char out[9]);
// Unique id when the clock may not be real: crc32("<device_id>:<epoch>:b<boot>:s<seq>").
// boot = power-on counter kept in flash, seq = alert number since boot. Mirrors payload.event_id(boot=, seq=).
void makeEventIdEx(const char* device_id, long epoch, uint32_t boot, uint32_t seq, char out[9]);
AlertMsg makeAlertMsg(const Event& alert, ProfileId profile, const char* device_id, long epoch);
AlertMsg makeAlertMsg(const Event& alert, ProfileId profile, const char* device_id, long epoch, uint32_t boot,
                      uint32_t seq);

// Returns the string length, or -1 if it did not fit.
int encodeSms(const AlertMsg& m, char* out, size_t cap);
int buildJson(const AlertMsg& m, char* out, size_t cap);

typedef bool (*SendHttpFn)(const AlertMsg& m);
typedef bool (*SendSmsFn)(const char* text);
typedef bool (*SaveFn)();   // write saveBlob() to flash; true if it was stored

class Outbox {
 public:
  static constexpr int CAP = 8;
  bool enqueue(const AlertMsg& m, double now);
  void tick(double now, SendHttpFn http, SendSmsFn sms);
  int pending() const;
  // Persistence (the firmware stores this blob in NVS so queued alerts survive a reset).
  void flush(SaveFn save) { if (dirty_ && save()) dirty_ = false; }   // stays dirty if the write failed
  // Save, THEN send, then save the result: a power cut during a slow send cannot lose an alert.
  void service(double now, SendHttpFn http, SendSmsFn sms, SaveFn save) { flush(save); tick(now, http, sms); flush(save); }
  size_t blobSize() const { return sizeof items_; }
  void saveBlob(void* out) const;
  bool restoreBlob(const void* in, size_t n);   // due times reset to 0: retried at once after boot

 private:
  struct Item {
    bool used = false, done = false, sms_ok = false;
    AlertMsg msg;
    int http_fail = 0, sms_fail = 0;
    double http_due = 0, sms_due = 0;
  };
  Item items_[CAP];
  char seen_[16][9] = {};
  int n_seen_ = 0;
  bool dirty_ = false;
};

}  // namespace cs
