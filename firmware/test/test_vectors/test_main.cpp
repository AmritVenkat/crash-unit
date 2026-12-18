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

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_classify_boundaries);
  RUN_TEST(test_all_vectors);
  return UNITY_END();
}
