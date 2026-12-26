// Replays tests/vectors/*.csv (made by tests/gen_vectors.py) through the C++ detector
// and checks that it gives the same events as the Python reference.
// Run: python tests/gen_vectors.py && (cd firmware && pio test -e native)
#include <unity.h>

#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <sstream>
#include <string>
#include <vector>

#include "cs_comms.h"
#include "cs_detector.h"

using namespace cs;

static std::string vec_dir() {
  const char* env = std::getenv("CS_VECTORS");
  return env ? std::string(env) : std::string("../tests/vectors");
}

struct Expected {
  std::string kind, severity;
  double t;
  int impacts;
  char direction;
  double dv, peak;
  unsigned flags;
  int prebuffer_len;
};

static const char* kindName(Kind k) {
  return k == Kind::ALERT ? "ALERT" : (k == Kind::PRE_ALERT ? "PRE_ALERT" : "CANCELLED");
}

static std::vector<std::string> split(const std::string& s) {
  std::vector<std::string> out;
  std::stringstream ss(s);
  std::string item;
  while (std::getline(ss, item, ',')) out.push_back(item);
  return out;
}

static double num(const std::string& s) { return s == "nan" ? NAN : std::strtod(s.c_str(), nullptr); }

static ProfileId profileId(const std::string& p) {
  if (p == "two_wheeler") return TWO_WHEELER;
  if (p == "truck") return TRUCK;
  return CAR;
}

static int g_vectors = 0;

static void run_vector(const std::string& name, const std::string& profile) {
  char msg[256];
  std::ifstream exp_f(vec_dir() + "/" + name + ".expected");
  TEST_ASSERT_TRUE_MESSAGE(exp_f.good(), ("missing " + name + ".expected").c_str());
  std::vector<Expected> exp;
  std::string line;
  std::getline(exp_f, line);
  while (std::getline(exp_f, line)) {
    if (line.empty()) continue;
    auto v = split(line);
    Expected e{v[0], v[2], num(v[1]), std::atoi(v[3].c_str()), v[4][0], num(v[5]), num(v[6]),
               (unsigned)std::atoi(v[7].c_str()), std::atoi(v[8].c_str())};
    exp.push_back(e);
  }

  static Detector* det = nullptr;  // large object: keep off the stack
  delete det;
  det = new Detector(profileId(profile));
  std::ifstream csv(vec_dir() + "/" + name + ".csv");
  TEST_ASSERT_TRUE(csv.good());
  std::getline(csv, line);
  std::vector<Event> got;
  Event buf[4];
  while (std::getline(csv, line)) {
    auto v = split(line);
    if (v.size() < 16) continue;
    Sample s{num(v[0]), num(v[1]), num(v[2]), num(v[3]), num(v[4]), num(v[5]), num(v[6]),
             num(v[7]), num(v[8]), num(v[9]), num(v[10]), num(v[11]), num(v[12]), num(v[13]),
             num(v[14]) != 0.0};
    int btn = std::atoi(v[15].c_str());
    if (btn == 1) for (int i = 0, n = det->pressCancel(s.t, buf); i < n; i++) got.push_back(buf[i]);
    if (btn == 2) for (int i = 0, n = det->pressSos(s.t, buf); i < n; i++) got.push_back(buf[i]);
    for (int i = 0, n = det->step(s, buf); i < n; i++) got.push_back(buf[i]);
  }

  std::snprintf(msg, sizeof msg, "%s: event count C++ %zu vs Python %zu", name.c_str(), got.size(), exp.size());
  TEST_ASSERT_EQUAL_MESSAGE(exp.size(), got.size(), msg);
  for (size_t i = 0; i < exp.size(); i++) {
    const Expected& e = exp[i];
    const Event& g = got[i];
    std::snprintf(msg, sizeof msg, "%s event %zu (%s)", name.c_str(), i, e.kind.c_str());
    TEST_ASSERT_EQUAL_STRING_MESSAGE(e.kind.c_str(), kindName(g.kind), msg);
    TEST_ASSERT_DOUBLE_WITHIN_MESSAGE(1.5 / FS, e.t, g.t, msg);
    if (e.kind == "ALERT") {
      TEST_ASSERT_EQUAL_STRING_MESSAGE(e.severity.c_str(), severityName(g.severity), msg);
      TEST_ASSERT_EQUAL_INT_MESSAGE(e.impacts, g.data.impacts, msg);
      TEST_ASSERT_EQUAL_CHAR_MESSAGE(e.direction, g.data.direction, msg);
      TEST_ASSERT_DOUBLE_WITHIN_MESSAGE(0.05, e.dv, g.data.delta_v_kmh, msg);
      TEST_ASSERT_DOUBLE_WITHIN_MESSAGE(0.05, e.peak, g.data.peak_g, msg);
      TEST_ASSERT_EQUAL_HEX_MESSAGE(e.flags, g.data.flags, msg);
      TEST_ASSERT_EQUAL_INT_MESSAGE(e.prebuffer_len, g.data.prebuffer_len, msg);
    }
  }
  // SMS must be byte-identical to the Python encoder
  std::ifstream sms_f(vec_dir() + "/" + name + ".sms");
  std::string want;
  for (const Event& g : got) {
    if (g.kind != Kind::ALERT) continue;
    TEST_ASSERT_TRUE(static_cast<bool>(std::getline(sms_f, want)));
    AlertMsg m = makeAlertMsg(g, profileId(profile), "CU-0001", 1797000000L + (long)std::floor(g.t));
    char text[170];
    int n = encodeSms(m, text, sizeof text);
    TEST_ASSERT_TRUE(n > 0 && n <= 160);
    std::snprintf(msg, sizeof msg, "%s SMS", name.c_str());
    TEST_ASSERT_EQUAL_STRING_MESSAGE(want.c_str(), text, msg);
    char json[1024];
    TEST_ASSERT_TRUE(buildJson(m, json, sizeof json) > 0);
  }
  g_vectors++;
}

