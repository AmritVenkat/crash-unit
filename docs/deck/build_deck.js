// Builds docs/deck.pptx (CrashGuard hackathon deck). Generated, not hand-edited.
//   cd docs/deck && npm install && node build_deck.js
// Optional: PPTX_APPLY_THEME=<pptx skill>/scripts/apply_theme.js writes the theme colours into the file.
// Numbers come from data/ml/metrics.json, docs/RESULTS.md, hardware/BOM.md and sim/twin (see notes per slide).
"use strict";
const path = require("path");
const fs = require("fs");
const pptxgen = require("pptxgenjs");

const ROOT = path.resolve(__dirname, "..", "..");
const IMG = (f) => path.join(ROOT, "docs", "img", f);
const OUT = path.join(ROOT, "docs", "deck.pptx");
const ML = JSON.parse(fs.readFileSync(path.join(ROOT, "data", "ml", "metrics.json"), "utf8"));

// Mission-control palette, same as the dashboard (dashboard/static/twin/twin.css)
const THEME = {
  name: "CrashGuard",
  headFontFace: "Calibri",
  bodyFontFace: "Calibri",
  colors: {
    dk1: "0B111B",   // slide background
    lt1: "E8EEF7",   // main text
    dk2: "151E2D",   // card surface
    lt2: "93A0B5",   // muted text
    accent1: "6EA8FE", // signal blue (the one accent)
    accent2: "2FD195", // ok
    accent3: "F5B53D", // warning / cancel window
    accent4: "F2555A", // critical
    accent5: "A78BFA", // to hospital / SOS
    accent6: "FF7A45", // severe
    hlink: "6EA8FE",
    folHlink: "A78BFA",
  },
};
const HEX = THEME.colors;
const MONO = "Consolas";

const pres = new pptxgen();
pres.layout = "LAYOUT_16x9";   // 10 x 5.625 in
pres.theme = { headFontFace: THEME.headFontFace, bodyFontFace: THEME.bodyFontFace };
pres.title = "CrashGuard: crash detection, severity and nearest-ambulance dispatch";
pres.subject = "IIT Madras Road Safety Hackathon 2027, Theme 3";
const C = pres.SchemeColor;
const BG = C.text1, FG = C.background1, CARD = C.text2, MUTED = C.background2;

// ---------------------------------------------------------------- layouts
pres.defineSlideMaster({
  title: "TITLE",
  background: { color: BG },
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: 0.6, y: 1.0, w: 4.6, h: 1.25, fontSize: 40, bold: true, align: "left",
      color: FG, fontFace: THEME.headFontFace, valign: "bottom", margin: 0 }, text: "Title" } },
    { placeholder: { options: { name: "body", type: "body", x: 0.6, y: 2.35, w: 4.4, h: 1.2, fontSize: 18, align: "left",
      color: MUTED, valign: "top", margin: 0 }, text: "Subtitle" } },
  ],
});
pres.defineSlideMaster({
  title: "CONTENT",
  background: { color: BG },
  margin: [0.5, 0.5, 0.6, 0.5],
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: 0.5, y: 0.35, w: 9.0, h: 0.6, fontSize: 24, bold: true, align: "left",
      color: FG, fontFace: THEME.headFontFace, valign: "middle", margin: 0 }, text: "Title" } },
    { text: { text: "CrashGuard  |  IIT Madras Road Safety Hackathon 2027, Theme 3", options: { x: 0.5, y: 5.2, w: 6, h: 0.25,
      fontSize: 9, color: MUTED, margin: 0 } } },
  ],
  slideNumber: { x: 9.0, y: 5.2, w: 0.5, h: 0.25, fontSize: 9, color: MUTED, align: "right", margin: 0 },
});

// ---------------------------------------------------------------- helpers
const txt = (s, t, o) => s.addText(t, Object.assign({ isTextBox: true, fontSize: 14, color: FG, margin: 0, valign: "top" }, o));
const card = (s, x, y, w, h, name, fill = CARD) => s.addShape(pres.shapes.ROUNDED_RECTANGLE,
  { x, y, w, h, rectRadius: 0.1, fill: { color: fill }, line: { color: fill }, objectName: name });
