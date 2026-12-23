// Digital-twin control room. All state arrives over the WebSocket (/ws): a hello, then small events.
"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const { esc } = CG;
  const S = { incidents: new Map(), amb: new Map(), units: new Map(), hosp: new Map(), sel: null, selDetail: null, selUnit: null,
    city: "", filter: "all", cities: {}, settings: {}, dataMode: null, model: "", tlLen: 0 };
  const AMB_COL = { available: "#2fd195", dispatched: "#6ea8fe", en_route: "#6ea8fe", on_scene: "#ff7a45", to_hospital: "#a78bfa" };
  const OPEN = (s) => !["closed", "false_alarm"].includes(s);
  const DETAIL_Z = 10;
  $("logo").insertAdjacentHTML("afterbegin", CG.LOGO);
  $("de-ic").innerHTML = CG.icon("impact");

  // ---------------------------------------------------------------- map
  const map = L.map("map", { zoomControl: false, preferCanvas: true, minZoom: 4, maxZoom: 16 }).setView([20.5, 78.5], 5);
  L.control.zoom({ position: "bottomright" }).addTo(map);
  map.createPane("labels").style.zIndex = 350;
  map.getPane("labels").style.pointerEvents = "none";
  const ESRI = "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/";
  L.tileLayer(`${ESRI}World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}`, { maxZoom: 16, attribution: "Tiles © Esri, HERE, Garmin, © OpenStreetMap contributors" }).addTo(map);
  L.tileLayer(`${ESRI}World_Dark_Gray_Reference/MapServer/tile/{z}/{y}/{x}`, { maxZoom: 16, pane: "labels" }).addTo(map);
  const svgR = L.svg({ padding: 0.5 });
  const layers = { amb: L.layerGroup(), veh: L.layerGroup(), hosp: L.layerGroup(), cities: L.layerGroup().addTo(map),
    inc: L.layerGroup().addTo(map), route: L.layerGroup().addTo(map) };
  const mk = { amb: new Map(), veh: new Map(), inc: new Map(), city: new Map() };

  function detailLevel() {
    const z = map.getZoom() >= DETAIL_Z;
    for (const k of ["amb", "veh", "hosp"]) (z ? map.addLayer(layers[k]) : map.removeLayer(layers[k]));
    z ? map.removeLayer(layers.cities) : map.addLayer(layers.cities);
    $("map-hint").classList.toggle("off", z);
  }
  map.on("zoomend", detailLevel);

  function fitCity(c) {
    if (c && S.cities[c]) { const [a, b, o, p] = S.cities[c].box; map.flyToBounds([[a, o], [b, p]], { duration: .8 }); }
    else { const bs = Object.values(S.cities).map((x) => x.box); if (bs.length) map.fitBounds([[Math.min(...bs.map((b) => b[0])), Math.min(...bs.map((b) => b[2]))], [Math.max(...bs.map((b) => b[1])), Math.max(...bs.map((b) => b[3]))]], { padding: [40, 40] }); }
  }

  // city clusters (shown when zoomed out)
  function cityClusters() {
    for (const [c, meta] of Object.entries(S.cities)) {
      const amb = [...S.amb.values()].filter((a) => a.city === c);
      const free = amb.filter((a) => a.status === "available").length;
      const open = [...S.incidents.values()].filter((i) => i.city === c && OPEN(i.status)).length;
      const html = `<div class="city-cl"><span class="n" style="background:${free / Math.max(1, amb.length) < .5 ? "var(--warn)" : "var(--ok)"}">${free}</span>
        <span class="t"><b>${esc(c)}</b><span class="${open ? "hot" : ""}">${open ? `${open} open incident${open > 1 ? "s" : ""}` : `${free} of ${amb.length} ambulances free`}</span></span></div>`;
      let m = mk.city.get(c);
      if (!m) {
        const [a, b, o, p] = meta.box;
        m = L.marker([(a + b) / 2, (o + p) / 2], { icon: L.divIcon({ className: "", html, iconSize: null }), keyboard: true, title: c }).addTo(layers.cities);
        m.on("click", () => fitCity(c));
        mk.city.set(c, m);
        m._html = html;
      } else if (m._html !== html) { m.setIcon(L.divIcon({ className: "", html, iconSize: null })); m._html = html; }
    }
  }

  function ambMarker(a) {
    let m = mk.amb.get(a.id);
    const sel = S.selDetail && S.selDetail.ambulance_id === a.id;
    if (!m) {
      m = L.circleMarker([a.lat, a.lon], { radius: 5, weight: 1.5, color: "#0b0f16", fillOpacity: 1 }).addTo(layers.amb);
      m.on("click", () => { const x = S.amb.get(a.id); if (x && x.incident) select(x.incident); });
      mk.amb.set(a.id, m);
    }
    m.setLatLng([a.lat, a.lon]).setStyle({ fillColor: AMB_COL[a.status] || "#8b98ad", fillOpacity: a.status === "available" && a.returning ? .55 : 1,
      radius: sel ? 8 : a.type === "ALS" ? 5.5 : 4.5, color: sel ? "#fff" : "#0b0f16", weight: sel ? 2 : 1.5 });
    m.bindTooltip(`<b>${a.id}</b> ${a.type}, ${CG.statusLabel(a.status).toLowerCase()}${a.eta_min ? `, ETA ${a.eta_min} min` : ""}`);
  }

  function vehMarker(u) {
    const [id, lat, lon, , , state, kind] = u;
    if (lat == null) return;
    let m = mk.veh.get(id);
    if (!m) {
      m = L.circleMarker([lat, lon], kind === "hardware" ? { radius: 7, weight: 2.5, color: "#2fd195", fillOpacity: .25 } : { radius: 2.5, weight: 0, fillOpacity: .8 }).addTo(layers.veh);
      m.on("click", () => { showTab("units"); selectUnit(id); });
      mk.veh.set(id, m);
    }
    m.setLatLng([lat, lon]).setStyle({ fillColor: state === "incident" ? "#f2555a" : kind === "hardware" ? "#2fd195" : state === "tunnel" ? "#3b4a63" : "#8b98ad" });
    m.bindTooltip(`${id}${kind === "hardware" ? " (ESP32)" : ""}${state === "tunnel" ? ", in tunnel" : ""}`);
  }

  function incMarker(inc) {
    let m = mk.inc.get(inc.id);
    if (!OPEN(inc.status)) { if (m) { layers.inc.removeLayer(m); mk.inc.delete(inc.id); } return; }
    const col = CG.SEV_COL[CG.sevClass(inc.severity_class)];
    const icon = L.divIcon({ className: "", html: `<div class="inc-mk ${inc.id === S.sel ? "sel" : ""}" style="--c:${inc.status === "cancel_window" ? "#f5b53d" : col}"><i></i></div>`, iconSize: [18, 18], iconAnchor: [9, 9] });
    if (inc.location.lat == null) { if (m) { layers.inc.removeLayer(m); mk.inc.delete(inc.id); } return; }  // board had no location source
    if (!m) { m = L.marker([inc.location.lat, inc.location.lon], { icon, zIndexOffset: 1000 }).addTo(layers.inc); m.on("click", () => select(inc.id)); mk.inc.set(inc.id, m); }
    else m.setIcon(icon);
    m.bindTooltip(`<b>${inc.id}</b> ${CG.sevLabel(inc.severity_class)}, ${CG.statusLabel(inc.status).toLowerCase()}`);
  }

  function drawRoute() {
    layers.route.clearLayers();
    const inc = S.sel && S.incidents.get(S.sel);
    if (!inc || !OPEN(inc.status) || inc.location.lat == null) return;
    const a = inc.ambulance_id && S.amb.get(inc.ambulance_id);
    const scene = [inc.location.lat, inc.location.lon];
    const h = inc.hospital_id && S.hosp.get(inc.hospital_id);
    const toHosp = a && a.status === "to_hospital";
    if (a && a.path && a.incident === inc.id) {
      const col = toHosp ? "#a78bfa" : "#6ea8fe";
      L.polyline(a.path, { renderer: svgR, color: col, weight: 9, opacity: .16, interactive: false }).addTo(layers.route);
      L.polyline(a.path, { renderer: svgR, color: col, weight: 3, opacity: .95, className: "route-flow", interactive: false }).addTo(layers.route);
    }
    if (h && !toHosp) L.polyline([scene, [h.lat, h.lon]], { renderer: svgR, color: "#a78bfa", weight: 2, opacity: .7, dashArray: "4 8", interactive: false }).addTo(layers.route);
  }

  // ---------------------------------------------------------------- feed
  const feed = $("incidents"), liById = new Map();
  const FILTERS = { all: () => true, active: (i) => OPEN(i.status), cw: (i) => i.status === "cancel_window", closed: (i) => i.status === "closed", fa: (i) => i.status === "false_alarm" };
  const visible = (i) => (!S.city || i.city === S.city) && FILTERS[S.filter](i);
  function liHtml(inc) {
    const sc = CG.sevClass(inc.severity_class), a = inc.ambulance_id && S.amb.get(inc.ambulance_id);
    const eta = OPEN(inc.status) && a && a.incident === inc.id && a.eta_min != null && a.status !== "on_scene" ? `<span class="eta">${a.eta_min} min</span>` : "";
    return `<div class="li-1"><span class="id">${esc(inc.id)}<span class="city">${esc(inc.city)}</span></span><span class="ago" data-t="${esc(inc.created_at)}">${CG.ago(inc.created_at)}</span></div>
      <div class="li-2"><span class="left"><span class="sev ${sc}">${esc(CG.sevLabel(inc.severity_class))}</span><span class="what">${esc(inc.trigger === "manual" ? "SOS button" : CG.pretty(inc.event_class))}</span></span>
        <span class="pill s-${inc.status}">${esc(CG.statusLabel(inc.status))}</span></div>
      <div class="li-3"><span>${esc(inc.unit_id)}${inc.unit_kind === "hardware" ? '<span class="hw-tag">ESP32</span>' : ""}</span><span>${inc.ambulance_id ? `${esc(inc.ambulance_id)} ${eta}` : inc.waiting ? "waiting" : ""}</span></div>`;
  }
  function upsertLi(inc, isNew) {
    let li = liById.get(inc.id);
    if (!li) {
      li = document.createElement("li");
      li.tabIndex = 0;
      li.setAttribute("role", "button");
      li.addEventListener("click", () => select(inc.id));
      li.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); select(inc.id); } });
      liById.set(inc.id, li);
      feed.prepend(li);
      if (isNew) { li.classList.add("new"); setTimeout(() => li.classList.remove("new"), 600); }
      while (feed.children.length > 200) { const last = feed.lastElementChild; liById.delete([...liById].find(([, v]) => v === last)?.[0]); last.remove(); }
    }
    li.className = `sv-${CG.sevClass(inc.severity_class)} ${OPEN(inc.status) ? "" : "done"} ${li.classList.contains("new") ? "new" : ""}`;
    li.setAttribute("aria-selected", String(inc.id === S.sel));
    li.hidden = !visible(inc);
    li.innerHTML = liHtml(inc);
  }
  function refilter() { for (const i of S.incidents.values()) upsertLi(i); stats(); }
  setInterval(() => { for (const el of feed.querySelectorAll(".ago")) el.textContent = CG.ago(el.dataset.t); }, 5000);
  $("chips").addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    S.filter = b.dataset.f;
    for (const x of $("chips").children) x.setAttribute("aria-checked", String(x === b));
    refilter();
  });

  // ---------------------------------------------------------------- detail
  async function select(id) {
    const prev = S.sel;
    S.sel = id;
    for (const [k, li] of liById) li.setAttribute("aria-selected", String(k === id));
    const inc = S.incidents.get(id);
    if (!inc) return;
    if (prev && S.incidents.get(prev)) incMarker(S.incidents.get(prev));
    incMarker(inc);
    const prevAmb = S.selDetail && S.selDetail.ambulance_id;
    try { S.selDetail = await CG.api(`/api/twin/incidents/${encodeURIComponent(id)}`); } catch { S.selDetail = { ...inc }; }
    if (S.sel !== id) return;
    S.tlLen = Infinity;
    renderDetail(true);
    for (const aid of [prevAmb, S.selDetail.ambulance_id]) { const a = aid && S.amb.get(aid); if (a) ambMarker(a); }
    drawRoute();
    if (inc.location.lat != null) map.flyTo([inc.location.lat, inc.location.lon], Math.max(map.getZoom(), 12), { duration: .9 });
  }

  function focusHtml(d) {
    const a = d.ambulance_id && S.amb.get(d.ambulance_id);
    if (d.status === "cancel_window") return `<div class="focus cw"><div class="big num" id="d-n">10<small>seconds</small></div>
      <div class="what"><b>Cancel window open</b>The occupant can still cancel. The alert goes out when the timer ends.</div>
      <button class="btn" id="d-cancel">Cancel as operator</button></div>`;
    if (OPEN(d.status) && !d.ambulance_id) return `<div class="focus out"><span class="ic">${CG.icon(d.waiting ? "waiting" : "alert")}</span>
      <div class="what"><b>${d.waiting ? "Waiting for a free ambulance" : "Alert sent"}</b>${d.waiting ? `Every ambulance in ${esc(d.city)} is busy. The first one to free up is sent.` : "Choosing the nearest ambulance."}</div></div>`;
    if (OPEN(d.status)) {
      const st = a ? a.status : d.status, eta = a && a.eta_min != null ? a.eta_min : d.eta_min;
      const big = st === "on_scene" ? `<div class="big">${CG.icon("on_scene")}<small>on scene</small></div>`
        : `<div class="big num">${eta == null ? "–" : eta < 1 ? "<1" : Math.round(eta)}<small>min ETA</small></div>`;
      return `<div class="focus disp">${big}<div class="what"><b>${esc(d.ambulance_id)} <span class="muted">${esc(d.ambulance_type || "")}</span></b>
        ${esc(CG.statusLabel(st))}${st === "to_hospital" ? " to " : ", then to "}${esc(d.hospital_name || "hospital")}</div></div>`;
    }
    if (d.status === "closed") return `<div class="focus out done-ok"><span class="ic">${CG.icon("closed")}</span><div class="what"><b>Incident closed</b>${esc(d.hospital_name ? `Handed over at ${d.hospital_name}` : "Treated on scene")}</div></div>`;
    return `<div class="focus out"><span class="ic">${CG.icon("false_alarm")}</span><div class="what"><b>False alarm</b>No ambulance was sent.</div></div>`;
  }

  function renderDetail(fresh) {
    const box = $("detail"), d = S.selDetail;
    if (!d) return;
    if (fresh || !box.querySelector("#d-head")) {
      S.actFor = null;
      box.innerHTML = `<div class="d-head" id="d-head"></div><div id="d-focus"></div>
        <section class="card" id="d-act" hidden><div class="card-h"><h3>Dispatcher actions</h3><span class="aside">override the automatic choice</span></div><div id="d-act-body"></div></section>
        <section class="card" id="d-contact"><div class="card-h"><h3>Family and calls</h3><span class="aside" id="d-notif"></span></div><div id="d-contact-body"><p class="note-s">Loading…</p></div></section>
        <section class="card"><div class="card-h"><h3>Detection chain</h3><span class="aside" id="d-steps"></span></div><div id="d-chain"></div></section>
        <div class="two">
          <section class="card"><div class="card-h"><h3>Airbag</h3><span class="sim-note">Simulated</span></div><div id="d-bag"></div></section>
          <section class="card"><div class="card-h"><h3>Classifier</h3><span class="aside num" id="d-inf"></span></div><div id="d-ml"></div></section>
        </div>
        <section class="card"><div class="card-h"><h3>Impact window</h3><span class="aside">2 s at 100 Hz</span></div><canvas class="imu" id="d-imu"></canvas>
          <div class="imu-legend"><span><b style="color:#f2555a">x</b></span><span><b style="color:#2fd195">y</b></span><span><b style="color:#6ea8fe">z</b></span><span><b style="color:#f5b53d">total</b></span><span>acceleration in g</span></div></section>
        <section class="card"><div class="card-h"><h3>Location and occupants</h3><span class="aside" id="d-fix"></span></div><div class="facts" id="d-loc"></div></section>
        <section class="card"><details class="more"><summary>eCall alert payload (EN 15722 MSD, JSON)</summary><pre class="json" id="d-msd"></pre></details></section>`;
      requestAnimationFrame(() => CG.imuChart($("d-imu"), d.imu));
    }
    const sc = CG.sevClass(d.severity_class);
    $("d-head").innerHTML = `<div class="row1"><h2>${esc(d.id)}</h2><span class="pill s-${d.status}">${esc(CG.statusLabel(d.status))}</span></div>
      <div class="d-sev"><span class="sev ${sc}">${esc(CG.sevLabel(d.severity_class))}</span><span class="score">${d.severity_score} / 100</span>${d.direction && d.direction !== "none" ? `<span class="muted">${esc(d.direction)} impact</span>` : ""}</div>
      <div class="d-raw num"><span title="Change in speed over the impact (Delta-V)">ΔV <b>${d.delta_v_kmh ?? (d.features && d.features.delta_v_kmh != null ? d.features.delta_v_kmh.toFixed(1) : "–")}</b> km/h</span><span title="Peak acceleration">peak <b>${d.peak_g ?? (d.features ? d.features.peak_g.toFixed(1) : "–")}</b> g</span>${d.gps_fix === false ? '<span class="gps-bad" title="No GPS fix: location is last known and the speed gate failed open">GPS_FIX=false</span>' : ""}</div>
      <div class="sub"><b>${esc(d.city)}</b>, ${esc(d.unit_id)}${d.unit_kind === "hardware" ? '<span class="hw-tag">ESP32</span>' : ""}. ${d.trigger === "manual" ? "SOS pressed" : "Automatic trigger"} ${CG.ago(d.created_at)}.</div>`;
    $("d-focus").innerHTML = focusHtml(d);
    renderActions(d);
    if (fresh) loadContact(d.id);
    const cb = $("d-cancel");
    if (cb) cb.onclick = () => CG.api(`/api/twin/incidents/${encodeURIComponent(d.id)}/cancel`, { method: "POST", body: JSON.stringify({ by: "operator" }) }).catch(() => {});
    $("d-chain").innerHTML = CG.timeline(d.timeline, S.tlLen);
    S.tlLen = d.timeline.length;
    $("d-steps").textContent = `${d.timeline.length} steps`;

    const ab = d.airbag;
    $("d-bag").innerHTML = ab ? `<div class="decision ${ab.deploy ? "deploy" : "hold"}">${ab.deploy ? `Deploy${ab.stage2 ? ", 2 stages" : ""}` : "No deploy"}</div>
      <div class="facts">
        <div class="fact-row"><span class="k">Time to fire</span><span class="v">${ab.time_to_fire_ms != null ? ab.time_to_fire_ms + " ms" : "–"}</span></div>
        ${ab.stage2 ? `<div class="fact-row"><span class="k">Stage 2 delay</span><span class="v">+${ab.stage2_delay_ms} ms</span></div>` : ""}
        <div class="fact-row"><span class="k">Safing sensor</span><span class="v" style="color:${ab.safing_agrees ? "var(--ok)" : "var(--warn)"}">${ab.safing_peak_g} g, ${ab.safing_agrees ? "agrees" : "disagrees"}</span></div>
      </div><p class="note-s">${esc(CG.unsim(ab.reason))}</p>`
      : `<div class="decision" style="color:var(--muted)">Not evaluated</div><p class="note-s">SOS button press: no impact, so no airbag decision.</p>`;

    const pc = d.p_crash ?? 0, pcCls = pc >= .5 ? "crit" : "";
    $("d-inf").textContent = d.inference_ms != null ? `${d.inference_ms} ms` : "";
    $("d-ml").innerHTML = `<div class="prob"><div class="row"><span class="muted">Crash probability</span><b style="color:${pc >= .5 ? "var(--crit)" : "var(--ok)"}">${(pc * 100).toFixed(0)}%</b></div>${CG.bar(pc * 100, pcCls)}</div>
      <div class="cls">${Object.entries(d.top_probs || {}).slice(0, 3).map(([k, v]) => `<div class="r"><span class="lab">${esc(CG.pretty(k))}${CG.bar(v * 100, "accent")}</span><span class="p">${(v * 100).toFixed(0)}%</span></div>`).join("")}</div>
      ${d.anomaly != null ? `<div class="prob"><div class="row"><span class="muted" title="IsolationForest trained on normal riding only: how unlike the road this window is">Unlike normal riding</span><b>${(d.anomaly * 100).toFixed(0)}%</b></div>${CG.bar(d.anomaly * 100, d.anomaly >= .8 ? "crit" : "accent")}</div>` : ""}
      ${d.fusion ? `<p class="truth" title="Sensors fitted: ${esc(d.fusion.available.join(", "))}">Second opinion: ${esc(d.fusion.verdict)}</p>` : ""}
      ${d.truth_label ? `<p class="truth">Simulated ground truth: ${esc(CG.pretty(d.truth_label))}</p>` : ""}`;

    const L0 = d.location;
    $("d-fix").innerHTML = L0.trusted ? "GPS fix" : (L0.lat == null ? `<span style="color:var(--crit)">LOCATION UNKNOWN</span>` : `<span style="color:var(--warn)">Last known position</span>`);
    $("d-loc").innerHTML = `
      <div class="fact-row"><span class="k">Position</span><span class="v">${L0.lat == null ? esc(L0.note || "unknown: call back to get the location") : `${L0.lat.toFixed(5)}, ${L0.lon.toFixed(5)}`}</span></div>
      <div class="fact-row"><span class="k">Heading, speed</span><span class="v">${L0.heading_deg ?? "–"}°, ${L0.speed_kmh ?? "–"} km/h</span></div>
      <div class="fact-row"><span class="k">Occupants</span><span class="v">${d.occupants}, ${Math.round(d.belts_frac * 100)}% belted</span></div>
      ${(d.notes || []).map((n) => `<div class="fact-row"><span class="k">Note</span><span class="v" style="font-family:var(--ui)">${esc(CG.unsim(n))}</span></div>`).join("")}`;
    $("d-msd").textContent = d.msd ? JSON.stringify({ ...d.msd, optionalAdditionalData: { ...d.msd.optionalAdditionalData, imu_window: "(200 samples, see the impact window chart)" } }, null, 1) : "Built when the alert is sent, after the cancel window.";
    tickCountdown();
  }

  // ---- dispatcher override, false alarm, family contact
  const near = (a, d) => d.location.lat == null ? 0 : Math.hypot(a.lat - d.location.lat, (a.lon - d.location.lon) * Math.cos(d.location.lat * Math.PI / 180)) * 111;
  function renderActions(d) {
    const card = $("d-act"), canAct = OPEN(d.status) && !["cancel_window", "detected"].includes(d.status);
    card.hidden = !canAct;
    if (!canAct) { S.actFor = null; return; }
    const key = `${d.id}|${d.status}|${d.ambulance_id}|${d.hospital_id}`;
    if (S.actFor === key) return;          // keep the dispatcher's selection while other fields update
    S.actFor = key;
    const withPatient = ["on_scene", "to_hospital"].includes(d.status);
    const free = [...S.amb.values()].filter((a) => a.city === d.city && a.status === "available").sort((x, y) => near(x, d) - near(y, d)).slice(0, 12);
    const hs = [...S.hosp.values()].filter((h) => h.city === d.city);
    $("d-act-body").innerHTML = `<div class="act-grid">
      <label>Ambulance<select class="select" id="act-amb" ${withPatient ? "disabled" : ""}><option value="">Keep ${esc(d.ambulance_id || "automatic choice")}</option>
        ${free.map((a) => `<option value="${esc(a.id)}">${esc(a.id)} ${esc(a.type)} · ${near(a, d).toFixed(1)} km</option>`).join("")}</select></label>
      <label>Hospital<select class="select" id="act-hosp"><option value="">Keep ${esc(d.hospital_name || "automatic choice")}</option>
        ${hs.filter((h) => h.id !== d.hospital_id).map((h) => `<option value="${esc(h.id)}">${esc(h.name)} · ${esc(h.trauma_label || (h.trauma ? "trauma" : "general"))} · ${h.beds_free} beds</option>`).join("")}</select></label>
      </div><div class="act-btns"><button class="btn primary" id="act-go">Apply change</button><button class="btn danger" id="act-fa">Mark false alarm</button></div>
      <p class="note-s" id="act-msg" role="status"></p>`;
    const msg = (t) => { $("act-msg").textContent = t; };
    $("act-go").onclick = async () => {
      const body = { ambulance_id: $("act-amb").value || null, hospital_id: $("act-hosp").value || null, by: "dispatcher" };
      if (!body.ambulance_id && !body.hospital_id) return msg("Pick a different ambulance or hospital first.");
      try { await CG.api(`/api/twin/incidents/${encodeURIComponent(d.id)}/assign`, { method: "POST", body: JSON.stringify(body) }); msg("Change applied."); }
      catch (e) { msg(`Not applied: ${e.message || e}`); }
    };
    $("act-fa").onclick = async () => {
      if (!confirm(`Close ${d.id} as a FALSE ALARM? The ambulance goes back to base and the family gets a CANCELLED message.`)) return;
      try { await CG.api(`/api/twin/incidents/${encodeURIComponent(d.id)}/false_alarm`, { method: "POST", body: JSON.stringify({ by: "dispatcher" }) }); }
      catch (e) { msg(`Not closed: ${e.message || e}`); }
    };
  }
  async function loadContact(id) {
    let c;
    try { c = await CG.api(`/api/incidents/${encodeURIComponent(id)}/contact`); } catch { c = null; }
    if (S.sel !== id || !$("d-contact-body")) return;
    if (!c) { $("d-contact-body").innerHTML = `<p class="note-s">Contact details unavailable.</p>`; return; }
    const ice = c.ice, n = c.notifications || [];
    const last = n.length ? n[n.length - 1] : null;
    $("d-notif").textContent = last ? `ntfy ${last.kind}: ${last.state}` : (ice && ice.ntfy_topic ? "no push sent yet" : "");
    $("d-contact-body").innerHTML = `<div class="facts">
      ${ice ? `<div class="fact-row"><span class="k">Emergency contact</span><span class="v" style="font-family:var(--ui)">${esc(ice.name)}${ice.relation ? `, ${esc(ice.relation)}` : ""}</span></div>
        ${ice.blood_group ? `<div class="fact-row"><span class="k">Blood group</span><span class="v">${esc(ice.blood_group)}</span></div>` : ""}
        ${ice.allergies ? `<div class="fact-row"><span class="k">Allergies</span><span class="v" style="font-family:var(--ui)">${esc(ice.allergies)}</span></div>` : ""}
        ${ice.ntfy_topic ? "" : `<div class="fact-row"><span class="k">Family push</span><span class="v" style="font-family:var(--ui)">no ntfy topic set</span></div>`}`
      : `<div class="fact-row"><span class="k">Emergency contact</span><span class="v" style="font-family:var(--ui)">none on file for ${esc(c.vehicle_id)}</span></div>`}
      </div><div class="act-btns">
      ${c.ice_tel ? `<a class="btn primary" href="${esc(c.ice_tel)}">Call ${esc(ice.name)}</a>` : ""}
      <a class="btn" href="${esc(c.jitsi_url)}" target="_blank" rel="noopener noreferrer">Open voice room (Jitsi)</a>
      <button class="btn" id="copy-track">Copy family tracking link</button></div>
      <p class="note-s">The voice room and tracking link are unique to this incident. Share them only with the family.</p>`;
    $("copy-track").onclick = async () => {
      try { await navigator.clipboard.writeText(c.track_url); $("copy-track").textContent = "Link copied"; }
      catch { prompt("Copy the tracking link:", c.track_url); }
    };
  }

  function tickCountdown() {
    const d = S.selDetail, n = $("d-n");
    if (!d || !n || !d.cancel_deadline) return;
    n.innerHTML = `${Math.max(0, (Date.parse(d.cancel_deadline) - Date.now()) / 1000).toFixed(1)}<small>seconds</small>`;
  }
  setInterval(tickCountdown, 100);

  // ---------------------------------------------------------------- units tab
  const ulist = $("units"), uliById = new Map();
  let unitView = null;
  function renderUnitsList() {
    const arr = [...S.units.values()].sort((a, b) => (a[6] === "hardware" ? -1 : b[6] === "hardware" ? 1 : a[0].localeCompare(b[0])));
    const byCity = new Map();
    for (const u of arr) {
      const unit = S.units.get(u[0]);
      const city = u[6] === "hardware" ? "ESP32 hardware" : (Object.entries(S.cities).find(([, m]) => u[0].includes(`-${m.code}-`)) || ["Other"])[0];
      if (!byCity.has(city)) byCity.set(city, []);
      byCity.get(city).push(unit);
    }
    ulist.innerHTML = "";
    uliById.clear();
    for (const [city, us] of byCity) {
      ulist.insertAdjacentHTML("beforeend", `<li class="grp" aria-hidden="true">${esc(city)}</li>`);
      for (const u of us) {
        const li = document.createElement("li");
        li.className = "u"; li.tabIndex = 0; li.setAttribute("role", "button");
        li.setAttribute("aria-selected", String(u[0] === S.selUnit));
        li.innerHTML = `<span class="d ${u[5]}"></span><span class="id">${esc(u[0])}</span><span class="sp">${u[4]} km/h</span>`;
        li.onclick = () => selectUnit(u[0]);
        li.onkeydown = (e) => { if (e.key === "Enter") selectUnit(u[0]); };
        ulist.appendChild(li);
        uliById.set(u[0], li);
      }
    }
    $("u-n").textContent = arr.length;
  }
  function selectUnit(id) {
    S.selUnit = id;
    for (const [k, li] of uliById) li.setAttribute("aria-selected", String(k === id));
    if (!unitView) unitView = CG.UnitView($("ufull"), { compact: false });
    watch();
    renderIce(id);
    CG.api(`/api/units/${encodeURIComponent(id)}`).then(renderUnitFull);
  }
  function renderUnitFull(s) {
    if (!s || s.id !== S.selUnit) return;
    unitView.update(s);
    $("u-head").innerHTML = `<div><h2>${esc(s.id)}</h2><div class="sub">${esc(s.city)}, ${s.kind === "hardware" ? (s.connected ? "ESP32 connected" : "ESP32 offline, showing virtual values") : "virtual unit"}.
      ${s.incident_id ? `Open incident <a href="#" data-inc="${esc(s.incident_id)}">${esc(s.incident_id)}</a>.` : `Phase: ${esc(s.phase)}.`}</div></div>
      <a class="btn" href="/unit?id=${encodeURIComponent(s.id)}" target="_blank" rel="noopener">Open vehicle view</a>`;
    const link = $("u-head").querySelector("[data-inc]");
    if (link) link.onclick = (e) => { e.preventDefault(); showTab("live"); select(link.dataset.inc); };
  }
  async function renderIce(id) {
    const box = $("u-ice");
    let p = null;
    try { p = await CG.api(`/api/ice/${encodeURIComponent(id)}`); } catch { p = null; }
    if (S.selUnit !== id) return;
    const f = (k, label, extra = "") => `<label>${label}<input class="select" name="${k}" value="${esc((p && p[k]) || "")}" ${extra}></label>`;
    box.innerHTML = `<form class="card ice-form" id="ice-form"><div class="card-h"><h3>Emergency contact (ICE)</h3><span class="aside">${p ? "saved" : "none on file"}</span></div>
      <div class="act-grid">${f("name", "Name", 'required maxlength="80"')}${f("relation", "Relation", 'maxlength="40"')}
      ${f("phone", "Phone", 'type="tel" maxlength="20" placeholder="+91 98765 43210"')}${f("ntfy_topic", "ntfy topic", 'maxlength="64" pattern="[A-Za-z0-9_-]+" placeholder="long random name"')}
      ${f("blood_group", "Blood group", 'maxlength="8"')}${f("allergies", "Allergies", 'maxlength="200"')}</div>
      <label class="consent"><input type="checkbox" name="consent" required ${p && p.consent_at ? "checked" : ""}> The contact agreed to be listed and to get crash alerts${p && p.consent_at ? ` (recorded ${esc(p.consent_at.slice(0, 10))})` : ""}</label>
      <div class="act-btns"><button class="btn primary" type="submit">Save</button>${p ? '<button class="btn" type="button" id="ice-del">Remove</button>' : ""}</div>
      <p class="note-s" id="ice-msg" role="status">Pushes carry no name or location, only a secure link. Remove deletes the profile at once.</p></form>`;
    $("ice-form").onsubmit = async (e) => {
      e.preventDefault();
      const body = Object.fromEntries(new FormData(e.target).entries());
      body.consent = body.consent === "on";
      try { await CG.api(`/api/ice/${encodeURIComponent(id)}`, { method: "PUT", body: JSON.stringify(body) }); renderIce(id); }
      catch (err) { $("ice-msg").textContent = `Not saved: ${err.message || err}`; }
    };
    const del = $("ice-del");
    if (del) del.onclick = async () => { await CG.api(`/api/ice/${encodeURIComponent(id)}`, { method: "DELETE" }).catch(() => {}); renderIce(id); };
  }
  function watch() { ws.watch(!$("tab-units").hidden && S.selUnit ? [S.selUnit] : []); }

  // ---------------------------------------------------------------- stats
  let statsQueued = false;
  function stats() {
    if (statsQueued) return;
    statsQueued = true;
    requestAnimationFrame(() => {
      statsQueued = false;
      const inc = [...S.incidents.values()];
      const open = inc.filter((i) => OPEN(i.status)).length, cw = inc.filter((i) => i.status === "cancel_window").length;
      $("s-open").textContent = open; $("k-open").classList.toggle("hot", open > 0);
      $("s-cw").textContent = cw; $("k-cw").classList.toggle("hot", cw > 0);
      $("s-fa").textContent = inc.filter((i) => i.status === "false_alarm").length;
      $("s-closed").textContent = inc.filter((i) => i.status === "closed").length;
      const amb = [...S.amb.values()], free = amb.filter((a) => a.status === "available").length;
      $("s-free").textContent = free; $("s-amb").textContent = amb.length;
      $("s-amb-bar").firstElementChild.style.width = `${(free / Math.max(1, amb.length) * 100).toFixed(0)}%`;
      $("s-amb-bar").className = `bar ${free / Math.max(1, amb.length) < .3 ? "warn" : ""}`;
      $("s-beds").textContent = [...S.hosp.values()].reduce((s, h) => s + h.beds_free, 0);
      $("s-model").textContent = S.model === "ml" ? "Scoring with the ML model" : "Scoring with fixed thresholds";
      const scoped = inc.filter((i) => !S.city || i.city === S.city);
      $("feed-n").textContent = scoped.length;
      $("c-active").textContent = scoped.filter((i) => OPEN(i.status)).length || "";
      $("c-cw").textContent = scoped.filter((i) => i.status === "cancel_window").length || "";
      $("feed-empty").classList.toggle("show", !inc.some(visible));
      cityClusters();
    });
  }
  function settings(s) {
    S.settings = s;
    $("rate").value = s.crash_interval_s;
    $("rate-v").textContent = `${Math.round(s.crash_interval_s)} s`;
    $("pause").innerHTML = s.paused ? CG.icon("play") : CG.icon("pause");
    $("pause").setAttribute("aria-label", s.paused ? "Resume simulated crashes" : "Pause simulated crashes");
    $("pause").title = s.paused ? "Resume" : "Pause";
    $("s-speed").textContent = s.speedup;
  }

  // ---------------------------------------------------------------- events
  let liQueue = new Set(), liQueued = false;
  function queueLi(id) {
    liQueue.add(id);
    if (liQueued) return;
    liQueued = true;
    requestAnimationFrame(() => { liQueued = false; for (const i of liQueue) { const x = S.incidents.get(i); if (x) upsertLi(x); } liQueue.clear(); });
  }

  function onEvent(ev) {
    switch (ev.type) {
      case "hello": {
        S.incidents.clear(); S.amb.clear(); S.units.clear(); S.hosp.clear(); liById.clear(); feed.innerHTML = "";
        Object.values(layers).forEach((l) => l.clearLayers()); Object.values(mk).forEach((m) => m.clear());
        S.cities = ev.cities; S.model = ev.model;
        const sel = $("city"), simc = $("sim-city");
        if (sel.options.length === 1) for (const c of Object.keys(ev.cities)) { sel.add(new Option(c, c)); simc.add(new Option(c, c)); }
        for (const h of ev.hospitals) {
          S.hosp.set(h.id, h);
          L.marker([h.lat, h.lon], { icon: L.divIcon({ className: "", html: `<i class="hos-ic ${h.trauma ? "trauma" : ""}">+</i>`, iconSize: [16, 16] }) })
            .bindTooltip(() => { const x = S.hosp.get(h.id); return `<b>${esc(x.name)}</b><br>${esc(x.trauma_label || (x.trauma ? "Trauma centre" : "General hospital"))}, ${x.beds_free} of ${x.beds_total} beds free`; }).addTo(layers.hosp);
        }
        for (const a of ev.ambulances) { S.amb.set(a.id, a); ambMarker(a); }
        for (const u of ev.units) { S.units.set(u[0], u); vehMarker(u); }
        for (const i of [...ev.incidents].reverse()) { S.incidents.set(i.id, i); upsertLi(i); incMarker(i); }
        CG.setMode($("mode"), ev.data_mode); S.dataMode = ev.data_mode; settings(ev.settings); fitCity(S.city); detailLevel(); stats();
        if (S.sel && S.incidents.has(S.sel)) select(S.sel);
        break;
      }
      case "incident_created": {
        const { imu, msd, ...lite } = ev.incident;
        S.incidents.set(lite.id, lite); upsertLi(lite, true); incMarker(lite); stats();
        if (!S.sel) select(lite.id);
        break;
      }
      case "incident_updated": {
        const i = S.incidents.get(ev.id);
        if (!i) break;
        const { msd, ...ch } = ev.changes;
        Object.assign(i, ch); i.timeline = [...(i.timeline || []), ...ev.timeline];
        upsertLi(i); incMarker(i); stats();
        if (S.sel === ev.id && S.selDetail) {
          Object.assign(S.selDetail, ev.changes); S.selDetail.timeline = [...S.selDetail.timeline, ...ev.timeline];
          renderDetail(false); drawRoute();
          const a = S.selDetail.ambulance_id && S.amb.get(S.selDetail.ambulance_id); if (a) ambMarker(a);
        }
        break;
      }
      case "ambulance_moved": {
        for (const c of ev.changed || []) S.amb.set(c.id, c);
        let selMoved = false;
        for (const [id, lat, lon, hdg, status, incident, eta] of ev.moves) {
          const a = S.amb.get(id);
          if (!a) continue;
          Object.assign(a, { lat, lon, heading: hdg, status, incident, eta_min: eta });
          ambMarker(a);
          if (incident) queueLi(incident);
          if (S.selDetail && id === S.selDetail.ambulance_id) selMoved = true;
        }
        if (ev.changed && S.sel) drawRoute();
        if (selMoved) { const f = $("d-focus"); if (f && S.selDetail) f.innerHTML = focusHtml(S.selDetail); }
        stats();
        break;
      }
      case "unit_status": {
        if (ev.data_mode) { S.dataMode = ev.data_mode; CG.setMode($("mode"), ev.data_mode); }
        if (ev.units) {
          const fresh = ev.units.some((u) => !S.units.has(u[0]));
          for (const u of ev.units) { S.units.set(u[0], u); vehMarker(u); }
          if (fresh && !$("tab-units").hidden) renderUnitsList();
        }
        if (ev.full) {
          if (ev.full.kind === "hardware" && S.dataMode) {
            const hw = [...S.units.values()].filter((u) => u[6] === "hardware").map((u) => u[0]);
            const live = new Set(S.dataMode.live_units); ev.full.connected ? live.add(ev.id) : live.delete(ev.id);
            S.dataMode = { ...S.dataMode, live_units: [...live], hardware_units: hw }; CG.setMode($("mode"), S.dataMode);
          }
          if (ev.id === S.selUnit && !$("tab-units").hidden) renderUnitFull(ev.full);
        }
        break;
      }
      case "hospital_updated": { const h = S.hosp.get(ev.id); if (h) h.beds_free = ev.beds_free; stats(); break; }
      case "settings": settings(ev.settings); break;
    }
  }

  const ws = CG.connect(onEvent, (st) => CG.setConn($("conn"), st));

  // ---------------------------------------------------------------- controls
  let rateT;
  $("rate").addEventListener("input", (e) => {
    $("rate-v").textContent = `${e.target.value} s`;
    clearTimeout(rateT);
    rateT = setTimeout(() => CG.api("/api/twin/settings", { method: "POST", body: JSON.stringify({ crash_interval_s: +e.target.value }) }), 250);
  });
  $("pause").onclick = () => CG.api("/api/twin/settings", { method: "POST", body: JSON.stringify({ paused: !S.settings.paused }) });
  for (const k of ["normal_driving", "pothole", "speed_breaker", "hard_braking", "sharp_turn", "device_drop", "minor_crash", "moderate_crash", "severe_crash", "rollover"])
    $("sim-kind").add(new Option(k.charAt(0).toUpperCase() + k.slice(1).replace(/_/g, " "), k));
  $("sim").onclick = async () => {
    const body = {}; if ($("sim-city").value) body.city = $("sim-city").value; if ($("sim-kind").value) body.kind = $("sim-kind").value;
    const b = $("sim"); b.disabled = true;
    try { const i = await CG.api("/api/simulate/crash", { method: "POST", body: JSON.stringify(body) }); setTimeout(() => select(i.id), 50); }
    catch (e) { b.textContent = e.message.startsWith("409") ? "No free vehicle" : "Failed"; setTimeout(() => { b.textContent = "Simulate crash"; }, 1800); }
    finally { b.disabled = false; }
  };
  $("city").onchange = (e) => { S.city = e.target.value; refilter(); fitCity(S.city); };
  document.querySelectorAll(".seg button").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));
  function showTab(t) {
    document.querySelectorAll(".seg button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.tab === t)));
    for (const k of ["live", "units", "model"]) $(`tab-${k}`).hidden = k !== t;
    document.querySelector(".kpibar").hidden = t === "model";
    if (t === "live") setTimeout(() => map.invalidateSize(), 50);
    if (t === "units") { renderUnitsList(); if (!S.selUnit) { const hw = [...S.units.values()].find((u) => u[6] === "hardware"); selectUnit((hw || [...S.units.values()][0])[0]); } }
    watch();
    if (t === "model") loadModel();
  }

  // ---------------------------------------------------------------- model metrics
  async function loadModel() {
    const box = $("model");
    let m;
    try { m = await CG.api("/api/metrics"); } catch (e) { box.innerHTML = `<p class="caveat wide">Could not load metrics: ${esc(e.message)}</p>`; return; }
    const ml = m.ml;
    if (ml.available === false) { box.innerHTML = `<p class="caveat wide">No trained model yet. Run <code>${esc(ml.how)}</code>. The twin scores with fixed thresholds until then.</p>`; return; }
    const c = ml.classifier, cb = ml.crash_vs_not, sv = ml.severity, lat = ml.latency_ms, lv = m.live;
    const pct = (x) => (x * 100).toFixed(1) + "%";
    const maxCm = Math.max(...c.confusion_matrix.flat());
    const card = (title, aside, body, wide) => `<section class="card ${wide ? "wide" : ""}"><div class="card-h"><h3>${title}</h3>${aside ? `<span class="aside">${aside}</span>` : ""}</div>${body}</section>`;
    box.innerHTML = `
      <p class="caveat wide">Trained and tested on ${ml.dataset.windows.toLocaleString()} synthetic windows (held-out test set: ${ml.dataset.test.toLocaleString()}). Synthetic data is cleaner than real roads, so expect lower scores on real crashes. Generated ${esc(ml.generated_at)}.</p>
      ${card("Headline", "", `<div class="kpis">
        <div class="lead"><b>${pct(cb.ml.false_positive_rate)}</b><span>False alarm rate, ML</span></div><div><b>${pct(cb.baseline.false_positive_rate)}</b><span>False alarm rate, fixed threshold</span></div>
        <div><b>${cb.roc_ml.auc.toFixed(3)}</b><span>ROC AUC, crash vs not</span></div><div><b>${pct(c.accuracy)}</b><span>10-class accuracy</span></div>
        <div><b>${c.macro_f1.toFixed(3)}</b><span>Macro F1</span></div><div><b>${sv.mae}</b><span>Severity error (baseline ${sv.baseline_mae})</span></div>
        <div><b>${lat.single_window_median} ms</b><span>Inference, median (p95 ${lat.single_window_p95})</span></div><div><b>${lv.mean_inference_ms ?? "–"} ms</b><span>Inference, live mean</span></div></div>`, true)}
      ${card("ML vs fixed threshold", "crash vs not", `<table class="grid"><tr><th></th><th>ML</th><th>Threshold</th></tr>
        ${["accuracy", "precision", "recall", "f1", "false_positive_rate"].map((k) => `<tr><td>${k.replace(/_/g, " ")}</td><td>${cb.ml[k].toFixed(3)}</td><td>${cb.baseline[k].toFixed(3)}</td></tr>`).join("")}
        <tr><td>false alarms</td><td>${cb.ml.fp}</td><td>${cb.baseline.fp}</td></tr><tr><td>missed crashes</td><td>${cb.ml.fn}</td><td>${cb.baseline.fn}</td></tr></table>
        <p class="note-s">Threshold rule: ${esc(cb.baseline_rule)}</p>`)}
      ${card("False alarms on look-alike events", "", `<table class="grid"><tr><th>Event</th><th>ML</th><th>Threshold</th></tr>
        ${Object.entries(cb.false_alarm_rate_by_class).map(([k, v]) => `<tr><td>${k.replace(/_/g, " ")}</td><td>${pct(v.ml)}</td><td>${pct(v.baseline)}</td></tr>`).join("")}</table>`)}
      ${card("ROC curve", "crash vs not", `<canvas class="roc" id="roc"></canvas><p class="chart-key"><b style="color:#6ea8fe">ML</b> AUC ${cb.roc_ml.auc}. <b style="color:#f5b53d">Peak g only</b> AUC ${cb.roc_baseline_peak_g.auc}. Red dot: fixed-threshold rule.</p>`)}
      ${card("Per-class scores", "", `<table class="grid"><tr><th>Class</th><th>Precision</th><th>Recall</th><th>F1</th><th>n</th></tr>
        ${Object.entries(c.per_class).map(([k, v]) => `<tr><td>${k.replace(/_/g, " ")}</td><td>${v.precision.toFixed(3)}</td><td>${v.recall.toFixed(3)}</td><td>${v.f1.toFixed(3)}</td><td>${v.support}</td></tr>`).join("")}</table>`)}
      ${card("Confusion matrix", "rows: truth, columns: predicted", `<div style="overflow:auto"><table class="cm"><tr><th></th>${c.labels.map((l) => `<th class="rot">${l.replace(/_/g, " ")}</th>`).join("")}</tr>
        ${c.confusion_matrix.map((row, i) => `<tr><th style="text-align:right">${c.labels[i].replace(/_/g, " ")}</th>${row.map((v, j) => `<td style="background:${v ? `rgba(${i === j ? "47,209,149" : "242,85,90"},${(0.12 + 0.8 * v / maxCm).toFixed(2)})` : "rgba(148,170,205,.04)"}">${v || ""}</td>`).join("")}</tr>`).join("")}</table></div>`, true)}
      ${card("Feature importance", "random forest", ml.feature_importance.map((f) => `<div class="barrow"><span>${f.feature.replace(/_/g, " ")}</span>${CG.bar(f.importance / ml.feature_importance[0].importance * 100, "accent")}<span class="num">${f.importance.toFixed(3)}</span></div>`).join(""))}
      ${card("Severity regressor", "", `<canvas class="scatter" id="scatter"></canvas><table class="grid"><tr><th></th><th>Model</th><th>Baseline (ΔV only)</th></tr>
        <tr><td>mean abs. error</td><td>${sv.mae}</td><td>${sv.baseline_mae}</td></tr><tr><td>R²</td><td>${sv.r2}</td><td>${sv.baseline_r2}</td></tr>
        <tr><td>class accuracy</td><td>${pct(sv.severity_class_accuracy)}</td><td>${pct(sv.baseline_severity_class_accuracy)}</td></tr></table>
        <p class="note-s">${esc(sv.model)}. Impact direction rule accuracy: ${pct(ml.direction_rule_accuracy)}.</p>`)}
      ${card("Latency and ESP32 export", "", `<table class="grid">
        <tr><td>single window, median</td><td>${lat.single_window_median} ms</td></tr><tr><td>single window, p95</td><td>${lat.single_window_p95} ms</td></tr>
        <tr><td>features per window</td><td>${lat.features_per_window_batched_us} µs</td></tr><tr><td>measured on</td><td>${esc(lat.where)}</td></tr>
        <tr><td>ESP32 C header</td><td>${ml.esp32_export && ml.esp32_export.exported ? `${ml.esp32_export.size_kb} KB, ${ml.esp32_export.trees} trees, ${pct(ml.esp32_export.accuracy)}` : esc((ml.esp32_export || {}).reason || "not exported")}</td></tr></table>
        <p class="note-s">${esc((ml.esp32_export || {}).note || "")}</p>`)}
      ${card("Dataset", `${ml.dataset.fs_hz} Hz, ${ml.dataset.window_s} s windows`, `<table class="grid">${Object.entries(ml.dataset.class_counts).map(([k, v]) => `<tr><td>${k.replace(/_/g, " ")}</td><td>${v.toLocaleString()}</td></tr>`).join("")}</table>
        <p class="note-s">Train ${ml.dataset.train.toLocaleString()}, test ${ml.dataset.test.toLocaleString()}. Rebuild with <code>.venv/Scripts/python sim/ml/train.py</code></p>`)}`;
    requestAnimationFrame(() => { drawRoc($("roc"), cb); drawScatter($("scatter"), sv.scatter); });
  }

  function axes(cv) {
    const dpr = devicePixelRatio || 1, W = cv.clientWidth, H = cv.clientHeight;
    cv.width = W * dpr; cv.height = H * dpr;
    const c = cv.getContext("2d"); c.scale(dpr, dpr);
    const P = 34;
    c.strokeStyle = "rgba(148,170,205,.18)"; c.fillStyle = "#8b98ad"; c.font = "11px Geist, system-ui";
    c.strokeRect(P, 6, W - P - 8, H - P - 6);
    return { c, x: (v) => P + v * (W - P - 8), y: (v) => 6 + (1 - v) * (H - P - 6), W, H, P };
  }
  function drawRoc(cv, cb) {
    if (!cv) return;
    const { c, x, y, H } = axes(cv);
    c.fillText("False positive rate", x(.38), H - 8); c.save(); c.translate(12, y(.2)); c.rotate(-Math.PI / 2); c.fillText("True positive rate", 0, 0); c.restore();
    c.setLineDash([4, 4]); c.beginPath(); c.moveTo(x(0), y(0)); c.lineTo(x(1), y(1)); c.stroke(); c.setLineDash([]);
    const curve = (r, col) => { c.strokeStyle = col; c.lineWidth = 2; c.beginPath(); r.fpr.forEach((f, i) => (i ? c.lineTo(x(f), y(r.tpr[i])) : c.moveTo(x(f), y(r.tpr[i])))); c.stroke(); };
    curve(cb.roc_baseline_peak_g, "#f5b53d"); curve(cb.roc_ml, "#6ea8fe");
    const b = cb.baseline; c.fillStyle = "#f2555a"; c.beginPath(); c.arc(x(b.false_positive_rate), y(b.recall), 5, 0, 7); c.fill();
  }
  function drawScatter(cv, pts) {
    if (!cv || !pts) return;
    const { c, x, y, H } = axes(cv);
    c.fillText("True severity (simulated label)", x(.28), H - 8);
    c.setLineDash([4, 4]); c.beginPath(); c.moveTo(x(0), y(0)); c.lineTo(x(1), y(1)); c.stroke(); c.setLineDash([]);
    c.fillStyle = "rgba(110,168,254,.55)";
    for (const [t, p] of pts) { c.beginPath(); c.arc(x(t / 100), y(p / 100), 2.2, 0, 7); c.fill(); }
  }
})();
