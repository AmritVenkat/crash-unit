// User (in-vehicle) view of one crash unit. Real ESP32 signals carry a green live dot.
"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const { esc } = CG;
  const params = new URLSearchParams(location.search);
  let uid = params.get("id"), snap = null, inc = null, units = [], amb = new Map(), dataMode = null;
  $("logo").insertAdjacentHTML("afterbegin", CG.LOGO);
  const view = CG.UnitView($("view"));

  function pickDefault() {
    if (uid) return;
    const hw = units.find((u) => u[6] === "hardware");
    uid = (hw || units[0] || [null])[0];
    if (uid) history.replaceState(null, "", `?id=${encodeURIComponent(uid)}`);
  }
  function fillPicker() {
    const p = $("pick");
    const ids = units.map((u) => u[0]).sort((a, b) => (a.startsWith("VEH") ? 1 : 0) - (b.startsWith("VEH") ? 1 : 0) || a.localeCompare(b));
    if (p.options.length === ids.length) { p.value = uid; return; }
    p.innerHTML = ids.map((i) => `<option ${i === uid ? "selected" : ""}>${esc(i)}</option>`).join("");
  }
  $("pick").onchange = (e) => { uid = e.target.value; history.replaceState(null, "", `?id=${encodeURIComponent(uid)}`); inc = null; snap = null; ws.watch([uid]); load(); };

  async function load() {
    if (!uid) return;
    snap = await CG.api(`/api/units/${encodeURIComponent(uid)}`).catch(() => null);
    inc = snap && snap.incident_id ? await CG.api(`/api/twin/incidents/${snap.incident_id}`).catch(() => null) : null;
    render();
  }

  function render() {
    if (!snap) return;
    view.update(snap);
    hero();
  }

  // ---------------------------------------------------------------- hero
  const R = 56, C = 2 * Math.PI * R;
  function ring(left, total) {
    return `<svg class="ring" viewBox="0 0 132 132" role="img" aria-label="${left.toFixed(0)} seconds left to cancel">
      <circle class="trk" cx="66" cy="66" r="${R}" fill="none" stroke-width="8"/>
      <circle class="prg" cx="66" cy="66" r="${R}" fill="none" stroke-width="8" stroke-linecap="round" stroke-dasharray="${C}"
        stroke-dashoffset="${(C * (1 - left / total)).toFixed(1)}" transform="rotate(-90 66 66)"/>
      <text x="66" y="74" text-anchor="middle">${Math.ceil(left)}</text><text class="u" x="66" y="94" text-anchor="middle">seconds</text></svg>`;
  }
  const fact = (k, v) => `<span class="fact">${esc(k)} <b>${v}</b></span>`;
  let heroKey = "";
  function hero() {
    const h = $("hero"), cancel = $("cancel");
    let cls, ic, title, text, facts = "", metric = "";
    cancel.hidden = true;
    if (inc && inc.status === "cancel_window") {
      const total = 10, left = Math.max(0, (Date.parse(inc.cancel_deadline) - Date.now()) / 1000);
      cls = "warn"; ic = "cancel_window"; title = "Crash detected";
      text = "Calling for help when the timer ends. Press cancel if everyone is fine.";
      facts = fact("Severity", esc(CG.sevLabel(inc.severity_class))) + fact("Event", esc(CG.pretty(inc.event_class)));
      metric = ring(left, total);
      cancel.hidden = false;
    } else if (inc && !["closed", "false_alarm"].includes(inc.status)) {
      const a = inc.ambulance_id && amb.get(inc.ambulance_id);
      const eta = a && a.eta_min != null ? a.eta_min : inc.eta_min;
      if (inc.ambulance_id) {
        cls = a && a.status === "on_scene" ? "help" : "alert"; ic = a && a.status === "to_hospital" ? "to_hospital" : "dispatched";
        title = a && a.status === "on_scene" ? "Ambulance is here" : a && a.status === "to_hospital" ? "On the way to hospital" : "Help is on the way";
        text = `Ambulance ${inc.ambulance_id} (${inc.ambulance_type}) is ${CG.statusLabel(a ? a.status : inc.status).toLowerCase()}. Stay in a safe place.`;
        facts = fact("Hospital", esc(inc.hospital_name || "choosing")) + fact("Severity", esc(CG.sevLabel(inc.severity_class)));
        if (eta != null && (!a || a.status !== "on_scene")) metric = `<div class="big-metric"><div class="n">${eta < 1 ? "<1" : Math.round(eta)}</div><div class="u">min away</div></div>`;
      } else {
        cls = "alert"; ic = "alert"; title = "Alert sent";
        text = inc.waiting ? "Your location and crash data were sent. All nearby ambulances are busy; the first free one is coming."
          : "Your location and crash data were sent. Finding the nearest ambulance.";
        facts = fact("Severity", esc(CG.sevLabel(inc.severity_class)));
      }
    } else if (inc) {
      cls = "done"; ic = inc.status === "false_alarm" ? "false_alarm" : "closed";
      title = inc.status === "false_alarm" ? "Cancelled" : "Incident closed";
      text = inc.status === "false_alarm" ? "No help was sent. The unit re-arms in a few seconds." : `Closed at ${inc.hospital_name || "the scene"}.`;
    } else {
      cls = "ok"; ic = "shield"; title = "All OK";
      text = snap && snap.kind === "hardware"
        ? (snap.connected ? "ESP32 connected. Crash unit armed and watching the road." : "ESP32 offline. Showing virtual values until it reconnects.")
        : "Crash unit armed and watching the road.";
      if (snap) {
        const s = snap.sensors;
        facts = fact("Airbag", esc(CG.pretty(s.airbag.fields.state))) + fact("Belts", `${s.seats.fields.belted} of ${s.seats.fields.occupants}`)
          + fact("Network", esc(s.vehicle.fields.network || "–"));
      }
    }
    h.className = `hero ${cls}`;
    const key = cls + title + ic;
    if (key !== heroKey) { $("h-icon").innerHTML = CG.icon(ic); $("h-title").textContent = title; heroKey = key; }
    $("h-text").textContent = text;
    $("h-facts").innerHTML = facts;
    $("h-metric").innerHTML = metric;
    $("h-metric").hidden = !metric;
  }
  setInterval(() => { if (inc && inc.status === "cancel_window") hero(); }, 200);

  $("cancel").onclick = () => CG.api(`/api/twin/units/${encodeURIComponent(uid)}/cancel`, { method: "POST" }).catch(() => {});
  // SOS: hold 2 s (same rule as the firmware's SOS button)
  let holdT = null, holdStart = 0, raf = 0;
  const fill = $("sos-fill");
  const down = (e) => {
    e.preventDefault(); holdStart = performance.now();
    const step = () => { const f = Math.min(1, (performance.now() - holdStart) / 2000); fill.style.transform = `scaleX(${f})`; if (f < 1) raf = requestAnimationFrame(step); };
    raf = requestAnimationFrame(step);
    holdT = setTimeout(() => CG.api(`/api/twin/units/${encodeURIComponent(uid)}/sos`, { method: "POST" }).catch(() => {
      $("h-text").textContent = "SOS not sent: this vehicle already has an open incident.";
    }), 2000);
  };
  const up = () => { clearTimeout(holdT); cancelAnimationFrame(raf); fill.style.transform = "scaleX(0)"; };
  const sos = $("sos");
  sos.addEventListener("pointerdown", down); sos.addEventListener("pointerup", up); sos.addEventListener("pointerleave", up);
  sos.addEventListener("keydown", (e) => { if ((e.key === " " || e.key === "Enter") && !e.repeat) down(e); });
  sos.addEventListener("keyup", up);

  function banner(dm) { if (dm) { dataMode = dm; CG.setMode($("mode"), dm); } }

  function onEvent(ev) {
    switch (ev.type) {
      case "hello":
        units = ev.units; banner(ev.data_mode);
        for (const a of ev.ambulances) amb.set(a.id, a);
        pickDefault(); fillPicker(); ws.watch([uid]); load();
        break;
      case "unit_status":
        if (ev.data_mode) banner(ev.data_mode);
        if (ev.units) {
          for (const u of ev.units) { const i = units.findIndex((x) => x[0] === u[0]); if (i < 0) units.push(u); else units[i] = u; }
          if (!uid) { pickDefault(); ws.watch([uid]); load(); }
          fillPicker();
        }
        if (ev.full && ev.id === uid) {
          snap = ev.full;
          if (snap.incident_id && snap.incident_id !== (inc && inc.id)) CG.api(`/api/twin/incidents/${snap.incident_id}`).then((d) => { inc = d; hero(); });
          render();
          if (ev.full.kind === "hardware" && dataMode) banner({ ...dataMode, live_units: ev.full.connected ? [...new Set([...dataMode.live_units, uid])] : dataMode.live_units.filter((x) => x !== uid) });
        }
        break;
      case "incident_created":
        if (ev.incident.unit_id === uid) { inc = ev.incident; hero(); }
        break;
      case "incident_updated":
        if (inc && ev.id === inc.id) { Object.assign(inc, ev.changes); hero(); }
        break;
      case "ambulance_moved":
        for (const c of ev.changed || []) amb.set(c.id, c);
        for (const [id, lat, lon, , status, incident, eta] of ev.moves) { const a = amb.get(id); if (a) Object.assign(a, { lat, lon, status, incident, eta_min: eta }); }
        if (inc && ev.moves.some((m) => m[0] === inc.ambulance_id)) hero();
        break;
    }
  }
  const ws = CG.connect(onEvent, (st) => CG.setConn($("conn"), st));
})();