static void test_all_vectors() {
  std::ifstream idx(vec_dir() + "/index.txt");
  TEST_ASSERT_TRUE_MESSAGE(idx.good(), "tests/vectors/index.txt missing: run python tests/gen_vectors.py");
  std::string name, profile;
  while (idx >> name >> profile) run_vector(name, profile);
  TEST_ASSERT_GREATER_THAN(10, g_vectors);
  std::printf("C++ detector matched Python on %d vectors\n", g_vectors);
}

static void test_classify_boundaries() {
  TEST_ASSERT_EQUAL(Severity::RED, classify(5, 30, false, 1, false, false));
  TEST_ASSERT_EQUAL(Severity::YELLOW, classify(5, 29.9, false, 1, false, false));
  TEST_ASSERT_EQUAL(Severity::RED, classify(5, 20, false, 2, false, false));
  TEST_ASSERT_EQUAL(Severity::YELLOW, classify(3, 2, false, 1, false, true));
  TEST_ASSERT_EQUAL(Severity::GREEN, classify(0, 0, false, 0, true, false));
}

static int g_http_calls, g_sms_calls;
static double g_http_times[16];
static int g_http_n;
static double g_now;
static bool http_fail(const AlertMsg&) {
  if (g_http_n < 16) g_http_times[g_http_n++] = g_now;
  g_http_calls++;
  return false;
}
static bool sms_ok(const char* text) {
  g_sms_calls++;
  return std::strncmp(text, "CS1;", 4) == 0;
}

static void test_outbox_schedule_matches_python() {
  Outbox ob;
  AlertMsg m{};
  std::snprintf(m.event_id, 9, "abcd1234");
  m.d.direction = 'F';
  m.d.lat = NAN;
  m.d.fix_age_s = NAN;
  TEST_ASSERT_TRUE(ob.enqueue(m, 0));
  TEST_ASSERT_FALSE(ob.enqueue(m, 0));  // duplicate suppressed
  for (int t = 0; t < 200; t++) {
    g_now = t;
    ob.tick(t, http_fail, sms_ok);
  }
  const double want[] = {0, 5, 15, 35, 75, 135};
  for (int i = 0; i < 6; i++) TEST_ASSERT_EQUAL_DOUBLE(want[i], g_http_times[i]);
  TEST_ASSERT_EQUAL_INT(1, g_sms_calls);
}

static void test_event_id_matches_python() {
  char id[9];
  makeEventId("CU-0001", 1797000000L, id);
  // python: f"{zlib.crc32(b'CU-0001:1797000000'):08x}"
  TEST_ASSERT_EQUAL_STRING("003e1905", id);
}