const SRC = (s, t) => txt(s, t, { x: 0.5, y: 4.85, w: 9.0, h: 0.3, fontSize: 9, color: MUTED });
const shot = (s, file, x, y, w, ratio, name, alt) => {
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: x - 0.04, y: y - 0.04, w: w + 0.08, h: w * ratio + 0.08, rectRadius: 0.08,
    fill: { color: CARD }, line: { color: "2A3850", width: 1 }, objectName: `${name} frame` });
  s.addImage({ path: IMG(file), x, y, w, h: w * ratio, objectName: name, altText: alt });
};
const dot = (s, x, y, d, color, label, name) => {
  s.addShape(pres.shapes.OVAL, { x, y, w: d, h: d, fill: { color }, line: { color }, objectName: name });
  if (label) txt(s, label, { x, y, w: d, h: d, align: "center", valign: "middle", fontSize: 13, bold: true, color: BG });
};
const pct = (v) => `${(v * 100).toFixed(1)}%`;
let s;

// ---------------------------------------------------------------- 1. title
pres.addSection({ title: "Intro" });
s = pres.addSlide({ masterName: "TITLE", sectionTitle: "Intro" });
s.addText("CrashGuard", { placeholder: "title" });
s.addText("A crash unit that tells the dispatcher how bad it is, and sends the nearest ambulance", { placeholder: "body" });
txt(s, "Status: software and digital twin built and tested in simulation and on one public fall dataset. Physical unit not yet built.",
  { x: 0.6, y: 3.75, w: 4.3, h: 0.7, fontSize: 12, color: C.accent3 });
txt(s, "IIT Madras Road Safety Hackathon 2027  |  Theme 3, emergency care", { x: 0.6, y: 4.95, w: 4.5, h: 0.3, fontSize: 11, color: MUTED });
shot(s, "twin-admin.png", 5.35, 1.0, 4.25, 900 / 1600, "control room screenshot",
  "CrashGuard control room: incident list, live map of Chennai with an ambulance route, and the detection chain of the selected crash");
s.addNotes("Theme 3, emergency care. One line: the unit detects a crash, grades how bad it is, gives the occupant 10 to 15 seconds to cancel, then the control room sends the nearest free ambulance to the right hospital. Say the status line out loud: no physical unit has been built yet. Everything you will see runs on a digital twin.");

// ---------------------------------------------------------------- 2. problem
pres.addSection({ title: "Problem" });
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Problem" });
s.addText("Most road deaths happen where nobody sees the crash", { placeholder: "title" });
[["1.73 lakh", "road deaths in India in 2023", C.accent4], ["45%", "of them two-wheeler riders", FG], ["68%", "in rural areas", FG]].forEach(([n, l, col], i) => {
  const x = 0.5 + i * 3.07;
  card(s, x, 1.3, 2.86, 2.0, `stat ${i + 1}`);
  txt(s, n, { x: x + 0.3, y: 1.6, w: 2.5, h: 0.8, fontSize: 34, bold: true, color: col, fontFace: MONO });
  txt(s, l, { x: x + 0.3, y: 2.5, w: 2.4, h: 0.6, fontSize: 15, color: MUTED });
});
txt(s, "A solo fall at night or a truck rollover on a district road can go unreported until someone passes by. When the call does come, the dispatcher still does not know how bad it is, or which ambulance is closest.",
  { x: 0.5, y: 3.6, w: 9.0, h: 0.9, fontSize: 15 });
SRC(s, "Source: MoRTH, Road Accidents in India 2023, as reported by ThePrint and Vikaspedia (2025). Team to confirm against the MoRTH PDF.");
s.addNotes("The problem is not only the crash, it is the delay and the blind dispatch. Rural crashes and solo two-wheeler falls are where minutes are lost.");

// ---------------------------------------------------------------- 3. how it works
pres.addSection({ title: "Solution" });
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Solution" });
s.addText("From impact to ambulance in six steps", { placeholder: "title" });
const steps = [
  ["Detect", "Chassis IMU, filtered, gravity removed, speed gate", C.accent4],
  ["Confirm", "Second accelerometer must agree before the airbag fires", C.accent3],
  ["Grade", "ML model: crash or look-alike, severity 0 to 100", C.accent1],
  ["Cancel", "Buzzer and LED; occupant can cancel a false alarm", C.accent3],
  ["Alert", "eCall-shaped message over 4G, SMS if data fails", C.accent4],
  ["Dispatch", "Nearest free ambulance by ETA, right hospital class", C.accent2],
];
steps.forEach(([h, d, col], i) => {
  const x = 0.5 + i * 1.52;
  card(s, x, 1.35, 1.38, 2.75, `step ${i + 1}`);
  dot(s, x + 0.47, 1.55, 0.44, col, String(i + 1), `step ${i + 1} number`);
  txt(s, h, { x: x + 0.12, y: 2.15, w: 1.14, h: 0.35, fontSize: 15, bold: true, align: "center" });
  txt(s, d, { x: x + 0.12, y: 2.55, w: 1.14, h: 1.45, fontSize: 11, color: MUTED, align: "center" });
});
txt(s, "One detection logic, two implementations: a Python reference and the ESP32 firmware give the same events and a byte-identical SMS on 19 shared test scenarios.",
  { x: 0.5, y: 4.3, w: 9.0, h: 0.5, fontSize: 13, color: MUTED });
