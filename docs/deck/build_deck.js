// Builds docs/deck.pptx (10 slides). Run: cd docs/deck && npm install && node build_deck.js
// Every number on the slides comes from docs/RESULTS.md, hardware/BOM.md or the cited sources.
const path = require("path");
const pptxgen = require("pptxgenjs");

const APPLY_THEME = process.env.PPTX_APPLY_THEME; // path to the pptx skill's scripts/apply_theme.js (optional)
const IMG = (f) => path.join(__dirname, "..", "img", f);
const OUT = path.join(__dirname, "..", "deck.pptx");

const THEME = {
  name: "Crash unit",
  headFontFace: "Cambria",
  bodyFontFace: "Calibri",
  colors: {
    dk1: "1D2633", lt1: "FFFFFF", dk2: "0D2A2F", lt2: "F1F5F4",
    accent1: "E5484D", accent2: "F2B01E", accent3: "3BB273", accent4: "B8925A",
    accent5: "4F7C82", accent6: "9FB8B1", hlink: "1F6F8B", folHlink: "4F7C82",
  },
};
const HEX = THEME.colors;

const pres = new pptxgen();
pres.layout = "LAYOUT_16x9"; // 10 x 5.625 in
pres.theme = { headFontFace: THEME.headFontFace, bodyFontFace: THEME.bodyFontFace };
pres.title = "Chassis-mounted crash detection and severity unit";
const C = pres.SchemeColor;

// ---------- layouts ----------
pres.defineSlideMaster({
  title: "DARK_TITLE",
  background: { color: C.text2 },
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: 0.6, y: 1.25, w: 8.8, h: 1.5, fontSize: 36, bold: true,
      color: C.background1, fontFace: THEME.headFontFace, valign: "top" }, text: "Title" } },
    { placeholder: { options: { name: "body", type: "body", x: 0.6, y: 2.85, w: 8.8, h: 0.9, fontSize: 16,
      color: C.accent6, valign: "top" }, text: "Subtitle" } },
  ],
});
pres.defineSlideMaster({
  title: "CONTENT",
  background: { color: C.background1 },
  margin: [0.5, 0.5, 0.5, 0.5],
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: 0.5, y: 0.3, w: 9.0, h: 0.75, fontSize: 28, bold: true,
      color: C.text1, fontFace: THEME.headFontFace, valign: "middle" }, text: "Title" } },
    { text: { text: "IIT Madras Road Safety Hackathon 2027 · Theme 3", options: { x: 0.5, y: 5.25, w: 6, h: 0.25,
      fontSize: 9, color: C.accent5 } } },
  ],
  slideNumber: { x: 9.1, y: 5.25, w: 0.4, h: 0.25, fontSize: 9, color: C.accent5 },
});

// helpers
const txt = (s, t, o) => s.addText(t, Object.assign({ isTextBox: true, fontSize: 14, color: C.text1, margin: 0, valign: "top" }, o));
// the motif: a small rounded "chip" (PCB part) in a severity / copper colour
const chip = (s, x, y, color, label, name) => {
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y, w: 0.42, h: 0.42, rectRadius: 0.06, fill: { color }, line: { color, width: 0 }, objectName: name });
  if (label) s.addText(label, { isTextBox: true, x, y, w: 0.42, h: 0.42, align: "center", valign: "middle", fontSize: 13, bold: true, color: C.background1, margin: 0 });
};
const SRC = (s, t) => txt(s, t, { x: 0.5, y: 4.92, w: 9.0, h: 0.3, fontSize: 9, color: C.accent5 });

// ---------- 1. title ----------
pres.addSection({ title: "Opening" });
let s = pres.addSlide({ masterName: "DARK_TITLE", sectionTitle: "Opening" });
s.addText("A crash unit that tells the dispatcher how bad it is", { placeholder: "title" });
s.addText("Chassis-mounted detection and severity for two-wheelers, cars and trucks, with a dispatcher and ambulance dashboard", { placeholder: "body" });
s.addImage({ path: IMG("animated-circuit-frame.png"), x: 0.6, y: 3.85, w: 8.8, h: 8.8 * 460 / 1400, objectName: "circuit frame", altText: "Signal flow from sensors through the ESP32, filtering, severity and the 15 s cancel gate to 4G or SMS and the dashboard" });
txt(s, "Status: software built and tested in simulation and on one public dataset. Hardware not yet built.", { x: 0.6, y: 0.45, w: 8.8, h: 0.35, fontSize: 12, color: C.accent2 });
s.addNotes("Theme 3, emergency care. Say the status line out loud: no hardware has been built or tested yet.");

