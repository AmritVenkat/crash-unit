// Shared helpers for the digital-twin pages: WebSocket with auto-reconnect, icons, data-source
// indicator, gauges, sparklines, the top-down car diagram, the detection-chain timeline, and
// UnitView (the full live sensor dashboard of one crash unit). No framework.
"use strict";
const CG = (() => {
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const LIVE = "LIVE HARDWARE";
  const NS = "http://www.w3.org/2000/svg";

  // ---------------------------------------------------------------- WebSocket, auto-reconnect
  function connect(onEvent, onStatus) {
    let ws = null, delay = 1000, closedByUs = false, watch = [];
    const open = () => {
      const url = `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`;
      onStatus("connecting");
      ws = new WebSocket(url);
      ws.onopen = () => { delay = 1000; onStatus("live"); if (watch.length) send({ type: "watch", units: watch }); };
      ws.onmessage = (m) => { try { onEvent(JSON.parse(m.data)); } catch (e) { console.error(e); } };
      ws.onclose = () => {
        if (closedByUs) return;
        onStatus("reconnecting");
        setTimeout(open, delay);
        delay = Math.min(delay * 2, 8000);
      };
      ws.onerror = () => ws.close();
    };
    const send = (obj) => { if (ws && ws.readyState === 1) ws.send(JSON.stringify(obj)); };
    open();
    return {
      send,
      watch(ids) { watch = ids.filter(Boolean); send({ type: "watch", units: watch }); },
      close() { closedByUs = true; ws && ws.close(); },
    };
  }

  async function api(path, opts = {}) {
    const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
    if (!r.ok) {
      const t = await r.text();
      let detail = t;
      try { detail = JSON.parse(t).detail || t; } catch { /* plain text */ }
      throw new Error(typeof detail === "string" ? detail : `${r.status}`);
    }
    return r.json();
  }

  function setConn(el, st) { el.className = `conn ${st}`; el.textContent = st === "live" ? "Live" : st === "connecting" ? "Connecting" : "Reconnecting"; }

  // one persistent data-source indicator in the app bar
  function setMode(el, dm) {
    if (!el || !dm) return;
    const live = dm.live_units && dm.live_units.length;
    el.className = `mode ${live ? "live" : ""}`;
    el.textContent = live ? `Hardware live: ${dm.live_units.join(", ")}` : "Simulation mode";
    el.title = live
      ? `Real signals from the ESP32: ${(dm.real_signals || []).join(", ")}. They carry a green dot. Every other value is simulated.`
      : `No ESP32 is connected. Every value is produced by virtual sensors.${dm.hardware_units && dm.hardware_units.length ? ` Known unit offline: ${dm.hardware_units.join(", ")}.` : ""}`;
  }
  const liveMark = (src) => (src === LIVE ? `<span class="live-dot" title="Measured by the real ESP32"></span>` : "");

  // ---------------------------------------------------------------- icons (24px, stroke)
  const P = {
    impact: '<path d="M12 2l2.4 5.6L20 6l-2.2 5.2L22 14l-5.4.9L16 21l-4-3.6L8 21l-.6-6.1L2 14l4.2-2.8L4 6l5.6 1.6z"/>',
    safing: '<path d="M12 3l8 3v6c0 4.5-3.4 8.3-8 9-4.6-.7-8-4.5-8-9V6z"/><path d="M8.5 12l2.5 2.5 4.5-5"/>',
    airbag: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="3"/><path d="M12 3v6M4.5 16.5l5-3M19.5 16.5l-5-3"/>',
    gps: '<path d="M12 22s7-6.2 7-12a7 7 0 10-14 0c0 5.8 7 12 7 12z"/><circle cx="12" cy="10" r="2.5"/>',
    severity: '<path d="M3 20h18"/><path d="M6 20v-6M10 20V9M14 20v-8M18 20V4"/>',
    cancel_window: '<circle cx="12" cy="13" r="8"/><path d="M12 9v4l2.5 2.5M9 2h6"/>',
    alert: '<path d="M4 18h16l-2-3v-4a6 6 0 10-12 0v4z"/><path d="M10 21h4"/>',
    detected: '<path d="M12 3a9 9 0 110 18 9 9 0 010-18z"/><path d="M12 8v5M12 16h.01"/>',
    dispatched: '<path d="M2 16V8h11v8M13 11h4l3 3v2h-7"/><circle cx="6.5" cy="17.5" r="1.8"/><circle cx="16.5" cy="17.5" r="1.8"/><path d="M7.5 10v4M5.5 12h4"/>',
    en_route: '<path d="M3 12h13M12 6l6 6-6 6"/>',
    on_scene: '<path d="M12 22s7-6.2 7-12a7 7 0 10-14 0c0 5.8 7 12 7 12z"/><path d="M12 7v6M9 10h6"/>',
    to_hospital: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M12 9v8M8 13h8"/>',
    closed: '<circle cx="12" cy="12" r="9"/><path d="M8 12.5l2.5 2.5L16 9.5"/>',
    false_alarm: '<circle cx="12" cy="12" r="9"/><path d="M9 9l6 6M15 9l-6 6"/>',
    waiting: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    shield: '<path d="M12 3l8 3v6c0 4.5-3.4 8.3-8 9-4.6-.7-8-4.5-8-9V6z"/>',
    play: '<path d="M7 5l12 7-12 7z"/>', pause: '<path d="M8 5v14M16 5v14"/>', bolt: '<path d="M13 2L4 14h7l-1 8 9-12h-7z"/>',
    ext: '<path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 01-1 1H5a1 1 0 01-1-1V7a1 1 0 011-1h5"/>',
  };
  const icon = (k, cls = "") => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" class="${cls}" aria-hidden="true">${P[k] || P.detected}</svg>`;
  const LOGO = `<svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M12 2.5l8 3v6.2c0 4.6-3.4 8.6-8 9.8-4.6-1.2-8-5.2-8-9.8V5.5z" fill="rgba(110,168,254,.15)" stroke="#6ea8fe" stroke-width="1.6"/><path d="M7 12.5h2.6l1.4-3 2 6 1.4-3H17" stroke="#e8eef7" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>`;

  // ---------------------------------------------------------------- timeline (detection chain)
  const STEP = {
    impact: ["Impact detected", "red"], detected: ["Detected", "red"], safing: ["Safing check", "amber"], airbag: ["Airbag decision", "amber"],
    gps: ["GPS fix", "blue"], severity: ["ML severity", "blue"], cancel_window: ["Cancel window", "amber"], alert: ["Alert sent", "red"],
    waiting: ["Waiting for ambulance", "amber"], dispatched: ["Ambulance dispatched", "blue"], en_route: ["En route", "blue"],
    on_scene: ["On scene", "violet"], to_hospital: ["To hospital", "violet"], closed: ["Closed", "green"], false_alarm: ["False alarm", ""],
  };
  // the app bar already says the whole page is simulated: drop the per-line "SIMULATED" tags the backend writes
  const unsim = (t) => String(t ?? "").replace(/\bSIMULATED\b,?\s*/g, "").replace(/\(\s*\)/g, "").replace(/\s{2,}/g, " ").replace(/\s+([,.:)])/g, "$1").trim();
  function timeline(tl, freshFrom = Infinity) {
    const t0 = tl.length ? Date.parse(tl[0].at) : 0;
    return `<ol class="tl">${tl.map((e, i) => {
      const [title, col] = STEP[e.step] || [e.step.replace(/_/g, " "), ""];
      const t = e.t_ms != null && e.t_ms < 1000 ? `+${(+e.t_ms).toFixed(e.t_ms < 10 ? 1 : 0)} ms`
        : `+${((Date.parse(e.at) - t0) / 1000).toFixed(1)} s`;
      return `<li class="c-${col} ${i >= freshFrom ? "fresh" : ""}"><span class="ic">${icon(e.step)}</span>
        <div class="body"><div class="title">${esc(title)}</div><div class="text">${esc(unsim(e.text))}</div></div><span class="t">${t}</span></li>`;
    }).join("")}</ol>`;
  }

  // ---------------------------------------------------------------- SVG gauges
  const polar = (cx, cy, r, deg) => { const a = (deg - 90) * Math.PI / 180; return [cx + r * Math.cos(a), cy + r * Math.sin(a)]; };
  function arc(cx, cy, r, a0, a1) {
    const [x0, y0] = polar(cx, cy, r, a0), [x1, y1] = polar(cx, cy, r, a1);
    return `M${x0.toFixed(2)} ${y0.toFixed(2)} A${r} ${r} 0 ${a1 - a0 > 180 ? 1 : 0} 1 ${x1.toFixed(2)} ${y1.toFixed(2)}`;
  }
  // 240-degree dial. zones: [[fraction, color], ...]. Returns markup; update with setDial().
  function dial({ id, label, unit, max, ticks = [], zones = [] }) {
    const A0 = -120, A1 = 120, cx = 80, cy = 80, r = 62;
    const zoneArcs = zones.map(([f0, f1, col]) => `<path d="${arc(cx, cy, r + 9, A0 + 240 * f0, A0 + 240 * f1)}" stroke="${col}" stroke-width="2" fill="none" opacity=".6"/>`).join("");
    const tickMarks = ticks.map((v) => { const a = A0 + 240 * (v / max); const [x0, y0] = polar(cx, cy, r - 10, a), [x1, y1] = polar(cx, cy, r - 16, a);
      return `<line x1="${x0}" y1="${y0}" x2="${x1}" y2="${y1}" stroke="rgba(148,170,205,.3)" stroke-width="1"/>`; }).join("");
    const [mx0, my0] = polar(cx, cy, r, A0), [mx1, my1] = polar(cx, cy, r, A1);
    const ends = `<text x="${mx0}" y="${my0 + 18}" font-size="9" fill="#7d8ca3" text-anchor="middle">0</text><text x="${mx1}" y="${my1 + 18}" font-size="9" fill="#7d8ca3" text-anchor="middle">${max}</text>`;
    return `<svg class="gauge" id="${id}" viewBox="0 0 160 140" role="img" aria-label="${esc(label)}">
      <path d="${arc(cx, cy, r, A0, A1)}" stroke="#1b2638" stroke-width="10" fill="none" stroke-linecap="round"/>
      <path class="val" d="${arc(cx, cy, r, A0, A1)}" stroke="#6ea8fe" stroke-width="10" fill="none" stroke-linecap="round" pathLength="100" stroke-dasharray="0 100" style="transition:stroke-dasharray .4s,stroke .3s"/>
      ${zoneArcs}
      ${tickMarks}${ends}
      <text class="read" x="80" y="84" font-size="26" font-weight="500" fill="#e8eef7" text-anchor="middle">–</text>
      <text x="80" y="100" font-size="10" fill="#8b98ad" text-anchor="middle">${esc(unit)}</text></svg>`;
  }
  function setDial(svg, v, max, color, text) {
    if (!svg) return;
    const f = Math.max(0, Math.min(1, (v ?? 0) / max));
    const p = svg.querySelector(".val");
    p.setAttribute("stroke-dasharray", `${(f * 100).toFixed(1)} 100`);
    if (color) p.setAttribute("stroke", color);
    svg.querySelector(".read").textContent = text ?? (v == null ? "–" : v);
  }
  function compass(id) {
    const cx = 60, cy = 60, ticks = Array.from({ length: 36 }, (_, i) => { const a = i * 10, long = a % 90 === 0;
      const [x0, y0] = polar(cx, cy, 50, a), [x1, y1] = polar(cx, cy, long ? 42 : 46, a);
      return `<line x1="${x0}" y1="${y0}" x2="${x1}" y2="${y1}" stroke="${long ? "#8b98ad" : "rgba(148,170,205,.25)"}" stroke-width="${long ? 1.5 : 1}"/>`; }).join("");
    const lbl = [["N", 0], ["E", 90], ["S", 180], ["W", 270]].map(([t, a]) => { const [x, y] = polar(cx, cy, 33, a); return `<text x="${x}" y="${y + 3.5}" font-size="10" font-weight="600" fill="${t === "N" ? "#f2555a" : "#8b98ad"}" text-anchor="middle">${t}</text>`; }).join("");
    return `<svg class="gauge" id="${id}" viewBox="0 0 120 120" role="img" aria-label="Heading">
      <circle cx="60" cy="60" r="54" fill="#0b111b" stroke="rgba(148,170,205,.14)"/>${ticks}${lbl}
      <g class="needle" style="transform-origin:60px 60px;transition:transform .5s"><path d="M60 22l6 38h-12z" fill="#6ea8fe"/><path d="M60 98l6-38h-12z" fill="#2a3850"/></g>
      <circle cx="60" cy="60" r="4" fill="#e8eef7"/></svg>`;
  }
  function setCompass(svg, deg) { if (svg && deg != null) svg.querySelector(".needle").style.transform = `rotate(${deg}deg)`; }

  function sigbars(bars, max = 5) {
    const cls = bars <= 0 ? "none" : bars <= 1 ? "weak" : "";
    return `<span class="sigbars ${cls}" role="img" aria-label="${bars} of ${max} bars">${Array.from({ length: max }, (_, i) => `<i class="${i < bars ? "on" : ""}" style="height:${4 + i * 3}px"></i>`).join("")}</span>`;
  }
  const bar = (pct, cls = "") => `<div class="bar ${cls}"><i style="width:${Math.max(0, Math.min(100, pct)).toFixed(0)}%"></i></div>`;

  // ---------------------------------------------------------------- sparkline (canvas)
  function spark(cv, series, opts = {}) {
    if (!cv) return;
    const dpr = devicePixelRatio || 1, W = cv.clientWidth, H = cv.clientHeight;
    if (!W) return;
    if (cv.width !== W * dpr) { cv.width = W * dpr; cv.height = H * dpr; }
    const c = cv.getContext("2d");
    c.setTransform(dpr, 0, 0, dpr, 0, 0);
    c.clearRect(0, 0, W, H);
    const all = series.flatMap((s) => s.data);
    if (!all.length) return;
    let lo = opts.min ?? Math.min(...all), hi = opts.max ?? Math.max(...all);
    if (hi - lo < (opts.span || 0.2)) { const m = (hi + lo) / 2; lo = m - (opts.span || 0.2) / 2; hi = m + (opts.span || 0.2) / 2; }
    const n = opts.n || Math.max(...series.map((s) => s.data.length));
    const x = (i) => (i / (n - 1)) * (W - 2) + 1, y = (v) => 2 + (1 - (v - lo) / (hi - lo)) * (H - 4);
    if (opts.zero && lo < 0 && hi > 0) { c.strokeStyle = "rgba(148,170,205,.12)"; c.beginPath(); c.moveTo(0, y(0)); c.lineTo(W, y(0)); c.stroke(); }
    for (const s of series) {
      const off = n - s.data.length;
      c.strokeStyle = s.color; c.lineWidth = s.w || 1.5; c.lineJoin = "round"; c.beginPath();
      s.data.forEach((v, i) => (i ? c.lineTo(x(i + off), y(v)) : c.moveTo(x(i + off), y(v))));
      c.stroke();
      if (s.fill) {
        c.lineTo(x(n - 1), H); c.lineTo(x(off), H); c.closePath();
        const g = c.createLinearGradient(0, 0, 0, H); g.addColorStop(0, s.fill); g.addColorStop(1, "transparent");
        c.fillStyle = g; c.fill();
      }
    }
  }

  // IMU crash window chart (2 s, 100 Hz)
  function imuChart(canvas, imu) {
    if (!canvas || !imu || !imu.accel_g) return;
    const dpr = window.devicePixelRatio || 1, W = canvas.clientWidth, H = canvas.clientHeight;
    canvas.width = W * dpr; canvas.height = H * dpr;
    const c = canvas.getContext("2d");
    c.scale(dpr, dpr);
    const a = imu.accel_g, n = a.length;
    const mag = a.map((v) => Math.hypot(v[0], v[1], v[2]));
    const lo = Math.min(-2, ...a.flat()), hi = Math.max(2, ...mag);
    const L = 34, B = 18, x = (i) => L + (i / (n - 1)) * (W - L - 6), y = (v) => 6 + (1 - (v - lo) / (hi - lo)) * (H - B - 6);
    c.strokeStyle = "rgba(148,170,205,.12)"; c.fillStyle = "#7d8ca3"; c.font = "10px 'JetBrains Mono', monospace"; c.lineWidth = 1;
    for (const g of [lo, 0, hi]) { c.beginPath(); c.moveTo(L, y(g)); c.lineTo(W - 6, y(g)); c.stroke(); c.fillText(`${g.toFixed(0)}g`, 2, y(g) + 3); }
    c.fillText("0 s", L, H - 3); c.fillText(`${(n / (imu.fs || 100)).toFixed(1)} s`, W - 34, H - 3);
    const line = (vals, col, w = 1.3) => { c.strokeStyle = col; c.lineWidth = w; c.beginPath(); vals.forEach((v, i) => (i ? c.lineTo(x(i), y(v)) : c.moveTo(x(i), y(v)))); c.stroke(); };
    line(a.map((v) => v[0]), "rgba(242,85,90,.75)"); line(a.map((v) => v[1]), "rgba(47,209,149,.75)"); line(a.map((v) => v[2]), "rgba(110,168,254,.75)"); line(mag, "#f5b53d", 2);
  }

  // ---------------------------------------------------------------- top-down car (India: right-hand drive)
  const SEATS = { driver: [96, 92, "Driver"], front_passenger: [44, 92, "Front"], rear_left: [38, 150, "Rear L"], rear_centre: [70, 150, "Rear C"], rear_right: [102, 150, "Rear R"] };
  function carSvg() {
    const seats = Object.entries(SEATS).map(([k, [x, y, l]]) => {
      const w = k.startsWith("rear") ? 26 : 30, h = 32;
      return `<g data-seat="${k}"><rect class="seat empty" x="${x - w / 2}" y="${y - h / 2}" width="${w}" height="${h}" rx="7"/>
        <path class="belt" d="M${x - 5} ${y}l3.5 3.5 6.5 -7" fill="none" opacity="0"/>
        <text class="lbl" x="${x}" y="${y + h / 2 + 11}">${l}</text></g>`;
    }).join("");
    return `<svg class="car" viewBox="0 0 140 230" role="img" aria-label="Top-down view of the cabin: seats, belts, airbags and doors">
      <path class="body" d="M30 22 Q70 4 110 22 Q124 30 126 52 L128 186 Q127 212 106 218 Q70 226 34 218 Q13 212 12 186 L14 52 Q16 30 30 22z"/>
      <path class="glass" d="M28 58 Q70 44 112 58 L106 74 Q70 66 34 74z"/>
      <path class="glass" d="M32 188 Q70 196 108 188 L112 202 Q70 212 28 202z"/>
      <line class="door" data-door="front_left" x1="12" y1="80" x2="12" y2="118"/><line class="door" data-door="front_right" x1="128" y1="80" x2="128" y2="118"/>
      <line class="door" data-door="rear_left" x1="12" y1="134" x2="12" y2="170"/><line class="door" data-door="rear_right" x1="128" y1="134" x2="128" y2="170"/>
      <path class="wheel" d="M86 80 a10 5 0 0 1 20 0"/>
      ${seats}
      <ellipse class="bag" cx="96" cy="80" rx="15" ry="11"/><ellipse class="bag b2" cx="44" cy="80" rx="15" ry="11"/></svg>`;
  }
  function setCar(svg, seats, airbag, doors) {
    if (!svg) return;
    if (seats) for (const [k, s] of Object.entries(seats.fields.seats || {})) {
      const g = svg.querySelector(`[data-seat="${k}"]`);
      if (!g) continue;
      const cls = !s.occupied ? "empty" : s.belted ? "belted" : "unbelted";
      g.querySelector(".seat").setAttribute("class", `seat ${cls}`);
      g.querySelector(".belt").setAttribute("opacity", s.occupied && s.belted ? "1" : "0");
      g.querySelector("text").textContent = SEATS[k][2] + (s.child_seat ? " · child" : "");
    }
    if (airbag) {
      svg.dataset.airbag = airbag.state;
      const b2 = svg.querySelector(".bag.b2"), front = seats && seats.fields.seats && seats.fields.seats.front_passenger;
      b2.style.display = front && front.occupied ? "" : "none";   // passenger bag suppressed on an empty seat
    }
    if (doors) for (const [k, v] of Object.entries(doors)) { const d = svg.querySelector(`[data-door="${k}"]`); if (d) d.setAttribute("class", `door ${v}`); }
  }

  // ---------------------------------------------------------------- UnitView: live dashboard of one unit
  const HIST = 60;    // samples kept for sparklines (2 Hz -> 30 s)
  function UnitView(root, { compact = false } = {}) {
    root.classList.add("unitview");
    root.innerHTML = `
      <section class="card uv-cabin"><div class="card-h"><h3>Cabin</h3><span class="aside" id="uv-occ"></span></div>
        ${carSvg()}
        <div class="car-legend"><span><i style="border-color:var(--ok);background:var(--ok-soft)"></i>Belted</span><span><i style="border-color:var(--crit);background:var(--crit-soft)"></i>No belt</span><span><i style="border-color:var(--faint);border-style:dashed"></i>Empty</span></div>
        <div class="airbag-state" id="uv-bag"><div><div class="k">Airbag</div><div class="v" id="uv-bag-v">Armed</div></div><div class="sim-note" id="uv-bag-note">Simulated controller</div></div></section>

      <section class="card uv-motion"><div class="card-h"><h3>Motion <span id="uv-imu-live"></span></h3><span class="aside" id="uv-imu-sensor"></span></div>
        <div class="uv-motion-grid">
          <div class="uv-g">${dial({ id: "uv-gdial", label: "Total acceleration", unit: "g total", max: 8, ticks: [0, 2, 4, 6, 8], zones: [[0, .31, "#2fd195"], [.31, .62, "#f5b53d"], [.62, 1, "#f2555a"]] })}
            <div class="uv-peak"><span class="k">Last safing peak</span><span class="num" id="uv-peak">–</span></div></div>
          <div class="uv-sparks">
            <div class="sp-row"><div class="sp-h"><span>Acceleration</span><span class="sp-legend"><b style="color:#f2555a">x</b> <span class="num" id="uv-ax">–</span><b style="color:#2fd195">y</b> <span class="num" id="uv-ay">–</span><b style="color:#6ea8fe">z</b> <span class="num" id="uv-az">–</span></span></div><canvas class="spark" id="uv-sp-a"></canvas></div>
            <div class="sp-row"><div class="sp-h"><span>Rotation</span><span class="sp-legend"><b style="color:#f2555a">x</b> <span class="num" id="uv-gx">–</span><b style="color:#2fd195">y</b> <span class="num" id="uv-gy">–</span><b style="color:#6ea8fe">z</b> <span class="num" id="uv-gz">–</span> <small class="muted">°/s</small></span></div><canvas class="spark" id="uv-sp-g"></canvas></div>
          </div>
        </div></section>

      <section class="card uv-pos"><div class="card-h"><h3>Position <span id="uv-gps-live"></span></h3><span class="aside" id="uv-fix"></span></div>
        <div class="uv-pos-grid">
          <div class="uv-speed">${dial({ id: "uv-speedo", label: "Speed", unit: "km/h", max: 160, ticks: [0, 40, 80, 120, 160] })}</div>
          <div class="uv-comp">${compass("uv-compass")}<div class="num uv-hdg" id="uv-hdg">–</div></div>
        </div>
        <div class="stats-grid uv-pos-stats">
          <div class="stat"><span class="k">Latitude</span><span class="v" id="uv-lat">–</span></div>
          <div class="stat"><span class="k">Longitude</span><span class="v" id="uv-lon">–</span></div>
          <div class="stat"><span class="k">Satellites</span><span class="v" id="uv-sats">–</span></div>
          <div class="stat"><span class="k">HDOP</span><span class="v" id="uv-hdop">–</span></div>
          <div class="stat"><span class="k">Altitude</span><span class="v" id="uv-alt">–</span></div>
        </div></section>

      <section class="card uv-power"><div class="card-h"><h3>Power and network</h3><span class="aside" id="uv-ign"></span></div>
        <div class="meter"><div class="row"><span class="k">Vehicle battery</span><span class="v" id="uv-batt">–</span></div><div id="uv-batt-bar"></div></div>
        <div class="meter"><div class="row"><span class="k">Backup supercap</span><span class="v" id="uv-cap">–</span></div><div id="uv-cap-bar"></div></div>
        <div class="meter"><div class="row"><span class="k" id="uv-energy-k">Fuel</span><span class="v" id="uv-energy">–</span></div><div id="uv-energy-bar"></div></div>
        <div class="uv-net"><div><span class="k">Network</span><span class="v" id="uv-net">–</span></div><div class="uv-sig"><span id="uv-bars"></span><span class="num muted" id="uv-rssi">–</span></div></div>
        <div class="stats-grid"><div class="stat"><span class="k">Cabin</span><span class="v" id="uv-temp">–</span></div>
          <div class="stat"><span class="k">Fire / smoke</span><span class="v" id="uv-fire">–</span></div>
          <div class="stat"><span class="k">Doors</span><span class="v" id="uv-doors">–</span></div></div></section>

      <section class="card uv-io"><div class="card-h"><h3>Unit controls <span id="uv-io-live"></span></h3><span class="aside">State <b class="num" id="uv-fw">–</b></span></div>
        <div class="lights">
          <div class="light" id="uv-l-cancel"><span class="lamp"></span>CANCEL</div>
          <div class="light red" id="uv-l-sos"><span class="lamp"></span>SOS</div>
          <div class="light" id="uv-l-led"><span class="lamp"></span>LED</div>
          <div class="light red" id="uv-l-buzz"><span class="lamp"></span>Buzzer</div>
        </div>
        <div class="uv-diag" id="uv-diag"></div></section>

      ${compact ? "" : `<section class="card uv-driver"><div class="card-h"><h3>Driver profile</h3><span class="sim-note">Placeholder person</span></div><div id="uv-driver"></div></section>`}`;
    const $ = (id) => root.querySelector(`#${id}`);
    const H = { ax: [], ay: [], az: [], gx: [], gy: [], gz: [] };
    let lastUnit = null;

    function push(k, v) { const a = H[k]; a.push(v ?? 0); if (a.length > HIST) a.shift(); }

    function update(s) {
      if (!s) return;
      if (lastUnit !== s.id) { for (const k in H) H[k].length = 0; lastUnit = s.id; }
      const S = s.sensors, imu = S.imu.fields, gps = S.gps.fields, veh = S.vehicle.fields, io = S.io.fields, seats = S.seats.fields, ab = S.airbag.fields;

      // cabin
      setCar(root.querySelector("svg.car"), S.seats, ab, veh.doors);
      $("uv-occ").textContent = `${seats.occupants} aboard, ${seats.belted} belted`;
      const bagState = ab.decision && !ab.decision.deploy && ab.state !== "deployed" ? "no_deploy" : ab.state;
      $("uv-bag").className = `airbag-state ${bagState}`;
      $("uv-bag-v").textContent = bagState === "no_deploy" ? "No deploy" : ab.state.replace(/_/g, " ") + (ab.stage2_fired ? " (2 stages)" : "");

      // motion
      push("ax", imu.accel_x_g); push("ay", imu.accel_y_g); push("az", imu.accel_z_g);
      push("gx", imu.gyro_x_dps); push("gy", imu.gyro_y_dps); push("gz", imu.gyro_z_dps);
      const mag = imu.accel_mag_g ?? 0;
      setDial($("uv-gdial"), mag, 8, mag < 2.5 ? "#2fd195" : mag < 5 ? "#f5b53d" : "#f2555a", mag.toFixed(2));
      $("uv-ax").textContent = fx(imu.accel_x_g, 2); $("uv-ay").textContent = fx(imu.accel_y_g, 2); $("uv-az").textContent = fx(imu.accel_z_g, 2);
      $("uv-gx").textContent = fx(imu.gyro_x_dps, 0); $("uv-gy").textContent = fx(imu.gyro_y_dps, 0); $("uv-gz").textContent = fx(imu.gyro_z_dps, 0);
      $("uv-imu-sensor").textContent = imu.mpu_ok === false ? "MPU6050 not found" : imu.sensor || "";
      $("uv-imu-live").innerHTML = liveMark(S.imu.source);
      $("uv-peak").textContent = S.safing ? `${fx(S.safing.fields.peak_g, 1)} g` : "–";
      spark($("uv-sp-a"), [{ data: H.ax, color: "#f2555a" }, { data: H.ay, color: "#2fd195" }, { data: H.az, color: "#6ea8fe" }], { n: HIST, span: 1.5, zero: true });
      spark($("uv-sp-g"), [{ data: H.gx, color: "#f2555a" }, { data: H.gy, color: "#2fd195" }, { data: H.gz, color: "#6ea8fe" }], { n: HIST, span: 20, zero: true });

      // position
      const lat = gps.lat ?? gps.last_known_lat, lon = gps.lon ?? gps.last_known_lon;
      setDial($("uv-speedo"), gps.speed_kmh, 160, "#6ea8fe", gps.speed_kmh == null ? "–" : Math.round(gps.speed_kmh));
      setCompass($("uv-compass"), gps.heading_deg);
      $("uv-hdg").textContent = gps.heading_deg == null ? "–" : `${Math.round(gps.heading_deg)}° ${cardinal(gps.heading_deg)}`;
      $("uv-lat").textContent = lat == null ? "–" : lat.toFixed(5); $("uv-lon").textContent = lon == null ? "–" : lon.toFixed(5);
      $("uv-sats").textContent = gps.satellites ?? "–"; $("uv-hdop").textContent = gps.hdop ?? "–";
      $("uv-alt").innerHTML = gps.altitude_m == null ? "–" : `${gps.altitude_m}<small>m</small>`;
      $("uv-fix").innerHTML = gps.tunnel ? `<span style="color:var(--warn)">In tunnel: last known fix</span>` : `${esc(gps.fix || "no")} fix`;
      $("uv-gps-live").innerHTML = liveMark(S.gps.source);

      // power and network
      const bv = veh.battery_v;
      $("uv-batt").textContent = bv == null ? "–" : `${bv.toFixed(2)} V`;
      $("uv-batt-bar").innerHTML = bar(((bv ?? 11) - 11) / 3.6 * 100, bv < 11.8 ? "crit" : bv < 12.2 ? "warn" : "");
      const cap = veh.backup_supercap_pct;
      $("uv-cap").textContent = cap == null ? "–" : `${cap.toFixed(0)} %`;
      $("uv-cap-bar").innerHTML = bar(cap ?? 0, cap < 30 ? "crit" : cap < 60 ? "warn" : "accent");
      const ev = veh.energy === "EV", en = ev ? veh.battery_soc_pct : veh.fuel_pct;
      $("uv-energy-k").textContent = ev ? "EV battery" : `Fuel (${veh.energy || "petrol"})`;
      $("uv-energy").textContent = en == null ? "–" : `${en.toFixed(0)} %`;
      $("uv-energy-bar").innerHTML = bar(en ?? 0, en < 15 ? "crit" : en < 25 ? "warn" : "");
      $("uv-net").textContent = veh.network || "–";
      $("uv-bars").innerHTML = sigbars(veh.gsm_bars ?? 0);
      $("uv-rssi").textContent = veh.gsm_rssi_dbm == null ? "" : `${veh.gsm_rssi_dbm} dBm`;
      $("uv-temp").innerHTML = veh.cabin_temp_c == null ? "–" : `${veh.cabin_temp_c.toFixed(1)}<small>°C</small>`;
      $("uv-fire").innerHTML = veh.fire_smoke ? `<span style="color:var(--crit)">Detected</span>` : "None";
      const dv = Object.values(veh.doors || {}), bad = dv.filter((d) => d !== "closed");
      $("uv-doors").innerHTML = !dv.length ? "–" : bad.length ? `<span style="color:${bad.includes("jammed") ? "var(--crit)" : "var(--warn)"}">${bad.length} ${bad.includes("jammed") ? "jammed" : "open"}</span>` : "Closed";
      $("uv-ign").textContent = `Ignition ${veh.ignition || "–"}`;

      // controls
      const lamp = (id, on) => $(id).classList.toggle("on", !!on);
      lamp("uv-l-cancel", io.cancel_pressed); lamp("uv-l-sos", io.sos_pressed); lamp("uv-l-led", io.led_on); lamp("uv-l-buzz", io.buzzer_on);
      $("uv-fw").textContent = io.firmware_state || "–";
      $("uv-io-live").innerHTML = liveMark(S.io.source);
      const dg = S.diagnostics && S.diagnostics.fields;
      if (dg) $("uv-diag").innerHTML = `<div class="uv-health">${Object.entries(dg.sensor_health || {}).map(([k, v]) => `<span class="hchip ${v === "ok" ? "" : "bad"}">${esc(k.replace(/_/g, " "))}</span>`).join("")}</div>
        <dl class="kv-list"><dt>Self-test</dt><dd style="color:${dg.self_test === "PASS" ? "var(--ok)" : "var(--crit)"}">${esc(dg.self_test)}</dd>
        <dt>Firmware</dt><dd>${esc(dg.firmware_version)}</dd><dt>Uptime</dt><dd>${dur(dg.uptime_s)}</dd></dl>`;

      // driver
      const d = S.driver && S.driver.fields, box = $("uv-driver");
      if (box && d) box.innerHTML = `<div class="drv-top"><div><div class="drv-name">${esc(d.name)}</div><div class="muted">${esc(d.vehicle_model)} · <span class="num">${esc(d.number_plate)}</span></div></div>
          <div class="drv-blood"><span class="k">Blood</span><span class="num">${esc(d.blood_group)}</span></div></div>
        <dl class="kv-list"><dt>Allergies</dt><dd>${esc(d.allergies || "none")}</dd>
        ${(d.emergency_contacts || []).map((c) => `<dt>${esc(c.relation)}</dt><dd>${esc(c.name)}<br><span class="muted">${esc(c.phone)}</span></dd>`).join("")}</dl>`;
    }
    return { update, root };
  }
  const fx = (v, d) => (v == null ? "–" : (+v).toFixed(d));
  const cardinal = (deg) => ["N", "NE", "E", "SE", "S", "SW", "W", "NW"][Math.round(((deg % 360) + 360) % 360 / 45) % 8];
  const dur = (s) => (s == null ? "–" : s < 3600 ? `${Math.floor(s / 60)} min ${s % 60} s` : `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min`);

  const sevClass = (c) => ({ critical: "crit", severe: "sev", moderate: "mod", minor: "min", manual_sos: "sos" }[c] || "none");
  const sevLabel = (c) => (c === "manual_sos" ? "SOS" : c === "none" ? "No crash" : c);
  const SEV_COL = { crit: "#f2555a", sev: "#ff7a45", mod: "#f5b53d", min: "#2fd195", sos: "#a78bfa", none: "#5a6880" };
  const statusLabel = (s) => ({ cancel_window: "Cancel window", en_route: "En route", on_scene: "On scene", to_hospital: "To hospital", false_alarm: "False alarm" }[s] || s.charAt(0).toUpperCase() + s.slice(1).replace(/_/g, " "));
  const ago = (iso) => { const s = Math.max(0, (Date.now() - Date.parse(iso)) / 1000); return s < 60 ? `${s.toFixed(0)}s ago` : s < 3600 ? `${Math.floor(s / 60)}m ago` : `${Math.floor(s / 3600)}h ago`; };
  const pretty = (k) => String(k || "").replace(/_/g, " ");

  return { esc, connect, api, setConn, setMode, liveMark, icon, LOGO, timeline, dial, setDial, compass, setCompass, sigbars, bar, spark,
    imuChart, carSvg, setCar, UnitView, unsim, sevClass, sevLabel, SEV_COL, statusLabel, ago, pretty, LIVE };
})();