s.addNotes("Walk the chain left to right. The cancel window is 15 seconds on the unit's firmware and shortened to 10 seconds in the live demo so judges see the full chain quickly.");

// ---------------------------------------------------------------- 4. control room
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Solution" });
s.addText("The control room sees severity, the chain and a live route", { placeholder: "title" });
shot(s, "twin-admin.png", 0.5, 1.15, 6.1, 900 / 1600, "control room screenshot",
  "Control room: open incidents, cancel-window count, free ambulances, an incident list with severity stripes, a live map with the ambulance route, and the detection timeline");
const cr = [
  ["Incident list", "Severity colour, status, ambulance and live ETA. Filter by status or city."],
  ["Live map", "Pulsing active crashes. Route from the ambulance to the crash, then to the hospital."],
  ["Detection chain", "Every step from impact to handover, timed in milliseconds."],
];
cr.forEach(([h, d], i) => {
  const y = 1.15 + i * 1.18;
  card(s, 6.9, y, 2.6, 1.04, `callout ${i + 1}`);
  txt(s, h, { x: 7.08, y: y + 0.12, w: 2.3, h: 0.3, fontSize: 14, bold: true, color: C.accent1 });
  txt(s, d, { x: 7.08, y: y + 0.44, w: 2.3, h: 0.56, fontSize: 11, color: MUTED });
});
SRC(s, "Live at /admin. Every value comes from virtual sensors unless an ESP32 is connected; one header indicator says which.");
s.addNotes("Demo this live if possible: press Simulate crash, show the amber cancel window, then the dispatch and the route line moving.");

// ---------------------------------------------------------------- 5. vehicle view
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Solution" });
s.addText("The occupant sees one clear state and one big button", { placeholder: "title" });
shot(s, "twin-unit.png", 0.5, 1.15, 5.7, 900 / 1440, "vehicle view screenshot",
  "Vehicle view: red banner Help is on the way, ambulance 18 min away, top-down cabin with the driver unbelted and the airbag deployed, motion, position and power panels");
const states = [
  [C.accent2, "All OK", "Unit armed, belts and network at a glance"],
  [C.accent3, "Crash detected", "Countdown ring and a large cancel button"],
  [C.accent4, "Help is on the way", "Ambulance, ETA in minutes, hospital"],
];
states.forEach(([col, h, d], i) => {
  const y = 1.2 + i * 0.95;
  dot(s, 6.55, y + 0.05, 0.3, col, "", `state ${i + 1}`);
  txt(s, h, { x: 7.0, y, w: 2.5, h: 0.32, fontSize: 15, bold: true });
  txt(s, d, { x: 7.0, y: y + 0.34, w: 2.5, h: 0.5, fontSize: 11.5, color: MUTED });
});
txt(s, "Hold SOS for 2 s to call for help without a crash, as on the hardware button.", { x: 6.55, y: 4.1, w: 2.95, h: 0.6, fontSize: 11.5, color: FG });
s.addNotes("The cabin diagram shows belts and the airbag state; the gauges are live at two updates a second.");

// ---------------------------------------------------------------- 6. dispatch
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Solution" });
s.addText("Each alert goes to the fastest ambulance that fits", { placeholder: "title" });
const rules = [
  ["Fastest by road", "Road driving time (OSRM), not straight-line distance; offline it falls back and says so"],
  ["Right crew", "RED, two-wheeler and rollover alerts get an ALS ambulance first; else the nearest BLS, ALS still requested"],
  ["Right hospital", "Trauma centre with a free bed for severe crashes; OSM hospitals marked TRAUMA: UNVERIFIED"],
  ["Dispatcher decides", "Change the ambulance or hospital, or close a false alarm, at any time; no free unit means a queue"],
];
rules.forEach(([h, d], i) => {
  const col = i % 2, row = Math.floor(i / 2), x = 0.5 + col * 4.6, y = 1.25 + row * 1.6;
  card(s, x, y, 4.4, 1.4, `rule ${i + 1}`);
  dot(s, x + 0.25, y + 0.28, 0.4, C.accent1, String(i + 1), `rule ${i + 1} number`);
  txt(s, h, { x: x + 0.85, y: y + 0.26, w: 3.35, h: 0.35, fontSize: 16, bold: true });
  txt(s, d, { x: x + 0.85, y: y + 0.65, w: 3.35, h: 0.7, fontSize: 12, color: MUTED });
});
SRC(s, "Checked by tests/test_twin.py, test_dashboard.py and test_family.py: ALS choice, road ETA, override, false alarm, queueing (136 tests pass).");
s.addNotes("These rules run in the digital twin today for 100 ambulances and 25 hospitals across five cities. A real deployment would use the 108 control room's live fleet and a verified hospital list.");