// ---------- 2. problem ----------
pres.addSection({ title: "Problem" });
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Problem" });
s.addText("Most road deaths in India happen where nobody sees the crash", { placeholder: "title" });
const stats = [["1.73 lakh", "road deaths in India, 2023"], ["45 %", "of them two-wheeler riders"], ["68 %", "in rural areas"]];
stats.forEach(([n, l], i) => {
  const x = 0.5 + i * 3.05;
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y: 1.35, w: 2.8, h: 2.1, rectRadius: 0.08, fill: { color: C.background2 }, line: { color: C.background2 }, objectName: `stat ${i + 1}` });
  txt(s, n, { x: x + 0.25, y: 1.6, w: 2.4, h: 0.9, fontSize: 40, bold: true, color: i === 0 ? C.accent1 : C.text2, fontFace: THEME.headFontFace });
  txt(s, l, { x: x + 0.25, y: 2.55, w: 2.4, h: 0.7, fontSize: 15, color: C.text1 });
});
txt(s, "A solo fall at night or a truck rollover on a district road can go unreported until someone passes by. When the call does come, the dispatcher still does not know how bad it is.",
  { x: 0.5, y: 3.7, w: 9.0, h: 0.9, fontSize: 15 });
SRC(s, "Source: MoRTH, Road Accidents in India 2023, as reported by ThePrint and Vikaspedia (2025). Team to confirm against the MoRTH PDF.");

// ---------- 3. solution flow ----------
pres.addSection({ title: "Solution" });
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Solution" });
s.addText("Detect, grade, confirm, deliver, dispatch", { placeholder: "title" });
const steps = [
  ["Detect", "Chassis IMU at 200 Hz. Filtered SMV, gravity removed, speed gate, vehicle profile"],
  ["Grade", "Peak g up to 200 g, Delta-V over the impact window, direction, rollover"],
  ["Confirm", "15 s buzzer and LED. Occupant can cancel, or hold SOS"],
  ["Deliver", "JSON over 4G; 160-character SMS with CRC if data fails; backup cell"],
  ["Dispatch", "Dashboard suggests hospital class and resources. Dispatcher decides"],
];
steps.forEach(([h, b], i) => {
  const x = 0.5 + i * 1.84;
  chip(s, x, 1.4, i === 2 ? C.accent1 : C.accent4, String(i + 1), `step ${i + 1}`);
  if (i < 4) s.addShape(pres.shapes.LINE, { x: x + 0.5, y: 1.61, w: 1.26, h: 0, line: { color: C.accent4, width: 2.5 } });
  txt(s, h, { x, y: 2.0, w: 1.7, h: 0.4, fontSize: 17, bold: true, fontFace: THEME.headFontFace });
  txt(s, b, { x, y: 2.45, w: 1.68, h: 1.9, fontSize: 13 });
});
txt(s, "One detection logic, two implementations: a Python reference and the ESP32 firmware give the same events and the byte-identical SMS on 19 shared test scenarios.",
  { x: 0.5, y: 4.35, w: 9.0, h: 0.55, fontSize: 13, italic: true, color: C.accent5 });

// ---------- 4. severity + two-wheeler logic ----------
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Solution" });
s.addText("Severity is an estimate, and we label it that way", { placeholder: "title" });
const sev = [
  [C.accent1, "RED", "dV ≥ 30 km/h, or peak ≥ 20 g, or rollover, or 2+ impacts at dV ≥ 20"],
  [C.accent2, "YEL", "dV ≥ 15 km/h, or peak ≥ 8 g, or two-wheeler rider down"],
  [C.accent3, "GRN", "anything lower; advisory only, call back to verify"],
];
sev.forEach(([c, l, t], i) => {
  const y = 1.35 + i * 0.75;
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: 0.5, y, w: 0.7, h: 0.5, rectRadius: 0.06, fill: { color: c }, line: { color: c }, objectName: `sev ${l}` });
  s.addText(l, { isTextBox: true, x: 0.5, y, w: 0.7, h: 0.5, align: "center", valign: "middle", fontSize: 13, bold: true, color: i === 1 ? C.text1 : C.background1, margin: 0 });
  txt(s, t, { x: 1.4, y: y + 0.05, w: 3.6, h: 0.6, fontSize: 13 });
});
txt(s, "Calibrated to the CDC/AACN idea of alerting at about 20 % risk of severe injury. Not validated for two-wheelers or trucks.",
  { x: 0.5, y: 3.65, w: 4.5, h: 0.8, fontSize: 12, italic: true, color: C.accent5 });
