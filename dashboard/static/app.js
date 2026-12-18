// Dispatcher + ambulance views. Polls /api/incidents every 2 s.
// Ambulance mode (body[data-mode=ambulance]) is read-only: it never sends POST requests.
(() => {
  const MODE = document.body.dataset.mode;
  const READONLY = MODE === "ambulance";
  const SEV = { RED: "#e5484d", YELLOW: "#f2b01e", GREEN: "#3bb273" };
  const VEH = { two_wheeler: "Two-wheeler", car: "Car", truck: "Truck" };
  const DIR = { F: "frontal", B: "rear", L: "left side", R: "right side", "-": "no impact" };
  const $ = (id) => document.getElementById(id);

  const map = L.map("map", { zoomControl: true }).setView([12.96, 79.95], 10);
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 18,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
  }).addTo(map);
  const layer = L.layerGroup().addTo(map);

  let incidents = [];
  let selected = null;
  let lastDrawn = "";

  const fmtTime = (iso) => (iso ? new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "");
  const num = (v, d = 0) => (v === null || v === undefined ? "–" : Number(v).toFixed(d));

  function renderList() {
    const list = $("list");
    if (!list) return;
    $("empty").hidden = incidents.length > 0;
    list.innerHTML = "";
    for (const inc of incidents) {
      const b = document.createElement("button");
      b.className = "inc";
      b.type = "button";
      b.style.setProperty("--sev", SEV[inc.severity] || "var(--muted)");
      b.setAttribute("aria-current", String(inc.event_id === selected));
      const where = inc.lat == null ? "location unknown" : `${num(inc.lat, 4)}, ${num(inc.lon, 4)}`;
      b.innerHTML = `<span class="bar"></span><span class="body">
        <span class="l1"><span>${inc.severity} · ${VEH[inc.vehicle_type] || inc.vehicle_type}</span><span>${fmtTime(inc.ts_utc)}</span></span>
        <span class="l2">${where} · via ${inc.channels.join(" + ")}${inc.status !== "new" ? " · " + inc.status : ""}</span></span>`;
      b.addEventListener("click", () => { selected = inc.event_id; lastDrawn = ""; draw(); });
      list.appendChild(b);
    }
  }

  function marker(lat, lon, color, label, radius = 9) {
    return L.circleMarker([lat, lon], { radius, color: "#10161f", weight: 2, fillColor: color, fillOpacity: 1 })
      .bindTooltip(label, { direction: "top" });
  }

  function renderDetail(inc) {
    const d = $("detail");
    if (!inc) { d.hidden = true; return; }
    d.hidden = false;
    d.style.setProperty("--sev", SEV[inc.severity]);
    $("d-sev").textContent = inc.severity;
    $("d-what").textContent = inc.trigger === "manual" ? "Manual SOS" : "Automatic alert";
    $("d-title").textContent = `${VEH[inc.vehicle_type] || inc.vehicle_type}, ${DIR[inc.direction] || inc.direction} impact${inc.rollover ? ", rollover" : ""}`;
    $("d-sub").textContent = `Unit ${inc.device_id || "?"} · ${fmtTime(inc.ts_utc)} · received via ${inc.channels.join(" + ")}`
      + (inc.speed_before_kmh != null ? ` · speed before ${num(inc.speed_before_kmh)} km/h` : "");
    $("d-dv").innerHTML = `${num(inc.delta_v_kmh)} <small>km/h</small>`;
    $("d-pg").innerHTML = `${num(inc.peak_g)} <small>g</small>`;
    $("d-n").textContent = inc.impacts;
    const rec = inc.recommendation || { resources: [], notes: [] };
    $("d-res").innerHTML = rec.resources.map((r) => `<li>${r}</li>`).join("");
    $("d-notes").innerHTML = rec.notes.map((n) => `<li>${n}</li>`).join("");
    const h = rec.hospital;
    const r = inc.route;
    let dest = rec.advisory_only ? "Advisory only. No hospital suggested." : "No hospital suggested.";
    if (h) {
      dest = `<strong>${h.name}</strong><small>${h.straight_km} km straight line · emergency: ${h.emergency} · trauma: ${h.trauma_capable}`
        + (h.trauma_hint ? ` (name hint: ${h.trauma_hint})` : "") + `</small>`;
    }
    if (r) {
      dest += `<small>${r.base.name} to crash${h ? " to hospital" : ""}: ${num(r.distance_km, 1)} km`
        + (r.duration_min != null ? `, about ${num(r.duration_min)} min` : "")
        + ` (${r.source === "osrm" ? "OSRM road route" : "straight line, routing unavailable"}; ${r.label})</small>`;
    }
    $("d-dest").innerHTML = dest;
    if (!READONLY) {
      const last = inc.callbacks.length ? inc.callbacks[inc.callbacks.length - 1] : null;
      $("d-status").textContent = last ? `Call-back requested at ${fmtTime(last.at)} (simulated)` : "";
    }
  }

  function renderMap(inc) {
    layer.clearLayers();
    if (!inc || inc.lat == null) return;
    const pts = [[inc.lat, inc.lon]];
    marker(inc.lat, inc.lon, SEV[inc.severity], `Crash: ${inc.severity}`, 11).addTo(layer);
    const r = inc.route;
    if (r) {
      L.polyline(r.coords, { color: "#6cb4ee", weight: 4, opacity: .9, dashArray: r.source === "osrm" ? null : "8 8" })
        .bindTooltip(r.label).addTo(layer);
      marker(r.base.lat, r.base.lon, "#6cb4ee", r.base.name, 7).addTo(layer);
      pts.push([r.base.lat, r.base.lon]);
    }
    const h = inc.recommendation && inc.recommendation.hospital;
    if (h) {
      marker(h.lat, h.lon, "#e9eef4", `Hospital: ${h.name} (static data)`, 8).addTo(layer);
      pts.push([h.lat, h.lon]);
    }
    const panel = $("detail");
    const wide = window.innerWidth > 760 && !panel.hidden;
    const tl = wide ? [panel.offsetWidth + 48, 40] : [30, 30];
    const br = wide ? [40, 40] : [30, panel.hidden ? 30 : Math.min(panel.offsetHeight + 20, window.innerHeight * 0.6)];
    map.fitBounds(L.latLngBounds(pts), { maxZoom: 14, paddingTopLeft: tl, paddingBottomRight: br });
  }

  function draw() {
    if (READONLY) selected = incidents.length ? incidents[0].event_id : null;
    else if (!selected && incidents.length) selected = incidents[0].event_id;
    const inc = incidents.find((i) => i.event_id === selected);
    renderList();
    renderDetail(inc);
    const key = inc ? `${inc.event_id}:${inc.channels.length}:${inc.route ? inc.route.source : ""}` : "";
    if (key !== lastDrawn) { renderMap(inc); lastDrawn = key; }
  }

  async function poll() {
    try {
      const res = await fetch("/api/incidents");
      incidents = await res.json();
      $("live").textContent = `Updated ${new Date().toLocaleTimeString()}`;
      draw();
    } catch (e) {
      $("live").textContent = "Server not reachable. Retrying every 2 s.";
    }
  }

  if (!READONLY) {
    $("d-call").addEventListener("click", async () => {
      if (!selected) return;
      await fetch(`/api/incidents/${selected}/callback`, { method: "POST" });
      poll();
    });
  }
  poll();
  setInterval(poll, 2000);
})();