// ---------------------------------------------------------------- 6b. family
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Solution" });
s.addText("The family hears within seconds, and only once", { placeholder: "title" });
const fam = [
  [C.accent4, "Countdown ends", "Urgent phone push (ntfy): alarm sound, Google Maps link, live tracking link"],
  [C.accent1, "Tracking page", "Severity, ambulance and ETA, hospital, a call button and a voice room. No controls, no medical details"],
  [C.accent2, "False alarm", "Dispatcher closes it: one CANCELLED message with the same event id"],
  [C.accent3, "Rider cancels", "CANCEL during the countdown: nothing is sent to anyone"],
];
fam.forEach(([col, h, d], i) => {
  const x = 0.5 + i * 2.3;
  card(s, x, 1.25, 2.1, 2.55, `family ${i + 1}`);
  dot(s, x + 0.2, 1.45, 0.44, col, String(i + 1), `family ${i + 1} number`);
  txt(s, h, { x: x + 0.2, y: 2.05, w: 1.75, h: 0.35, fontSize: 15, bold: true });
  txt(s, d, { x: x + 0.2, y: 2.45, w: 1.75, h: 1.3, fontSize: 11.5, color: MUTED });
});
txt(s, "4G copies, SMS copies and retries never alert twice. Delivery runs in the background, so a slow network never delays the ambulance.",
  { x: 0.5, y: 4.05, w: 9.0, h: 0.6, fontSize: 13 });
SRC(s, "dashboard/notify.py, /track/<event_id>. Links carry a secret token; anyone with an ntfy.sh topic name can read it, so topics are long and random.");
s.addNotes("Show it live if a phone is subscribed: simulate a crash on the vehicle with a profile, wait for the countdown, and the phone buzzes. Then mark it a false alarm and the CANCELLED message arrives.");

// ---------------------------------------------------------------- 7. ML
pres.addSection({ title: "Evidence" });
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Evidence" });
s.addText("ML stops the false alarms a fixed threshold raises", { placeholder: "title" });
const fa = ML.crash_vs_not.false_alarm_rate_by_class;
s.addChart(pres.charts.BAR, [
  { name: "Fixed threshold", labels: ["All look-alikes", "Pothole", "Dropped unit"], values: [ML.crash_vs_not.baseline.false_positive_rate, fa.pothole.baseline, fa.device_drop.baseline].map((v) => +(v * 100).toFixed(1)) },
  { name: "ML model", labels: ["All look-alikes", "Pothole", "Dropped unit"], values: [ML.crash_vs_not.ml.false_positive_rate, fa.pothole.ml, fa.device_drop.ml].map((v) => +(v * 100).toFixed(1)) },
], {
  x: 0.5, y: 1.15, w: 5.6, h: 3.55, barDir: "col", barGapWidthPct: 60, objectName: "false alarm chart",
  chartColors: [HEX.accent3, HEX.accent1], showLegend: true, legendPos: "b", legendFontSize: 11, legendColor: HEX.lt2, legendFontFace: "+mn-lt",
  showTitle: true, title: "False alarm rate on look-alike events (%)", titleFontSize: 13, titleColor: HEX.lt1, titleFontFace: "+mn-lt",
  showValue: true, dataLabelPosition: "outEnd", dataLabelFontSize: 11, dataLabelColor: HEX.lt1, dataLabelFontFace: "+mn-lt", dataLabelFormatCode: "0.0",
  catAxisLabelColor: HEX.lt2, catAxisLabelFontSize: 11, catAxisLabelFontFace: "+mn-lt", valAxisHidden: true, valAxisMaxVal: 110,
  valGridLine: { style: "none" }, catGridLine: { style: "none" }, catAxisLineShow: false,
});
const mlStats = [
  [`${ML.crash_vs_not.ml.fn}`, `missed crashes (threshold: ${ML.crash_vs_not.baseline.fn})`, C.accent2],
  [pct(ML.classifier.accuracy), "10-class accuracy, held-out test set", FG],
  [`${ML.severity.mae}`, `severity error, points (ΔV rule: ${ML.severity.baseline_mae})`, FG],
];
mlStats.forEach(([n, l, col], i) => {
  const y = 1.15 + i * 1.2;
  card(s, 6.4, y, 3.1, 1.05, `ml stat ${i + 1}`);
  txt(s, n, { x: 6.6, y: y + 0.1, w: 2.8, h: 0.5, fontSize: 26, bold: true, color: col, fontFace: MONO });
  txt(s, l, { x: 6.6, y: y + 0.6, w: 2.8, h: 0.4, fontSize: 11, color: MUTED });
});
SRC(s, `Synthetic data only: ${ML.dataset.windows.toLocaleString("en-IN")} simulated IMU windows, ${ML.dataset.test.toLocaleString("en-IN")} held out. Real roads are messier, so expect lower scores. data/ml/metrics.json`);
s.addNotes("Be direct about the caveat: these are simulated windows, so the near-perfect scores show the model separates the classes we generated, not that it is ready for real roads. The useful result is the comparison: the old threshold rule fires on 61% of potholes and almost every dropped unit. Model exported to a 132 KB C header for the ESP32, not yet called from the firmware.");