s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: 5.4, y: 1.35, w: 4.1, h: 3.3, rectRadius: 0.08, fill: { color: C.background2 }, line: { color: C.background2 }, objectName: "two-wheeler panel" });
txt(s, "Two-wheeler chain", { x: 5.65, y: 1.5, w: 3.6, h: 0.4, fontSize: 17, bold: true, fontFace: THEME.headFontFace });
txt(s, [
  { text: "Impact spike, then the bike goes past 60° within 2 s", options: { bullet: true, breakLine: true } },
  { text: "Then 3 s with no rotation (rider not moving)", options: { bullet: true, breakLine: true } },
  { text: "Low-side slide with no spike: caught by tilt alone", options: { bullet: true, breakLine: true } },
  { text: "Parked bike knocked over: ignored (speed gate)", options: { bullet: true } },
], { x: 5.65, y: 1.95, w: 3.65, h: 2.5, fontSize: 13, paraSpaceAfter: 6 });

// ---------- 5. dashboard ----------
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Solution" });
s.addText("The dispatcher sees severity, resources and a route", { placeholder: "title" });
s.addImage({ path: IMG("dispatcher.png"), x: 0.5, y: 1.2, w: 5.6, h: 5.6 * 900 / 1440, objectName: "dispatcher screenshot", altText: "Dispatcher dashboard: map with severity-coloured incidents, a route to the suggested hospital, and the incident panel" });
txt(s, [
  { text: "RED goes to the nearest trauma centre, YELLOW to the nearest emergency hospital, GREEN is advisory", options: { bullet: true, breakLine: true } },
  { text: "Two-wheeler: ALS. Car or truck rollover: extrication and fire/cargo rescue", options: { bullet: true, breakLine: true } },
  { text: "One incident even if HTTP and SMS both arrive", options: { bullet: true, breakLine: true } },
  { text: "Call-back to verify; read-only ambulance view", options: { bullet: true } },
], { x: 6.35, y: 1.25, w: 3.15, h: 2.9, fontSize: 13, paraSpaceAfter: 6 });
txt(s, "Hospitals: OpenStreetMap snapshot, trauma capability unverified. Route: estimate, dispatcher decides.",
  { x: 6.35, y: 4.15, w: 3.15, h: 0.7, fontSize: 11, italic: true, color: C.accent5 });

// ---------- 6. results ----------
pres.addSection({ title: "Evidence" });
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Evidence" });
s.addText("Tested on real falls and on simulated crashes", { placeholder: "title" });
const rows = [
  [{ text: "Test", options: { bold: true, color: C.background1, fill: { color: C.text2 } } },
   { text: "Data", options: { bold: true, color: C.background1, fill: { color: C.text2 } } },
   { text: "Result", options: { bold: true, color: C.background1, fill: { color: C.text2 } } }],
  ["Public motorcycle fall dataset (Boubezoul et al. 2019)", "Real, 11 runs", "4/4 falls alerted, 0/7 manoeuvre runs alerted"],
  ["Crash grid: 3 vehicles, dV 10–60 km/h, 4 directions", "Simulated", "320/320 detected; severity right in 280/320"],
  ["Potholes, bumps, hard braking, 1 h per vehicle", "Simulated", "0 false alarms"],
  ["C++ firmware vs Python reference", "Simulated", "19/19 scenarios match, SMS byte-identical"],
];
s.addTable(rows, { x: 0.5, y: 1.25, w: 9.0, colW: [3.9, 1.5, 3.6], fontSize: 12, color: C.text1, border: { type: "solid", color: "D5DEDC", pt: 0.75 }, rowH: 0.42, valign: "middle", margin: 0.06 });
txt(s, "What went wrong: the first run caught 0 of 4 real falls (gyro drift without GPS; an inactivity test that needed gravity). Both fixes were tuned on the same 11 runs, and there is no held-out real data. The 40 severity misses sit on the 15 and 30 km/h thresholds, where dV reads 1–3 % low.",
  { x: 0.5, y: 3.55, w: 9.0, h: 1.2, fontSize: 13 });
SRC(s, "Full tables and every failure case: docs/RESULTS.md (regenerated by python sim/replay.py --suite all). Dataset: doi:10.1016/j.dib.2019.103828, CC BY.");

// ---------- 7. hardware + cost ----------
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Evidence" });
s.addText("About ₹6,400 of parts, and it survives a power cut", { placeholder: "title" });
s.addImage({ path: IMG("schematic.png"), x: 0.5, y: 1.2, w: 5.4, h: 5.4 * 900 / 1400, objectName: "schematic", altText: "Wiring schematic: ESP32 with MPU6050, ADXL375, GPS, 4G modem, buttons, buzzer, buck converter and backup battery" });
txt(s, [
  { text: "ESP32, MPU6050 (±16 g), ADXL375 (±200 g), NEO-6M GPS, A7670 4G modem", options: { bullet: true, breakLine: true } },
  { text: "Power-path board and 18650 cell keep the unit up when the crash cuts 12 V; the alert says so", options: { bullet: true, breakLine: true } },
  { text: "About ₹4,100 without the high-g sensor", options: { bullet: true, breakLine: true } },
  { text: "Firmware compiles; not yet run on a board", options: { bullet: true } },
], { x: 6.15, y: 1.25, w: 3.35, h: 3.2, fontSize: 13, paraSpaceAfter: 6 });
SRC(s, "Single-unit retail estimates, December 2026: hardware/BOM.md. Pins, power budget and checks: hardware/WIRING.md.");

