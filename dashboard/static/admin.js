// Control-room admin view. Live: the server pushes every log entry over Server-Sent Events (/api/stream);
// each push triggers a re-fetch of incidents and units. All device data is inserted as text, never as HTML.
(() => {
  const $ = (id) => document.getElementById(id);
  const SEV = { RED: "#e5484d", YELLOW: "#f2b01e", GREEN: "#3bb273" };
  const STEPS = ["new", "acknowledged", "dispatched", "on_scene", "transporting", "at_hospital", "closed"];
  const STEP_LABEL = { new: "New", acknowledged: "Acknowledged", dispatched: "Dispatched", on_scene: "On scene",
    transporting: "Transporting", at_hospital: "At hospital", closed: "Closed" };
  const STEP_SHORT = { new: "New", acknowledged: "Ack", dispatched: "Sent", on_scene: "Scene",
    transporting: "Moving", at_hospital: "Hospital", closed: "Closed" };
  const NEXT = { new: ["acknowledged", "Acknowledge"], dispatched: ["on_scene", "Mark on scene"],
    on_scene: ["transporting", "Mark transporting"], transporting: ["at_hospital", "Mark at hospital"],
    at_hospital: ["closed", "Close"] };
  const VEH = { two_wheeler: "Two-wheeler", car: "Car", truck: "Truck" };

  let incidents = [], units = [], selected = null, known = new Set(), first = true;
  let map = null, layer = null, mapFor = null;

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
    if (!entries) return;
    const ol = $("log");
    ol.replaceChildren(...entries.slice().reverse().map((e) => logItem(e, false)));
  }

  // ---------- incidents + fleet ----------
  async function refresh() {
    const [inc, un] = await Promise.all([api("/api/incidents"), api("/api/units")]);
    if (!inc || !un) return;
    incidents = inc;
    units = un;
    renderCounts();
    renderFleet();
    renderRows();
    renderDetail();
    first = false;
  }
  let pending = null;
  const refreshSoon = () => { clearTimeout(pending); pending = setTimeout(refresh, 120); };

  function renderCounts() {
    const open = incidents.filter((i) => i.status !== "closed");
    $("c-open").textContent = open.length;
    for (const s of ["RED", "YELLOW", "GREEN"]) $(`c-${s.toLowerCase()}`).textContent = open.filter((i) => i.severity === s).length;
    $("c-units").textContent = `${units.filter((u) => u.status === "available").length}/${units.length}`;
  }

  function renderFleet() {
    $("fleet").replaceChildren(...units.map((u) => {
      const li = el("li", u.status === "available" ? "" : "busy");
      li.append(el("b", "", u.id), el("span", "st", u.incident ? `${u.status} · ${u.incident}` : u.status));
      li.title = u.base;
      return li;
    }));
  }

  function renderRows() {
    $("empty").hidden = incidents.length > 0;
    $("rows").replaceChildren(...incidents.map((i) => {
      const tr = el("tr", i.status === "closed" ? "closed" : "");
      if (!first && !known.has(i.event_id)) tr.classList.add("fresh");
      known.add(i.event_id);
      tr.tabIndex = 0;
      tr.setAttribute("aria-selected", String(i.event_id === selected));
      const sev = el("td");
      sev.append(el("span", `pill ${i.severity}`, i.severity));
      tr.append(el("td", "", clock(i.first_seen)), el("td", "", i.event_id), sev,
        el("td", "", VEH[i.vehicle_type] || i.vehicle_type), el("td", "", STEP_LABEL[i.status] || i.status),
        el("td", "", i.unit || (i.suggested_unit ? `(${i.suggested_unit}?)` : "–")),
        el("td", "", num(i.delta_v_kmh)), el("td", "", num(i.peak_g)), el("td", "", (i.channels || []).join(" + ")),
        el("td", "", (i.flags || []).join(", ") || "–"));
      const pick = () => { selected = i.event_id; renderRows(); renderDetail(); };
      tr.addEventListener("click", pick);
      tr.addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); pick(); } });
      return tr;
    }));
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

    // unit picker: free units, plus the one already on this incident; suggested first
    const opts = units.filter((u) => u.status === "available" || u.incident === inc.event_id);
    const sel = $("d-unit");
    sel.replaceChildren(...opts.map((u) => {
      const o = el("option", "", `${u.id} · ${u.base.replace("Demo base - ", "")}${u.id === inc.suggested_unit ? " (nearest)" : ""}`);
      o.value = u.id;
      return o;
    }));
    sel.value = inc.unit || inc.suggested_unit || (opts[0] && opts[0].id) || "";
    const closed = inc.status === "closed";
    sel.disabled = closed || !opts.length;
    $("d-assign").disabled = closed || !opts.length;
    $("d-assign").textContent = inc.unit ? "Re-assign" : "Dispatch";
    const nx = NEXT[inc.status];
    $("d-next").hidden = !nx;
    if (nx) $("d-next").textContent = nx[1];
    $("d-close").hidden = closed || inc.status === "at_hospital";
    $("d-call").disabled = closed;

    const rec = inc.recommendation || {};
    const h = rec.hospital;
    const r = inc.route;
    kv($("d-rec"), [
      ["Hospital", h ? `${h.name} (${h.straight_km} km straight-line)` : "none"],
      ["Hospital data", h ? `emergency: ${h.emergency}, trauma: ${h.trauma_capable}${h.trauma_hint ? ` (hint: ${h.trauma_hint})` : ""}` : null],
      ["Resources", (rec.resources || []).join(", ") || "standard ambulance"],
      ["Notes", (rec.notes || []).join("; ")],
      ["Route", r ? `${r.distance_km} km${r.duration_min ? `, ~${r.duration_min} min` : ""} from ${r.base ? r.base.name : "?"} (${r.source === "osrm" ? "OSRM" : "straight line"})` : "no location"],
      ["Assigned unit", inc.unit],
      ["Call-backs", (inc.callbacks || []).length ? `${inc.callbacks.length} (simulated)` : null],
    ]);
    kv($("d-fields"), [
      ["Event ID", inc.event_id], ["Device", inc.device_id], ["Crash time (UTC)", inc.ts_utc],
      ["Trigger", inc.trigger], ["Vehicle", inc.vehicle_type], ["Severity", `${inc.severity} (heuristic estimate)`],
      ["Delta-V", inc.delta_v_kmh != null ? `${num(inc.delta_v_kmh)} km/h` : null],
      ["Peak", inc.peak_g != null ? `${num(inc.peak_g)} g` : null], ["Direction", inc.direction],
      ["Impacts", inc.impacts], ["Rollover", inc.rollover ? "yes" : "no"], ["Flags", (inc.flags || []).join(", ")],
      ["Location", inc.lat != null ? `${num(inc.lat, 5)}, ${num(inc.lon, 5)}` : "unknown (no GPS fix)"],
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
    drawMap(inc);
  }

  function drawMap(inc) {
    if (!window.L) return;
    if (!map) {
      map = L.map("d-map", { zoomControl: false, attributionControl: true });
      L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 18, attribution: "© OpenStreetMap" }).addTo(map);
      layer = L.layerGroup().addTo(map);
    }
    const key = `${inc.event_id}:${inc.route ? inc.route.coords.length : 0}`;
    if (key === mapFor) return;
    mapFor = key;
    layer.clearLayers();
    $("d-map").hidden = inc.lat == null;
    if (inc.lat == null) return;
    const pts = [[inc.lat, inc.lon]];
    const dot = (lat, lon, color, label, radius) =>
      L.circleMarker([lat, lon], { radius, color: "#10161f", weight: 2, fillColor: color, fillOpacity: 1 }).bindTooltip(label).addTo(layer);
    if (inc.route) {
      L.polyline(inc.route.coords, { color: "#6cb4ee", weight: 4, dashArray: inc.route.source === "osrm" ? null : "6 6" }).addTo(layer);
      pts.push(...inc.route.coords);
      if (inc.route.base) dot(inc.route.base.lat, inc.route.base.lon, "#6cb4ee", inc.route.base.name, 7);
    }
    const h = inc.recommendation && inc.recommendation.hospital;
    if (h) dot(h.lat, h.lon, "#e9eef4", `Hospital: ${h.name}`, 7);
    dot(inc.lat, inc.lon, SEV[inc.severity], `Crash: ${inc.severity}`, 10);
    setTimeout(() => { map.invalidateSize(); map.fitBounds(pts, { padding: [18, 18], maxZoom: 14 }); }, 0);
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
    if (confirm(`Close incident ${selected}? Its unit becomes available again.`))
      api(`/api/incidents/${selected}/status`, { method: "POST", body: JSON.stringify({ status: "closed" }) });
  });
  $("d-call").addEventListener("click", () => api(`/api/incidents/${selected}/callback`, { method: "POST" }));
  $("d-noteform").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const text = $("d-note").value.trim();
    if (!text) return;
    if (await api(`/api/incidents/${selected}/note`, { method: "POST", body: JSON.stringify({ text }) })) $("d-note").value = "";
  });

  // ---------- live connection ----------
  function connect() {
    const conn = $("conn");
    const es = new EventSource("/api/stream");
    es.onopen = () => {
      conn.className = "conn on";
      conn.textContent = "Live: connected";
      loadLog();  // catch up on anything missed while disconnected
      refresh();
    };
    es.onerror = () => {
      conn.className = "conn off";
      conn.textContent = "Disconnected: retrying…";
    };
    es.onmessage = (msg) => {
      const e = JSON.parse(msg.data);
      if (e.kind === "reset") { $("log").replaceChildren(); known.clear(); selected = null; }
      $("log").prepend(logItem(e, true));
      refreshSoon();
    };
  }
  connect();
})();