// ---------------------------------------------------------------- 8. real data
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Evidence" });
s.addText("Tested on real falls and on simulated crashes", { placeholder: "title" });
const head = (t) => ({ text: t, options: { bold: true, color: FG, fill: { color: CARD } } });
s.addTable([
  [head("Test"), head("Data"), head("Result")],
  ["Public motorcycle fall dataset (Boubezoul et al. 2019)", "Real, 11 runs", "4/4 falls alerted, 0/7 manoeuvre runs alerted"],
  ["Crash grid: 3 vehicles, ΔV 10–60 km/h, 4 directions", "Simulated", "320/320 detected; severity right in 280/320"],
  ["Potholes, bumps, hard braking, 1 h per vehicle", "Simulated", "0 false alarms"],
  ["C++ firmware vs Python reference", "Simulated", "19/19 scenarios match, SMS byte-identical"],
], { x: 0.5, y: 1.2, w: 9.0, colW: [4.1, 1.6, 3.3], fontSize: 12, color: FG, fontFace: THEME.bodyFontFace,
  border: { type: "solid", color: "2A3850", pt: 0.75 }, fill: { color: BG }, rowH: 0.42, valign: "middle", objectName: "results table" });
txt(s, "What went wrong: the first run caught 0 of 4 real falls (gyro drift without GPS; an inactivity test that needed gravity). Both fixes were tuned on the same 11 runs, and there is no held-out real data yet.",
  { x: 0.5, y: 3.55, w: 9.0, h: 0.9, fontSize: 13, color: C.accent3 });
SRC(s, "Full tables and every failure case: docs/RESULTS.md (python sim/replay.py --suite all). Dataset: doi:10.1016/j.dib.2019.103828, CC BY.");
s.addNotes("This is the only real-world data so far. Say the failure out loud: it builds trust.");

// ---------------------------------------------------------------- 8b. phone recorder
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Evidence" });
s.addText("Real Indian roads, recorded with a phone today", { placeholder: "title" });
const rec = [
  ["Record", "A passenger taps Pothole, Speed breaker, Hard braking or Normal riding at /record. Works without signal"],
  ["Align", "Gravity rotated onto the vertical axis, resampled to 100 Hz, cut to the model's 2 s window"],
  ["Score", "eval_real.py: false-alarm rate per event type for ML and the fixed threshold, with 95% intervals"],
];
rec.forEach(([h, d], i) => {
  const y = 1.2 + i * 1.12;
  card(s, 0.5, y, 5.4, 0.98, `recorder ${i + 1}`);
  dot(s, 0.7, y + 0.27, 0.44, C.accent1, String(i + 1), `recorder ${i + 1} number`);
  txt(s, h, { x: 1.35, y: y + 0.12, w: 4.4, h: 0.32, fontSize: 15, bold: true });
  txt(s, d, { x: 1.35, y: y + 0.46, w: 4.4, h: 0.5, fontSize: 11.5, color: MUTED });
});
card(s, 6.2, 1.2, 3.3, 3.2, "target");
txt(s, "100+", { x: 6.45, y: 1.4, w: 2.9, h: 0.8, fontSize: 40, bold: true, color: C.accent2, fontFace: MONO });
txt(s, "recordings per event type before we quote a number. Zero false alarms in 30 still means up to 11%.",
  { x: 6.45, y: 2.25, w: 2.85, h: 1.0, fontSize: 12.5, color: MUTED });