// ---------- 8. impact ----------
pres.addSection({ title: "Impact" });
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Impact" });
s.addText("We claim faster, better-matched response, not proven lives saved", { placeholder: "title" });
s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: 0.5, y: 1.3, w: 4.3, h: 3.4, rectRadius: 0.08, fill: { color: C.background2 }, line: { color: C.background2 }, objectName: "evidence panel" });
txt(s, "Closest evidence: European eCall", { x: 0.75, y: 1.45, w: 3.9, h: 0.4, fontSize: 17, bold: true, fontFace: THEME.headFontFace });
txt(s, "2–10 %", { x: 0.75, y: 1.95, w: 3.9, h: 0.8, fontSize: 40, bold: true, color: C.text2, fontFace: THEME.headFontFace });
txt(s, "fatality reduction estimated by modelling studies before the mandate. Real-world results are mixed: a 2026 Finnish study found about one prevented death so far, and most eCalls there were false.",
  { x: 0.75, y: 2.8, w: 3.85, h: 1.8, fontSize: 13 });
txt(s, "A pilot would measure", { x: 5.2, y: 1.45, w: 4.3, h: 0.4, fontSize: 17, bold: true, fontFace: THEME.headFontFace });
txt(s, [
  { text: "Minutes from crash to dispatcher, against matched crashes without the unit", options: { bullet: true, breakLine: true } },
  { text: "Time to the right hospital class", options: { bullet: true, breakLine: true } },
  { text: "False alarms per 1,000 vehicle-hours, and cancel rate", options: { bullet: true, breakLine: true } },
  { text: "Severity class against injury severity at hospital", options: { bullet: true } },
], { x: 5.2, y: 1.95, w: 4.3, h: 2.7, fontSize: 13, paraSpaceAfter: 6 });
SRC(s, "Sihvola et al. 2009 (ETRR); Traficom 2026 eCall study; RAC Foundation 2025. Links in docs/IDEA_SUBMISSION.md.");

// ---------- 9. deployment ----------
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Impact" });
s.addText("Fleets first, through devices they already must fit", { placeholder: "title" });
const who = [
  [C.accent4, "Fleet operators", "Trucks, buses and delivery two-wheelers. They already pay for telematics and carry driver liability"],
  [C.accent5, "AIS-140 device makers", "Commercial vehicles must carry AIS-140 trackers with an emergency button. Our crash and severity logic is an add-on"],
  [C.accent3, "108 EMS and insurers", "Dashboard API for state control rooms. Premium incentives for private vehicles"],
];
who.forEach(([c, h, b], i) => {
  const y = 1.3 + i * 1.12;
  chip(s, 0.5, y + 0.05, c, "", `deploy ${i + 1}`);
  txt(s, h, { x: 1.15, y, w: 8.3, h: 0.4, fontSize: 17, bold: true, fontFace: THEME.headFontFace });
  txt(s, b, { x: 1.15, y: y + 0.42, w: 8.3, h: 0.6, fontSize: 13 });
});

// ---------- 10. next steps ----------
pres.addSection({ title: "Next steps" });
s = pres.addSlide({ masterName: "DARK_TITLE", sectionTitle: "Next steps" });
s.addText("Next: build five units and run a four-week pilot on NH48", { placeholder: "title" });
s.addText([
  { text: "Bench and drop tests; check the power switchover and modem peak current", options: { bullet: true, breakLine: true } },
  { text: "2 fleet trucks and 3 two-wheelers, logging false alarms to tune thresholds", options: { bullet: true, breakLine: true } },
  { text: "Replace the hospital list with a verified 108 or state list", options: { bullet: true } },
], { placeholder: "body" });
txt(s, "Code, data sources, results and failures: in the project repository (link in the submission form).", { x: 0.6, y: 4.6, w: 8.8, h: 0.4, fontSize: 12, color: C.accent6 });

(async () => {
  await pres.writeFile({ fileName: OUT });
  if (APPLY_THEME) {
    const { applyTheme } = require(APPLY_THEME);
    await applyTheme(OUT, THEME);
  }
  console.log("wrote", OUT);
})();
