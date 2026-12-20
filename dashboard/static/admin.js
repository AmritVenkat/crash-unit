// Control-room admin view. Live over Server-Sent Events (/api/stream):
//   default event  = a log entry -> prepend to the log and re-fetch incidents
//   "fleet" event  = every unit's position and state (about once a second while anything moves) -> map + fleet strip
// Rows are updated in place (keyed by event_id), so a click is never lost to a re-render.
// All device data is inserted as text, never as HTML.
(() => {
  const $ = (id) => document.getElementById(id);
  const SEV = { RED: "#e5484d", YELLOW: "#f2b01e", GREEN: "#3bb273" };
  const STEPS = ["new", "acknowledged", "dispatched", "on_scene", "transporting", "at_hospital", "closed"];
  const STEP_LABEL = { new: "New", acknowledged: "Acknowledged", dispatched: "Dispatched", on_scene: "On scene",
    transporting: "Transporting", at_hospital: "At hospital", closed: "Closed", false_alarm: "False alarm" };
  const DONE = (s) => s === "closed" || s === "false_alarm";
  const STEP_SHORT = { new: "New", acknowledged: "Ack", dispatched: "Sent", on_scene: "Scene",
    transporting: "Moving", at_hospital: "Hospital", closed: "Closed" };
  const NEXT = { new: ["acknowledged", "Acknowledge"], dispatched: ["on_scene", "Mark on scene"],
    on_scene: ["transporting", "Mark transporting"], transporting: ["at_hospital", "Mark at hospital"],
    at_hospital: ["closed", "Close"] };
  const VEH = { two_wheeler: "Two-wheeler", car: "Car", truck: "Truck" };

  let incidents = [], units = [], selected = null, firstLoad = true, settings = {};
  const rowOf = new Map();  // event_id -> <tr>

  const el = (tag, cls, text) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined && text !== null) n.textContent = String(text);
    return n;
  };
  const clock = (iso) => (iso ? new Date(iso).toLocaleTimeString([], { hour12: false }) : "–");
  const num = (v, d = 1) => (v === null || v === undefined ? "–" : Number(v).toFixed(d));
  const api = async (path, opts = {}) => {
    const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
    if (!r.ok) {
      const msg = await r.json().catch(() => ({}));
      alert(msg.detail || `Request failed (${r.status})`);
      return null;
    }
    return r.json();
  };
  const unitById = (id) => units.find((u) => u.id === id);

  // ---------- map ----------
  const map = L.map("fleetmap", { zoomControl: true }).setView([12.96, 79.65], 10);
  L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 18, attribution: "© OpenStreetMap" }).addTo(map);
  const incLayer = L.layerGroup().addTo(map), routeLayer = L.layerGroup().addTo(map);
  const unitMarkers = new Map();
  let fitted = false;

  function unitIcon(u) {
    const busy = u.status !== "available";
    const cls = `unit-tag ${u.status === "notified" ? "notified" : busy ? "busy" : ""} ${u.source === "gps" ? "gps" : ""}`;
    return L.divIcon({ className: "", html: `<span class="${cls}">${u.id.replace("AMB-", "A")}</span>`, iconSize: null });
  }
  function drawUnits() {
    for (const u of units) {
      let m = unitMarkers.get(u.id);
      const tip = `${u.id} · ${u.status}${u.incident ? ` · ${u.incident}` : ""}${u.eta_min ? ` · ETA ${u.eta_min} min` : ""} · ${u.source === "gps" ? "live GPS" : "simulated"}`;
      if (!m) {
        m = L.marker([u.lat, u.lon], { icon: unitIcon(u), keyboard: false }).addTo(map).bindTooltip(tip);
        unitMarkers.set(u.id, m);
      } else {
        m.setLatLng([u.lat, u.lon]);
        m.setIcon(unitIcon(u));
        m.setTooltipContent(tip);
      }
    }
  }
  function drawIncidents() {
    incLayer.clearLayers();
    for (const i of incidents) {
      if (i.lat == null || DONE(i.status)) continue;
      const sel = i.event_id === selected;
      L.circleMarker([i.lat, i.lon], { radius: sel ? 12 : 9, color: sel ? "#ffffff" : "#10161f", weight: sel ? 3 : 2,
        fillColor: SEV[i.severity], fillOpacity: 1 })
        .bindTooltip(`${i.severity} ${VEH[i.vehicle_type] || i.vehicle_type} · ${i.event_id} · ${STEP_LABEL[i.status]}`)
        .on("click", () => pick(i.event_id)).addTo(incLayer);
      const h = i.recommendation && i.recommendation.hospital;
      if (sel && h) L.circleMarker([h.lat, h.lon], { radius: 7, color: "#10161f", weight: 2, fillColor: "#e9eef4", fillOpacity: 1 })
        .bindTooltip(`Hospital: ${h.name}`).addTo(incLayer);
    }
    if (!fitted && incidents.some((i) => i.lat != null)) {
      const pts = incidents.filter((i) => i.lat != null).map((i) => [i.lat, i.lon]).concat(units.map((u) => [u.lat, u.lon]));
      map.fitBounds(pts, { padding: [30, 30], maxZoom: 12 });
      fitted = true;
    }
  }
  async function drawSelectedRoute() {  // full path of the unit on the selected incident (only /api/units carries paths)
    routeLayer.clearLayers();
    const inc = incidents.find((i) => i.event_id === selected);
    if (!inc || !inc.unit) return;
    const full = await api("/api/fleet");
    const u = full && full.find((x) => x.id === inc.unit);
    if (u && u.path) L.polyline(u.path, { color: "#6cb4ee", weight: 4, opacity: .9 }).addTo(routeLayer);
  }
  function legend() {
    const gps = units.filter((u) => u.source === "gps").length;
    $("legend").textContent = `Ambulances: A1–A${units.length} (orange = job offered, yellow = busy). `
      + `${gps ? `${gps} on live GPS, ` : ""}others simulated at ${settings.sim_speedup || "?"}× speed. Demo bases, not real 108 units.`;
  }

  // ---------- live log ----------
  function logItem(e, fresh) {
    const li = el("li", fresh ? "fresh" : "");
    const t = el("time", "", clock(e.at));
    t.dateTime = e.at;
    li.append(t, el("span", `kind k-${e.kind}`, e.kind.toUpperCase()), el("span", "eid", e.event_id || "–"),
      el("span", "", e.text));
    return li;
  }
  async function loadLog() {
    const entries = await api("/api/log");
    if (entries) $("log").replaceChildren(...entries.slice().reverse().map((e) => logItem(e, false)));
  }

  // ---------- fleet strip ----------
  function renderFleet() {
    $("fleet").replaceChildren(...units.map((u) => {
      const li = el("li", u.status === "notified" ? "notified" : u.status === "available" ? "" : "busy");
      const a = el("a");
      a.href = `/crew/${encodeURIComponent(u.id)}`;
      a.target = "_blank";
      a.title = `${u.base}: open this ambulance's crew page`;
      let st = u.status;
      if (u.offer) st = `offered ${u.offer.incident} (${u.offer.expires_in_s} s)`;
      else if (u.incident) st = `${u.status} · ${u.incident}${u.eta_min ? ` · ${u.eta_min} min` : ""}`;
      else if (u.returning) st = "available · returning";
      a.append(el("b", "", u.id), el("span", "st", st));
      if (u.source === "gps") a.append(el("span", "src", "GPS"));
      li.append(a);
      return li;
    }));
    $("c-units").textContent = `${units.filter((u) => u.status === "available").length}/${units.length}`;
  }

  // ---------- incidents ----------
  async function refresh() {
    const inc = await api("/api/incidents");
    if (!inc) return;
    incidents = inc;
    renderCounts();
    renderRows();
    renderDetail();
    drawIncidents();
    drawSelectedRoute();
    firstLoad = false;
  }
  let pending = null;
  const refreshSoon = () => { clearTimeout(pending); pending = setTimeout(refresh, 150); };

  function renderCounts() {
    const open = incidents.filter((i) => !DONE(i.status));
    $("c-open").textContent = open.length;
    for (const s of ["RED", "YELLOW", "GREEN"]) $(`c-${s.toLowerCase()}`).textContent = open.filter((i) => i.severity === s).length;
  }

  function unitCell(i) {
    if (i.unit) return i.unit;
    if (i.offer_unit) return `${i.offer_unit} (offered)`;
    if (i.waiting) return "waiting for a free unit";
    return i.suggested_unit ? `(${i.suggested_unit}?)` : "–";
  }

  function makeRow(id) {
    const tr = el("tr");
    tr.tabIndex = 0;
    for (let k = 0; k < 10; k++) tr.append(el("td"));
    tr.addEventListener("click", () => pick(id));
    tr.addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); pick(id); } });
    return tr;
  }

  function renderRows() {
    $("empty").hidden = incidents.length > 0;
    const body = $("rows");
    const ids = new Set(incidents.map((i) => i.event_id));
    for (const [id, tr] of rowOf) if (!ids.has(id)) { tr.remove(); rowOf.delete(id); }
    incidents.forEach((i, idx) => {
      let tr = rowOf.get(i.event_id);
      if (!tr) {
        tr = makeRow(i.event_id);
        rowOf.set(i.event_id, tr);
        if (!firstLoad) tr.classList.add("fresh");
      }
      tr.classList.toggle("closed", DONE(i.status));
      tr.setAttribute("aria-selected", String(i.event_id === selected));
      const c = tr.children;
      c[0].textContent = clock(i.first_seen);
      c[1].textContent = i.event_id;
      c[2].replaceChildren(el("span", `pill ${i.severity}`, i.severity));
      c[3].textContent = VEH[i.vehicle_type] || i.vehicle_type;
      c[4].textContent = STEP_LABEL[i.status] || i.status;
      c[5].textContent = unitCell(i);
      c[6].textContent = num(i.delta_v_kmh);
      c[7].textContent = num(i.peak_g);
      c[8].textContent = (i.channels || []).join(" + ");
      c[9].textContent = (i.flags || []).join(", ") || "–";
      if (body.children[idx] !== tr) body.insertBefore(tr, body.children[idx] || null);
    });
  }

  function pick(id) {
    selected = id;
    for (const [rid, tr] of rowOf) tr.setAttribute("aria-selected", String(rid === id));
    renderDetail();
    drawIncidents();
    drawSelectedRoute();
    const i = incidents.find((x) => x.event_id === id);
    if (i && i.lat != null) map.panTo([i.lat, i.lon]);
  }

  // ---------- detail ----------
  function kv(target, pairs) {
    target.replaceChildren(...pairs.flatMap(([k, v]) => [el("dt", "", k), el("dd", "", v === null || v === undefined || v === "" ? "–" : v)]));
  }

  function renderDetail() {
    const inc = incidents.find((i) => i.event_id === selected);
    $("d-none").hidden = !!inc;
    $("d-body").hidden = !inc;
    if (!inc) return;
    $("d-sev").textContent = inc.severity;
    $("d-sev").className = `sev ${inc.severity}`;
    $("d-title").textContent = `${VEH[inc.vehicle_type] || inc.vehicle_type} · ${inc.event_id}`;
    $("d-sub").textContent = `${inc.trigger === "manual" ? "Manual SOS" : "Automatic"} · first seen ${clock(inc.first_seen)} · via ${(inc.channels || []).join(" + ")}`;

    const idx = STEPS.indexOf(inc.status);
    $("d-steps").replaceChildren(...STEPS.map((s, k) => el("li", k < idx ? "done" : k === idx ? "now" : "", STEP_SHORT[s])));

    const sel = $("d-unit");
    const keep = document.activeElement === sel ? sel.value : null;  // don't yank the picker while the dispatcher uses it
    const opts = units.filter((u) => (u.status === "available" && !u.offer) || u.incident === inc.event_id
      || (u.offer && u.offer.incident === inc.event_id));
    sel.replaceChildren(...opts.map((u) => {
      const tag = u.id === inc.unit ? " (assigned)" : u.offer ? " (offered)" : u.id === inc.suggested_unit ? " (nearest)" : "";
      const o = el("option", "", `${u.id} · ${u.base.replace("Demo base - ", "")}${tag}`);
      o.value = u.id;
      return o;
    }));
    sel.value = keep || inc.unit || inc.offer_unit || inc.suggested_unit || (opts[0] && opts[0].id) || "";
    const closed = DONE(inc.status);
    sel.disabled = closed || !opts.length;
    $("d-assign").disabled = closed || !opts.length;
    $("d-assign").textContent = inc.unit ? "Re-assign" : "Dispatch now";
    const nx = NEXT[inc.status];
    $("d-next").hidden = !nx;
    if (nx) $("d-next").textContent = nx[1];
    $("d-close").hidden = closed || inc.status === "at_hospital";
    $("d-false").hidden = closed;
    $("d-call").disabled = closed;

    const rec = inc.recommendation || {};
    const h = rec.hospital;
    const u = inc.unit ? unitById(inc.unit) : null;
    kv($("d-rec"), [
      ["Ambulance", u ? `${u.id} · ${u.status}${u.eta_min ? ` · ETA ${u.eta_min} min` : ""} · ${u.source === "gps" ? "live GPS" : "simulated"}`
        : inc.offer_unit ? `${inc.offer_unit} offered, waiting for crew` : inc.waiting ? "all units busy: waiting" : "none yet"],
      ["Declined by", (inc.declined || []).join(", ")],
      ["Hospital", h ? `${h.name} (${h.straight_km} km straight-line)` : "none"],
      ["Hospital data", h ? `${h.trauma_label || "TRAUMA: UNVERIFIED"} · emergency: ${h.emergency}` : null],
      ["Resources", (rec.resources || []).join(", ") || "standard ambulance"],
      ["Notes", (rec.notes || []).join("; ")],
      ["Call-backs", (inc.callbacks || []).length ? `${inc.callbacks.length} (simulated)` : null],
    ]);
    kv($("d-fields"), [
      ["Event ID", inc.event_id], ["Device", inc.device_id], ["Crash time (UTC)", inc.ts_utc],
      ["Trigger", inc.trigger], ["Vehicle", inc.vehicle_type], ["Severity", `${inc.severity} (heuristic estimate)`],
      ["Delta-V", inc.delta_v_kmh != null ? `${num(inc.delta_v_kmh)} km/h` : null],
      ["Peak", inc.peak_g != null ? `${num(inc.peak_g)} g` : null], ["Direction", inc.direction],
      ["Impacts", inc.impacts], ["Rollover", inc.rollover ? "yes" : "no"], ["Flags", (inc.flags || []).join(", ")],
      ["Location", inc.lat != null ? `${num(inc.lat, 5)}, ${num(inc.lon, 5)}` : "unknown (no GPS fix)"],
      ["GPS fix", inc.gps_fix === false ? "GPS_FIX=false: speed gate failed open" : "yes"],
      ["Fix age", inc.fix_age_s != null ? `${num(inc.fix_age_s)} s` : null],
      ["Speed before", inc.speed_before_kmh != null ? `${num(inc.speed_before_kmh)} km/h` : null],
      ["Received", (inc.received || []).map((x) => `${x.channel} ${clock(x.at)}`).join(", ")],
    ]);
    $("d-timeline").replaceChildren(...(inc.timeline || []).map((e) => {
      const li = el("li");
      li.append(el("time", "", clock(e.at)), el("span", `k-${e.kind}`, e.text));
      return li;
    }));
    $("d-raw").textContent = JSON.stringify(inc, null, 2);
  }

  // ---------- actions ----------
  $("d-assign").addEventListener("click", () =>
    api(`/api/incidents/${selected}/assign`, { method: "POST", body: JSON.stringify({ unit_id: $("d-unit").value }) }));
  $("d-next").addEventListener("click", () => {
    const inc = incidents.find((i) => i.event_id === selected);
    const nx = inc && NEXT[inc.status];
    if (nx) api(`/api/incidents/${selected}/status`, { method: "POST", body: JSON.stringify({ status: nx[0] }) });
  });
  $("d-close").addEventListener("click", () => {
    if (confirm(`Close incident ${selected}? Its ambulance becomes free again.`))
      api(`/api/incidents/${selected}/status`, { method: "POST", body: JSON.stringify({ status: "closed" }) });
  });
  $("d-false").addEventListener("click", () => {
    if (confirm(`Mark ${selected} as a FALSE ALARM? Its ambulance becomes free and the family gets a CANCELLED message.`))
      api(`/api/incidents/${selected}/status`, { method: "POST", body: JSON.stringify({ status: "false_alarm" }) });
  });
  $("d-call").addEventListener("click", () => api(`/api/incidents/${selected}/callback`, { method: "POST" }));
  $("d-noteform").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const text = $("d-note").value.trim();
    if (!text) return;
    if (await api(`/api/incidents/${selected}/note`, { method: "POST", body: JSON.stringify({ text }) })) $("d-note").value = "";
  });
  $("auto").addEventListener("change", () =>
    api("/api/settings", { method: "POST", body: JSON.stringify({ auto_dispatch: $("auto").checked }) }));

  // ---------- live connection ----------
  async function loadSettings() {
    settings = (await api("/api/settings")) || {};
    $("auto").checked = !!settings.auto_dispatch;
    legend();
  }
  function connect() {
    const conn = $("conn");
    const es = new EventSource("/api/stream");
    es.onopen = () => {
      conn.className = "conn on";
      conn.textContent = "Live: connected";
      loadLog();
      loadSettings();
      refresh();
    };
    es.onerror = () => {
      conn.className = "conn off";
      conn.textContent = "Disconnected: retrying…";
    };
    es.addEventListener("fleet", (m) => {
      units = JSON.parse(m.data);
      drawUnits();
      renderFleet();
      legend();
      if (selected) {
        const inc = incidents.find((i) => i.event_id === selected);
        if (inc && document.activeElement !== $("d-unit")) renderDetail();
      }
    });
    es.onmessage = (msg) => {
      const e = JSON.parse(msg.data);
      if (e.kind === "reset") {
        $("log").replaceChildren();
        for (const tr of rowOf.values()) tr.remove();
        rowOf.clear();
        selected = null;
        fitted = false;
      }
      if (e.kind === "offer" && e.text.startsWith("Auto-dispatch")) loadSettings();
      $("log").prepend(logItem(e, true));
      refreshSoon();
    };
  }
  connect();
})();