txt(s, "Never a staged crash: crash labels are refused.", { x: 6.45, y: 3.45, w: 2.85, h: 0.8, fontSize: 12.5, color: C.accent3 });
SRC(s, "Limits: a phone is not the chassis unit, and this measures false alarms only. dashboard/recordings.py, sim/ml/eval_real.py.");
s.addNotes("This answers the strongest criticism, that the model has only seen simulated data. It costs nothing but a phone and a ride; we will report the result with its error bars.");

// ---------------------------------------------------------------- 9. digital twin
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Evidence" });
s.addText("A digital twin runs the system before the hardware", { placeholder: "title" });
[["5", "cities"], ["40", "crash units"], ["100", "ambulances"], ["25", "hospitals"]].forEach(([n, l], i) => {
  const x = 0.5 + i * 2.3;
  card(s, x, 1.2, 2.1, 1.15, `twin stat ${i + 1}`);
  txt(s, n, { x: x + 0.25, y: 1.3, w: 1.6, h: 0.6, fontSize: 32, bold: true, color: C.accent1, fontFace: MONO });
  txt(s, l, { x: x + 0.25, y: 1.9, w: 1.6, h: 0.35, fontSize: 13, color: MUTED });
});
card(s, 0.5, 2.6, 4.4, 2.1, "real signals");
txt(s, "Real when an ESP32 is connected", { x: 0.75, y: 2.75, w: 4.0, h: 0.35, fontSize: 15, bold: true, color: C.accent2 });
txt(s, [
  { text: "MPU6050 acceleration and rotation", options: { bullet: true, breakLine: true } },
  { text: "CANCEL and SOS buttons", options: { bullet: true, breakLine: true } },
  { text: "LED and buzzer state", options: { bullet: true } },
], { x: 0.75, y: 3.15, w: 4.0, h: 1.4, fontSize: 13, paraSpaceAfter: 4 });
card(s, 5.1, 2.6, 4.4, 2.1, "simulated signals");
txt(s, "Simulated, and labelled as such", { x: 5.35, y: 2.75, w: 4.0, h: 0.35, fontSize: 15, bold: true, color: MUTED });
txt(s, [
  { text: "GPS, GSM, airbag controller, seats and belts", options: { bullet: true, breakLine: true } },
  { text: "Crashes: Poisson arrivals, 10 event types", options: { bullet: true, breakLine: true } },
  { text: "Ambulances, traffic and hospital beds", options: { bullet: true } },
], { x: 5.35, y: 3.15, w: 4.0, h: 1.4, fontSize: 13, paraSpaceAfter: 4 });
s.addNotes("The twin lets us test the dispatch logic at city scale and gives a judge a live demo. Plug in the ESP32 and its real IMU and buttons replace the virtual ones; the header switches from Simulation mode to Hardware live.");

// ---------------------------------------------------------------- 10. hardware
pres.addSection({ title: "Build" });
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Build" });
s.addText("About ₹6,400 of parts, and it survives a power cut", { placeholder: "title" });
shot(s, "schematic.png", 0.5, 1.2, 5.2, 900 / 1400, "schematic",
  "Wiring schematic: ESP32 with MPU6050, ADXL375, GPS, 4G modem, buttons, buzzer, buck converter and backup battery");
txt(s, [
  { text: "ESP32, MPU6050 (±16 g), ADXL375 (±200 g), NEO-6M GPS, A7670 4G modem", options: { bullet: true, breakLine: true } },
  { text: "18650 cell and power-path board keep the unit up when the crash cuts 12 V", options: { bullet: true, breakLine: true } },
  { text: "About ₹4,100 without the high-g sensor", options: { bullet: true, breakLine: true } },
  { text: "Firmware compiles and runs in the Wokwi simulator; not yet run on a board", options: { bullet: true } },
], { x: 6.0, y: 1.2, w: 3.5, h: 3.4, fontSize: 13, paraSpaceAfter: 8 });
SRC(s, "Single-unit retail estimates, December 2026: hardware/BOM.md. Pins and power budget: hardware/WIRING.md.");
s.addNotes("The starter build is ESP32 plus MPU6050 only, wired per hardware/starter_wiring.png. The full unit adds the high-g sensor, GPS and modem.");

