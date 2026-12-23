// CrashGuard bench: launch scenarios on virtual boards and watch them think. All SIMULATED.
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const api = async (path, body) => {
    const r = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.detail || `${r.status}`);
    return j;
  };
  const REDUCED = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const HW_LABEL = { starter: "Starter kit", tethered: "Phone link", standalone: "4G + GPS", pro: "Pro" };
  const PROFILE = { two_wheeler: "Two-wheeler", car: "Car", truck: "Truck" };
  const EXPECT = { alert: "should alert", none: "should stay quiet", cancelled: "rider cancels" };
  const FLAG = {
    no_fix: "no location", speed_unknown: "speed unknown", rider_down: "rider down", rollover: "rollover",
    high_g_used: "high-g channel", power_cut: "12 V cut", manual_sos: "SOS button", stale_fix: "old location",
  };
  const S = { scen: [], scenById: {}, bays: new Map(), filter: "all", incByUnit: {}, maxRunning: 3, seen: new Set(),
              score: { runs: 0, pass: 0, crashes: 0, crashOk: 0, quiet: 0, falses: 0 } };

  // ---------------------------------------------------------------- setup
  async function init() {
    const d = await api("/api/vboard/scenarios");
    S.scen = d.scenarios; S.maxRunning = d.max_running;
    for (const s of S.scen) S.scenById[s.id] = s;
    $("hw").insertAdjacentHTML("beforeend", d.hw_presets.map((h, i) =>
      `<label><input type="radio" name="hw" value="${h}" ${i === 0 ? "checked" : ""}><span>${HW_LABEL[h] || h}</span></label>`).join(""));
    $("city").innerHTML = d.cities.map((c) => `<option>${esc(c)}</option>`).join("");
    renderScenarios();
    document.querySelectorAll(".chip").forEach((b) => b.addEventListener("click", () => {
      document.querySelectorAll(".chip").forEach((x) => x.classList.toggle("on", x === b));
      S.filter = b.dataset.f; renderScenarios();
    }));
    $("auto").addEventListener("change", setAuto);
    $("auto-n").addEventListener("change", setAuto);
    $("hw").addEventListener("change", () => { if ($("auto").checked) setAuto(); });
    connect();
    poll(); setInterval(poll, 1000);
    pollInc(); setInterval(pollInc, 2000);
    requestAnimationFrame(draw);
  }
  const hw = () => document.querySelector('input[name="hw"]:checked').value;

  function renderScenarios() {
    const f = S.filter;
    const keep = S.scen.filter((s) => f === "all" || (f === "fault" ? s.tags.includes("fault") : s.expected === f));
    const groups = {};
    for (const s of keep) (groups[s.profile] ||= []).push(s);
    const full = running() >= S.maxRunning;
    $("scenarios").innerHTML = Object.entries(groups).map(([p, list]) => `
      <section class="scen-group"><h3>${PROFILE[p] || p}</h3>
        ${list.map((s) => `<button type="button" class="scen" data-id="${s.id}" ${full ? "disabled" : ""}
            title="Start this scenario on a new board">
          <span class="t">${esc(s.title)}</span><span class="exp ${s.expected}">${EXPECT[s.expected]}</span>
          <span class="s">${esc(s.story)}</span></button>`).join("")}
      </section>`).join("");
    $("scenarios").querySelectorAll(".scen").forEach((b) => b.addEventListener("click", () => launch(b.dataset.id)));
  }
  const running = () => [...S.bays.values()].filter((b) => b.info.status === "running").length;
  function updateSlots() {
    const free = S.maxRunning - running();
    $("slots").textContent = free > 0 ? `${free} bay${free === 1 ? "" : "s"} free` : "All bays busy";
    $("scenarios").querySelectorAll(".scen").forEach((b) => { b.disabled = free <= 0; });
  }

  async function launch(id) {
    try {
      const b = await api("/api/vboard/launch", { scenario: id, hw: hw(), city: $("city").value, mount: $("mount").value });
      ensureBay(b);
      log("", `${b.id} started: ${S.scenById[id].title} (${HW_LABEL[b.hw]}, ${b.city})`);
    } catch (e) { log("warn", `Could not start: ${e.message}. Switch a board off or wait for one to finish.`); }
    updateSlots();
  }
  async function setAuto() {
    const a = await api("/api/vboard/auto", { enabled: $("auto").checked, concurrent: +$("auto-n").value, hw: hw() });
    log("", a.enabled ? `Auto crashes on: ${a.concurrent} at a time, ${HW_LABEL[a.hw]} boards` : "Auto crashes off");
  }

  // ---------------------------------------------------------------- live data
  function connect() {
    const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/vboard`);
    ws.onmessage = (m) => {
      const ev = JSON.parse(m.data);
      if (ev.type === "vboard_hello") { ev.boards.forEach(ensureBay); $("auto").checked = ev.auto.enabled; }
      else if (ev.type === "vboard_packet") onPacket(ev.board, ev.packet);
      else if (ev.type === "vboard_done") onDone(ev.board);
    };
    ws.onclose = () => setTimeout(connect, 1500);
  }
  async function poll() {
    try {
      const d = await api("/api/vboard/boards");
      const ids = new Set();
      for (const b of d.boards) { ids.add(b.id); ensureBay(b); }
      for (const [id, bay] of S.bays) if (!ids.has(id) && bay.info.status !== "running") removeBay(id);
      $("auto").checked = d.auto.enabled;
    } catch { /* server restarting */ }
    updateSlots();
  }
  async function pollInc() {
    try {
      const list = await api("/api/twin/incidents");
      S.incByUnit = {};
      for (const i of list) if (i.unit_kind === "vboard" && !S.incByUnit[i.unit_id]) S.incByUnit[i.unit_id] = i;
      for (const bay of S.bays.values()) renderRead(bay);
    } catch { /* ignore */ }
  }

  // ---------------------------------------------------------------- bays
  const N = 600;   // 6 s at 100 Hz
  function ensureBay(info) {
    let bay = S.bays.get(info.id);
    if (bay) { const was = bay.info.status; bay.info = info; if (was === "running" && info.status !== "running") onDone(info); renderHead(bay); return bay; }
    $("empty").hidden = true;
    const el = $("bay-tpl").content.firstElementChild.cloneNode(true);
    $("bays").prepend(el);
    bay = { id: info.id, info, el, buf: { a: new Float32Array(N), x: new Float32Array(N), y: new Float32Array(N), g: new Float32Array(N) },
            n: 0, marks: [], last: null, cwStart: null, prevState: "IDLE", canvas: el.querySelector(".scope"), visited: new Set(["IDLE"]) };
    S.bays.set(info.id, bay);
    el.querySelector(".b-stop").addEventListener("click", async () => { await api(`/api/vboard/${info.id}/stop`, {}); poll(); });
    el.querySelector(".pcb-wrap").innerHTML = pcbSvg(info);
    el.querySelectorAll(".pcb .btn").forEach((b) => {
      const press = async () => {
        b.classList.add("pressed"); setTimeout(() => b.classList.remove("pressed"), 160);
        try { await api(`/api/vboard/${info.id}/${b.dataset.b}`, {}); log("", `${info.id}: ${b.dataset.b === "sos" ? "SOS held" : "CANCEL pressed"} on the board`); }
        catch (e) { log("warn", `${info.id}: ${e.message}`); }
      };
      b.addEventListener("click", press);
      b.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); press(); } });
    });
    renderStates(bay); renderHead(bay); renderRead(bay);
    if (info.status !== "running") onDone(info);
    return bay;
  }
  function removeBay(id) {
    const bay = S.bays.get(id);
    if (!bay) return;
    bay.el.remove(); S.bays.delete(id);
    if (!S.bays.size) $("empty").hidden = false;
  }
  function renderHead(bay) {
    const i = bay.info;
    bay.el.querySelector(".b-title").textContent = `${i.id}: ${i.title}`;
    bay.el.querySelector(".b-sub").textContent = `${PROFILE[S.scenById[i.scenario]?.profile] || ""} in ${i.city}, ${HW_LABEL[i.hw]} build, ${EXPECT[i.expected]}`
      + (i.by === "auto" ? ". Started by auto mode." : "");
    bay.el.querySelector(".clock").textContent = `${(bay.last?.t ?? i.t ?? 0).toFixed(1)} s`;
    bay.el.classList.toggle("done", i.status !== "running");
  }

  function onPacket(id, p) {
    const bay = S.bays.get(id);
    if (!bay) return;
    bay.last = p;
    for (const s of p.samples) {
      const k = bay.n % N;
      bay.buf.a[k] = Math.hypot(s[0], s[1], s[2]);
      bay.buf.x[k] = s[0]; bay.buf.y[k] = s[1];
      bay.buf.g[k] = Math.hypot(s[3], s[4], s[5]) / 100;
      bay.n++;
    }
    if (bay.captureAt != null && bay.n >= bay.captureAt && !bay.capture) {
      const cap = {}; for (const k of ["a", "x", "y", "g"]) cap[k] = bay.buf[k].slice();
      bay.capture = { buf: cap, n: bay.n, marks: bay.marks.slice() };
    }
    for (const e of p.events || []) {
      bay.marks.push({ n: bay.n, e });
      if ((e === "pre_alert" || e === "sos") && bay.captureAt == null) bay.captureAt = bay.n + 300;   // keep 3 s after impact
      const txt = { pre_alert: "impact confirmed, buzzer on, 15 s to cancel", alert: "nobody cancelled: alert queued",
                    cancelled: "rider pressed CANCEL", sos: "SOS: alert without a cancel window" }[e];
      log(e === "cancelled" ? "warn" : (e === "alert" || e === "sos" ? "alert" : ""), `${id}: ${txt}`, p.t);
    }
    if (p.state !== bay.prevState) {
      if (p.state === "CANCEL_WINDOW") bay.cwStart = p.t;
      bay.visited.add(p.state);
      bay.prevState = p.state;
      renderStates(bay);
    }
    renderPcb(bay); renderCountdown(bay); renderRead(bay);
    bay.el.querySelector(".clock").textContent = `${p.t.toFixed(1)} s`;
  }

  function onDone(info) {
    const bay = S.bays.get(info.id);
    if (!bay) return;
    bay.info = info;
    renderHead(bay); renderStates(bay); renderPcb(bay); renderCountdown(bay);
    const v = bay.el.querySelector(".verdict");
    const got = { alert: info.delivered_t != null ? "an alert reached the dispatcher" : "an alert was raised but never delivered",
                  none: "nothing happened", cancelled: "the rider cancelled", dead: "the board lost power and went silent",
                  stuck_pre_alert: "it got stuck before alerting", pre_alert: "it was still deciding" }[info.result] || info.result;
    const how = info.delivered_t != null ? ` by ${info.channel === "sms" ? "SMS" : "data"} at ${info.delivered_t.toFixed(0)} s` : "";
    const sev = info.severity ? `, severity ${info.severity}` : "";
    v.className = `verdict ${info.passed ? "pass" : "fail"}`;
    v.innerHTML = `<b>${info.passed ? "As expected" : "Not as expected"}</b>
      <span>It ${EXPECT[info.expected]}; ${got}${how}${sev}.</span>
      ${info.flags?.length ? `<span class="flags">${info.flags.map((f) => `<span class="flag">${esc(FLAG[f] || f)}</span>`).join("")}</span>` : ""}`;
    v.hidden = false;
    if (!S.seen.has(info.id)) {
      S.seen.add(info.id);
      const sc = S.score; sc.runs++; sc.pass += info.passed ? 1 : 0;
      if (info.expected === "alert") { sc.crashes++; sc.crashOk += info.passed ? 1 : 0; }
      if (info.expected === "none") { sc.quiet++; sc.falses += info.result !== "none" ? 1 : 0; }
      $("score").hidden = false;
      $("s-runs").textContent = sc.runs; $("s-pass").textContent = `${sc.pass} of ${sc.runs}`;
      $("s-crash").textContent = `${sc.crashOk} of ${sc.crashes}`; $("s-false").textContent = `${sc.falses} of ${sc.quiet}`;
      log(info.passed ? "ok" : "alert", `${info.id} finished ${info.passed ? "as expected" : "NOT as expected"}: ${got}${how}.`);
    }
    updateSlots(); renderScenarios();
  }

  // ---------------------------------------------------------------- state strip
  const STEPS = [
    ["IDLE", "Riding, watching motion"], ["ROLL_CHECK", "Impact: is the bike going down?"],
    ["INACTIVITY_CHECK", "Down: is the rider still?"], ["CANCEL_WINDOW", "Buzzer on, 15 s to cancel"],
    ["ALERT_SENT", "Alert raised"], ["DELIVERED", "Reached the dispatcher"],
  ];
  function renderStates(bay) {
    const bike = S.scenById[bay.info.scenario]?.profile === "two_wheeler";
    const st = bay.last?.state || bay.info.state;
    const delivered = bay.info.delivered_t != null;
    const cur = delivered ? "DELIVERED" : st;
    const idx = bay.info.result === "dead" ? -1 : STEPS.findIndex(([k]) => k === cur);
    bay.el.querySelector(".states").innerHTML = STEPS.map(([k, label], i) => {
      let cls = "";
      if (!bike && (k === "ROLL_CHECK" || k === "INACTIVITY_CHECK")) cls = "skip";
      else if (st === "CANCELLED" && k === "CANCEL_WINDOW") { cls = "now"; label = "Cancelled by the rider"; }
      else if (i === idx) cls = "now";
      else if (i < idx || bay.visited.has(k)) cls = "past";
      if (k === "ALERT_SENT" && bay.info.result === "dead") { cls = "now bad"; label = "Board dead: no power"; }
      return `<li class="${cls}">${esc(label)}</li>`;
    }).join("");
  }
  function renderCountdown(bay) {
    const box = bay.el.querySelector(".cw");
    const on = bay.last?.state === "CANCEL_WINDOW" && bay.cwStart != null && bay.info.status === "running";
    box.hidden = !on;
    if (!on) return;
    const left = Math.max(0, 15 - (bay.last.t - bay.cwStart));
    box.querySelector(".cw-s").textContent = Math.ceil(left);
    box.querySelector(".cw-fg").style.strokeDashoffset = String(169.6 * (1 - left / 15));
  }

  // ---------------------------------------------------------------- readouts
  function renderRead(bay) {
    const p = bay.last || {}, h = bay.info.hw_detail || {}, inc = S.incByUnit[bay.id];
    const rows = [];
    rows.push(["Speed (sim truth)", p.speed_true_kmh != null ? `${p.speed_true_kmh.toFixed(0)} km/h` : "–", ""]);
    if (h.gps || h.phone) rows.push(["Location", p.gps ? `${p.gps.lat.toFixed(4)}, ${p.gps.lon.toFixed(4)}` : "no fix", p.gps ? "ok" : "warn"]);
    else rows.push(["Location", "no GPS fitted", "bad"]);
    const dead = bay.info.result === "dead";
    rows.push(["12 V supply", dead ? "cut, board off" : (p.ext_power === false ? "cut, on backup cell" : "ok"), dead ? "bad" : (p.ext_power === false ? "warn" : "ok")]);
    rows.push(["Data link", (p.faults || []).includes("net_down") ? "down" : "up", (p.faults || []).includes("net_down") ? "bad" : "ok"]);
    if (p.mic_db != null) rows.push(["Sound", `${p.mic_db.toFixed(0)} dB`, p.mic_db > 110 ? "warn" : ""]);
    if (p.baro_max_hpa != null) rows.push(["Pressure", `${p.baro_max_hpa.toFixed(1)} hPa`, ""]);
    const f = (p.faults || []).filter((x) => x !== "net_down");
    if (f.length) rows.push(["Fault", f.join(", ").replace("_", " "), "bad"]);
    if (inc) {
      const where = inc.location?.lat == null ? "no location, call back" : (inc.ambulance_id ? `${inc.ambulance_id} (${inc.ambulance_type})` : inc.status.replace("_", " "));
      rows.push(["Dispatch", where, inc.location?.lat == null ? "bad" : (inc.ambulance_id ? "ok" : "")]);
      rows.push(["Twin model", `${inc.severity_class}, ${(inc.p_crash * 100).toFixed(0)}% crash`, ""]);
    }
    bay.el.querySelector(".read").innerHTML = rows.map(([k, v, c]) => `<dt>${esc(k)}</dt><dd class="${c}">${esc(v)}</dd>`).join("");
  }

  // ---------------------------------------------------------------- the board face
  function part(x, y, w, h, ref, name, fitted, missingTxt) {
    if (!fitted) return `<g><rect class="fp" x="${x}" y="${y}" width="${w}" height="${h}" rx="3"/>
      <text class="ref" x="${x}" y="${y - 4}">${ref}</text><text class="missing" x="${x + 4}" y="${y + h / 2 + 3}">${missingTxt || "not fitted"}</text></g>`;
    const pins = [];
    for (let i = 0; i < Math.floor(w / 7); i++) pins.push(`<rect class="pin" x="${x + 4 + i * 7}" y="${y - 3}" width="3" height="3"/><rect class="pin" x="${x + 4 + i * 7}" y="${y + h}" width="3" height="3"/>`);
    return `<g>${pins.join("")}<rect class="chip-body" x="${x}" y="${y}" width="${w}" height="${h}" rx="2"/>
      <text class="chip-lbl" x="${x + 4}" y="${y + h / 2 + 3}">${name}</text><text class="ref" x="${x}" y="${y - 6}">${ref}</text></g>`;
  }
  function pcbSvg(info) {
    const h = info.hw_detail || {};
    const imu = { mpu6050: "MPU6050", lsm6dso32: "LSM6DSO32", icm42688: "ICM-42688" }[h.imu] || h.imu;
    const radio = h.modem ? "A7670G 4G" : (h.phone ? "BLE to phone" : "Wi-Fi only");
    return `<svg class="pcb" viewBox="0 0 260 230" role="img" aria-label="Board ${esc(info.id)}: parts fitted and their state">
      <rect class="board" x="2" y="2" width="256" height="226" rx="12"/>
      <circle class="hole" cx="14" cy="14" r="5"/><circle class="hole" cx="246" cy="14" r="5"/>
      <circle class="hole" cx="14" cy="216" r="5"/><circle class="hole" cx="246" cy="216" r="5"/>
      <path class="trace t-sense" d="M58 58 H96 M58 104 H96 M58 150 V170 H96"/>
      <path class="trace t-radio" d="M164 84 H196 M164 120 H196"/>
      <path class="trace t-io" d="M130 140 V176 M110 140 V188 H70 M150 140 V188 H190"/>
      ${part(18, 44, 40, 26, "U2", imu, true)}
      ${part(18, 92, 40, 24, "U3", "GPS", h.gps, "GPS: none")}
      ${part(18, 138, 40, 24, "U5", "BARO", h.baro, "no baro")}
      ${part(96, 50, 68, 90, "U1", "ESP32", true)}
      ${part(196, 70, 50, 28, "U4", radio, h.modem || h.phone, radio)}
      ${part(196, 110, 50, 22, "U6", "MIC", h.mic, "no mic")}
      ${part(196, 26, 50, 22, "U7", "ADXL375", !!h.high_g, "no high-g")}
      ${part(176, 150, 70, 22, "BT1", "18650 cell", h.backup_cell, "no backup")}
      <text class="ref" x="96" y="44">${esc(info.id)}</text>
      <g><text class="ref" x="118" y="170">D1</text><circle class="led-lens" cx="130" cy="184" r="7"/></g>
      <g><text class="ref" x="60" y="182">BZ1</text><circle class="buzz" cx="62" cy="200" r="11"/><circle class="buzz-ring" cx="62" cy="200" r="14"/></g>
      <g class="btn cancel" data-b="cancel" tabindex="0" role="button" aria-label="Press CANCEL on the board">
        <text class="ref" x="100" y="200">SW1</text><rect x="96" y="204" width="28" height="18" rx="3"/><circle cx="110" cy="213" r="6"/></g>
      <g class="btn sos" data-b="sos" tabindex="0" role="button" aria-label="Hold SOS on the board">
        <text class="ref" x="140" y="200">SW2</text><rect x="136" y="204" width="28" height="18" rx="3"/><circle cx="150" cy="213" r="6"/></g>
      <text x="180" y="196">CANCEL / SOS</text><text class="ref" x="180" y="210">click to press</text>
      <rect class="dead" x="2" y="2" width="256" height="226" rx="12" visibility="hidden"/>
    </svg>`;
  }
  function renderPcb(bay) {
    const svg = bay.el.querySelector(".pcb");
    if (!svg) return;
    const p = bay.last || {}, alive = bay.info.status === "running" && bay.info.result !== "dead";
    svg.querySelector(".led-lens").classList.toggle("on", !!p.led && alive && (!p.buzzer || (Date.now() / 250 | 0) % 2 === 0));
    svg.querySelector(".buzz-ring").classList.toggle("on", !!p.buzzer && alive);
    svg.querySelector(".t-sense").classList.toggle("flow", alive && !REDUCED);
    const sending = alive && bay.info.delivered_t == null && p.state === "ALERT_SENT";
    svg.querySelector(".t-radio").classList.toggle("flow", sending && !REDUCED);
    svg.querySelector(".dead").setAttribute("visibility", bay.info.result === "dead" ? "visible" : "hidden");
  }

  // ---------------------------------------------------------------- scope
  function draw() {
    for (const bay of S.bays.values()) scope(bay);
    requestAnimationFrame(draw);
  }
  function scope(bay) {
    const frozen = bay.capture && bay.last && ["ALERT_SENT", "CANCELLED"].includes(bay.last.state);
    const src = frozen ? { buf: bay.capture.buf, n: bay.capture.n, marks: bay.capture.marks } : bay;
    const c = bay.canvas, dpr = devicePixelRatio || 1;
    const w = c.clientWidth, h = c.clientHeight;
    if (!w) return;
    if (c.width !== w * dpr) { c.width = w * dpr; c.height = h * dpr; }
    const key = `${frozen}|${src.n}|${w}`;
    if (bay.drawnKey === key) return;
    bay.drawnKey = key;
    const g = c.getContext("2d");
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, w, h);
    const n = Math.min(src.n, N), start = src.n - n;
    let peak = 2;
    for (let i = 0; i < n; i++) peak = Math.max(peak, src.buf.a[(start + i) % N]);
    const range = [4, 8, 16, 24, 40].find((r) => r >= peak * 1.1) || 40;
    const y = (v) => h / 2 - (v / range) * (h / 2 - 8);
    const x = (i) => (i / (N - 1)) * w;
    g.strokeStyle = "rgba(123, 224, 165, .09)"; g.lineWidth = 1;
    for (let k = 1; k < 10; k++) { g.beginPath(); g.moveTo((w * k) / 10, 0); g.lineTo((w * k) / 10, h); g.stroke(); }
    for (let k = 1; k < 8; k++) { g.beginPath(); g.moveTo(0, (h * k) / 8); g.lineTo(w, (h * k) / 8); g.stroke(); }
    g.strokeStyle = "rgba(123, 224, 165, .25)"; g.beginPath(); g.moveTo(0, h / 2); g.lineTo(w, h / 2); g.stroke();
    const fs = { mpu6050: 16, icm42688: 16, lsm6dso32: 32 }[bay.info.hw_detail?.imu] || 16;
    if (fs < range) {
      g.setLineDash([5, 5]); g.strokeStyle = "rgba(255, 107, 94, .7)";
      for (const v of [fs, -fs]) { g.beginPath(); g.moveTo(0, y(v)); g.lineTo(w, y(v)); g.stroke(); }
      g.setLineDash([]); g.fillStyle = "rgba(255, 107, 94, .9)"; g.font = "12px 'Barlow Condensed', sans-serif";
      g.fillText(`sensor limit ±${fs} g`, w - 120, y(fs) + 14);
    }
    const css = getComputedStyle(document.documentElement);
    const off = N - n;
    const line = (arr, col, width) => {
      g.strokeStyle = col; g.lineWidth = width; g.beginPath();
      for (let i = 0; i < n; i++) { const X = x(off + i), Y = y(arr[(start + i) % N]); i ? g.lineTo(X, Y) : g.moveTo(X, Y); }
      g.stroke();
    };
    line(src.buf.g, css.getPropertyValue("--ch4"), 1);
    line(src.buf.y, css.getPropertyValue("--ch3"), 1);
    line(src.buf.x, css.getPropertyValue("--ch2"), 1);
    line(src.buf.a, css.getPropertyValue("--ch1"), 1.6);
    g.font = "12px 'Barlow Condensed', sans-serif";
    for (const m of src.marks) {
      const i = m.n - start;
      if (i < 0) continue;
      const X = x(off + i);
      g.strokeStyle = m.e === "cancelled" ? "#ffc24a" : "#ff3b30"; g.lineWidth = 1.2;
      g.beginPath(); g.moveTo(X, 0); g.lineTo(X, h); g.stroke();
      g.fillStyle = g.strokeStyle;
      g.fillText({ pre_alert: "impact", alert: "alert", cancelled: "cancel", sos: "SOS" }[m.e] || m.e, X + 4, 14);
    }
    g.fillStyle = "rgba(238, 242, 234, .55)";
    g.fillText(`${range} g`, w - 34, 14); g.fillText(`−${range} g`, w - 38, h - 6);
    g.fillText(frozen ? "held: 3 s either side of the impact" : "live, last 6 s", 6, h - 6);
  }

  // ---------------------------------------------------------------- log
  function log(kind, text, t) {
    const li = document.createElement("li");
    li.className = kind;
    const now = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
    li.innerHTML = `<time>${now}${t != null ? `, board time ${t.toFixed(1)} s` : ""}</time>${esc(text)}`;
    const ol = $("log");
    ol.prepend(li);
    while (ol.children.length > 60) ol.lastChild.remove();
  }

  init().catch((e) => log("alert", `Bench failed to load: ${e.message}. Is the dashboard server running?`));
})();