static void test_event_id_with_boot_and_seq_matches_python() {
  char id[9];
  // python: event_id("CG-1A2B3C", 12, boot=7, seq=1) and event_id("CU-0001", 1797000031, boot=42, seq=3)
  makeEventIdEx("CG-1A2B3C", 12L, 7, 1, id);
  TEST_ASSERT_EQUAL_STRING("1878e9bc", id);
  makeEventIdEx("CU-0001", 1797000031L, 42, 3, id);
  TEST_ASSERT_EQUAL_STRING("d529c872", id);
}

// Power-loss drill: "flash" is what survives; the outbox object is what a reset destroys.
static Outbox* g_ob;
static unsigned char g_flash[sizeof(Outbox)];
static char g_order[16];
static int g_n_order;
static bool g_flash_ok;
static bool flash_save() {
  g_order[g_n_order++] = g_flash_ok ? 'S' : 'x';
  if (g_flash_ok) g_ob->saveBlob(g_flash);
  return g_flash_ok;
}
static bool http_fail_logged(const AlertMsg&) { g_order[g_n_order++] = 'H'; return false; }
static bool http_ok_logged(const AlertMsg&) { g_order[g_n_order++] = 'H'; return true; }

static void test_outbox_saves_before_it_sends_and_recovers() {
  AlertMsg m = {};
  std::snprintf(m.event_id, sizeof m.event_id, "abcd1234");
  Outbox a;
  g_ob = &a;
  g_flash_ok = true;
  std::memset(g_order, 0, sizeof g_order);
  g_n_order = 0;
  a.enqueue(m, 100);
  a.service(100, http_fail_logged, sms_ok, flash_save);
  TEST_ASSERT_EQUAL_STRING("SH", g_order);              // saved first, then sent
  Outbox b;                                             // power lost: only the flash copy is left
  g_ob = &b;
  TEST_ASSERT_TRUE(b.restoreBlob(g_flash, b.blobSize()));
  TEST_ASSERT_EQUAL_INT(1, b.pending());
  b.service(0, http_ok_logged, sms_ok, flash_save);     // retried at once after boot
  TEST_ASSERT_EQUAL_STRING("SHHS", g_order);            // sent, then the ack is saved
  Outbox c;
  TEST_ASSERT_TRUE(c.restoreBlob(g_flash, c.blobSize()));
  TEST_ASSERT_EQUAL_INT(0, c.pending());                // delivered alerts do not come back
}

static void test_outbox_sends_even_if_flash_fails() {
  AlertMsg m = {};
  std::snprintf(m.event_id, sizeof m.event_id, "abcd1234");
  Outbox a;
  g_ob = &a;
  g_flash_ok = false;
  std::memset(g_order, 0, sizeof g_order);
  g_n_order = 0;
  a.enqueue(m, 0);
  a.service(0, http_fail_logged, sms_ok, flash_save);
  TEST_ASSERT_EQUAL_STRING("xHx", g_order);             // still sent, and the save is tried again
}

static void test_outbox_blob_round_trip() {
  Outbox a, b;
  AlertMsg m = {};
  std::snprintf(m.event_id, sizeof m.event_id, "abcd1234");
  std::snprintf(m.device_id, sizeof m.device_id, "CU-0001");
  TEST_ASSERT_TRUE(a.enqueue(m, 0));
  static unsigned char blob[sizeof(Outbox)];
  a.saveBlob(blob);
  TEST_ASSERT_TRUE(b.restoreBlob(blob, a.blobSize()));
  TEST_ASSERT_EQUAL_INT(1, b.pending());
  TEST_ASSERT_FALSE(b.enqueue(m, 1));                 // restored ids still dedupe
  TEST_ASSERT_FALSE(b.restoreBlob(blob, a.blobSize() - 1));
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_classify_boundaries);
  RUN_TEST(test_all_vectors);
  RUN_TEST(test_outbox_schedule_matches_python);
  RUN_TEST(test_event_id_matches_python);
  RUN_TEST(test_event_id_with_boot_and_seq_matches_python);
  RUN_TEST(test_outbox_blob_round_trip);
  RUN_TEST(test_outbox_saves_before_it_sends_and_recovers);
  RUN_TEST(test_outbox_sends_even_if_flash_fails);
  return UNITY_END();
}