// ---------------------------------------------------------------- 11. honest impact
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Build" });
s.addText("We claim faster, better-matched response, not lives saved", { placeholder: "title" });
card(s, 0.5, 1.25, 4.3, 3.45, "evidence panel");
txt(s, "Closest evidence: European eCall", { x: 0.75, y: 1.4, w: 3.9, h: 0.4, fontSize: 16, bold: true });
txt(s, "2–10%", { x: 0.75, y: 1.85, w: 3.9, h: 0.8, fontSize: 40, bold: true, color: C.accent1, fontFace: MONO });
txt(s, "fatality reduction estimated by modelling studies before the mandate. Real-world results are mixed: a 2026 Finnish study found about one prevented death so far, and most eCalls there were false.",
  { x: 0.75, y: 2.75, w: 3.85, h: 1.8, fontSize: 13, color: MUTED });
txt(s, "A pilot would measure", { x: 5.2, y: 1.4, w: 4.3, h: 0.4, fontSize: 16, bold: true });
txt(s, [
  { text: "Minutes from crash to dispatcher, against matched crashes without the unit", options: { bullet: true, breakLine: true } },
  { text: "Time to the right hospital class", options: { bullet: true, breakLine: true } },
  { text: "False alarms per 1,000 vehicle-hours, and cancel rate", options: { bullet: true, breakLine: true } },
  { text: "Severity class against injury severity at hospital", options: { bullet: true } },
], { x: 5.2, y: 1.9, w: 4.3, h: 2.7, fontSize: 13, paraSpaceAfter: 6 });
SRC(s, "Sihvola et al. 2009 (ETRR); Traficom 2026 eCall study; RAC Foundation 2025. Links in docs/IDEA_SUBMISSION.md.");
s.addNotes("Pre-empt the obvious question. We do not claim lives saved; we claim the dispatcher learns sooner and sends a better-matched crew, and we say how a pilot would measure that.");

// ---------------------------------------------------------------- 11b. weaknesses
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Build" });
s.addText("Six known weaknesses, and where each one stands", { placeholder: "title" });
const st = (t, col) => ({ text: t, options: { bold: true, color: col } });
s.addTable([
  [head("Weakness"), head("Status"), head("Answer")],
  ["No real-world sensor data", st("Tool built", C.accent3), "Phone recorder and real false-alarm report"],
  ["Power cut on impact", st("In design", C.accent3), "18650 cell + power-path board, power_cut flag; bench test next"],
  ["One-size-fits-all physics", st("In code", C.accent2), "Bike 3.5 g + fall-then-still; car 4.0 g; truck 3.0 g, 40° roll"],
  ["Simple dispatch", st("Fixed", C.accent2), "Road ETA, ALS first, trauma and beds, dispatcher override"],
  ["No physical proof", st("Ready", C.accent3), "Live ESP32 already drives the control room; one-day bench plan"],
  ["Too costly for bikes", st("Plan", C.accent4), "₹860 Lite unit and partners who pay"],
], { x: 0.5, y: 1.15, w: 9.0, colW: [2.7, 1.3, 5.0], fontSize: 12, color: FG, fontFace: THEME.bodyFontFace,
  border: { type: "solid", color: "2A3850", pt: 0.75 }, fill: { color: BG }, rowH: 0.45, valign: "middle", objectName: "weakness table" });
SRC(s, "Details and test plans: docs/BOTTLENECKS.md.");
s.addNotes("Raise the criticism before the judges do. Two are fixed in software, two were already in the design, two need hardware or partners.");

// ---------------------------------------------------------------- 11c. lite unit
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Build" });
s.addText("A ₹860 Lite unit makes it affordable for commuter bikes", { placeholder: "title" });
s.addChart(pres.charts.BAR, [{ name: "Parts cost (₹)", labels: ["Full unit", "Cost-down", "Lite (planned)"], values: [6400, 4100, 860] }], {
  x: 0.5, y: 1.15, w: 5.0, h: 3.5, barDir: "bar", objectName: "price chart",
  showTitle: true, title: "Parts cost per unit (₹, retail estimate)", titleFontSize: 13, titleColor: HEX.lt1, titleFontFace: "+mn-lt",
  chartColors: [HEX.accent1], showValue: true, dataLabelPosition: "outEnd", dataLabelColor: HEX.lt1, dataLabelFontSize: 12,
  dataLabelFontFace: "+mn-lt", dataLabelFormatCode: "#,##0", catAxisLabelColor: HEX.lt2, catAxisLabelFontSize: 12, catAxisLabelFontFace: "+mn-lt",
  valAxisHidden: true, valGridLine: { style: "none" }, catGridLine: { style: "none" }, showLegend: false, catAxisOrientation: "maxMin",
});
txt(s, "How Lite gets there", { x: 5.9, y: 1.2, w: 3.6, h: 0.35, fontSize: 16, bold: true });
txt(s, [
  { text: "ESP32-C3 + MPU6050, small backup cell", options: { bullet: true, breakLine: true } },
  { text: "GPS, 4G and SMS from the rider's phone over Bluetooth", options: { bullet: true, breakLine: true } },
  { text: "Needs a companion app (not built); only the buzzer works if the phone is dead", options: { bullet: true } },
], { x: 5.9, y: 1.65, w: 3.6, h: 1.9, fontSize: 12.5, paraSpaceAfter: 6 });
txt(s, "Who pays: insurers, delivery fleets, AIS-140 trackers and factory fitment", { x: 5.9, y: 3.7, w: 3.6, h: 0.8, fontSize: 12.5, color: C.accent2 });
SRC(s, "Single-unit retail estimates, not quotes: hardware/BOM.md and docs/BOTTLENECKS.md.");
s.addNotes("The full unit suits fleets. For a commuter bike the price has to come down and someone else should pay; Lite moves the radio to the phone the rider already owns.");

// ---------------------------------------------------------------- 12. go to market
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Build" });
s.addText("Fleets first, through devices they already must fit", { placeholder: "title" });
[[C.accent2, "Fleet operators", "Trucks, buses and delivery two-wheelers. They already pay for telematics and carry driver liability."],
 [C.accent1, "AIS-140 device makers", "Commercial vehicles must carry AIS-140 trackers with an emergency button. Our crash and severity logic is an add-on."],
 [C.accent5, "108 EMS and insurers", "Dispatch API for state control rooms. Premium incentives for private vehicles."]].forEach(([col, h, d], i) => {
  const x = 0.5 + i * 3.07;
  card(s, x, 1.3, 2.86, 3.2, `market ${i + 1}`);
  dot(s, x + 0.3, 1.55, 0.44, col, String(i + 1), `market ${i + 1} number`);
  txt(s, h, { x: x + 0.3, y: 2.2, w: 2.3, h: 0.4, fontSize: 16, bold: true });
  txt(s, d, { x: x + 0.3, y: 2.7, w: 2.3, h: 1.7, fontSize: 12.5, color: MUTED });
});
s.addNotes("Order matters: fleets have the budget and the liability, AIS-140 gives us an installed base, and 108 integration is where the dispatch side pays off.");

// ---------------------------------------------------------------- 13. next
pres.addSection({ title: "Next" });
s = pres.addSlide({ masterName: "TITLE", sectionTitle: "Next" });
s.addText("Next: one pilot", { placeholder: "title" });
s.addText("Build five units and run a four-week pilot on NH48", { placeholder: "body" });
[["Real road data now", "100+ phone recordings per event type; publish the real false-alarm rate"],
 ["Bench and drop tests", "Starter unit: drop, tilt, cancel, pendulum; 20 power-cut pulls on the full unit"],
 ["Pilot", "2 fleet trucks and 3 two-wheelers for four weeks, with family alerts on"]].forEach(([h, d], i) => {
  const y = 1.05 + i * 1.2;
  card(s, 5.3, y, 4.2, 1.05, `next ${i + 1}`);
  dot(s, 5.5, y + 0.3, 0.44, C.accent1, String(i + 1), `next ${i + 1} number`);
  txt(s, h, { x: 6.15, y: y + 0.14, w: 3.2, h: 0.32, fontSize: 15, bold: true });
  txt(s, d, { x: 6.15, y: y + 0.48, w: 3.2, h: 0.55, fontSize: 11.5, color: MUTED });
});
txt(s, "Code, data sources, results and failures are in the project repository.", { x: 0.6, y: 4.0, w: 4.4, h: 0.5, fontSize: 12, color: MUTED });
s.addNotes("The ask: support to build five units and access to one fleet and one 108 control room for a four-week pilot.");

// ---------------------------------------------------------------- write
(async () => {
  await pres.writeFile({ fileName: OUT });
  if (process.env.PPTX_APPLY_THEME) {
    const { applyTheme } = require(process.env.PPTX_APPLY_THEME);
    await applyTheme(OUT, THEME);
  }
  console.log(`wrote ${OUT}`);
})();
