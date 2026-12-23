// Ambulance crew phone page. Live over Server-Sent Events: the "fleet" event carries every unit's state,
// so a new offer for this unit shows up within a second. Device data is inserted as text, never as HTML.
(() => {
  const $ = (id) => document.getElementById(id);
  const uid = decodeURIComponent((location.pathname.split("/crew/")[1] || "").replace(/\/$/, ""));
  const VEH = { two_wheeler: "Two-wheeler", car: "Car", truck: "Truck" };
  const STATE = { available: "Available", notified: "New job offered", "en route": "En route to crash",
    "on scene": "On scene", transporting: "Transporting patient", "at hospital": "At hospital" };
  let me = null, inc = null, offerFor = null, soundOn = false, audio = null, watchId = null, lastSent = 0;

  const el = (tag, cls, text) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = String(text);
    return n;
  };
  // crew key from the link (/crew/<id>?ck=...): sent on every call when the control room has logins on
  const CK = new URLSearchParams(location.search).get("ck");
  const withKey = (path) => CK ? `${path}${path.includes("?") ? "&" : "?"}ck=${encodeURIComponent(CK)}` : path;
  const api = async (path, opts = {}) => {
    const r = await fetch(withKey(path), { headers: { "Content-Type": "application/json" }, ...opts });
    if (!r.ok) {
      const m = await r.json().catch(() => ({}));
      alert(m.detail || `Request failed (${r.status})`);
      return null;
    }
    return r.json();
  };
  const navLink = (lat, lon) => `https://www.google.com/maps/dir/?api=1&destination=${lat},${lon}&travelmode=driving`;

  // ---------- unit picker (/crew) ----------
  async function showPicker() {
    $("pick").hidden = false;
    const units = await api("/api/fleet");
    if (!units) return;
    $("units").replaceChildren(...units.map((u) => {
      const li = el("li");
      const a = el("a");
      a.href = `/crew/${encodeURIComponent(u.id)}`;
      a.append(el("b", "", u.id), el("span", "muted", u.base));
      li.append(a);
      return li;
    }));
  }

  // ---------- alert sound + vibration ----------
  function beep() {
    if (navigator.vibrate) navigator.vibrate([400, 150, 400, 150, 400]);
    if (!soundOn || !audio) return;
    const t = audio.currentTime;
    for (let i = 0; i < 3; i++) {
      const o = audio.createOscillator(), g = audio.createGain();
      o.frequency.value = 880;
      g.gain.setValueAtTime(0.25, t + i * 0.35);
      g.gain.setValueAtTime(0, t + i * 0.35 + 0.2);
      o.connect(g).connect(audio.destination);
      o.start(t + i * 0.35);
      o.stop(t + i * 0.35 + 0.22);
    }
  }
  $("sound").addEventListener("click", () => {
    audio = audio || new (window.AudioContext || window.webkitAudioContext)();
    audio.resume();
    soundOn = true;
    $("sound").textContent = "Alert sound on";
    $("sound").disabled = true;
    beep();
  });

  // ---------- render ----------
  async function loadIncident(eid) {
    inc = eid ? await api(`/api/incidents/${encodeURIComponent(eid)}`) : null;
  }

  function render() {
    if (!me) return;
    $("state").textContent = STATE[me.status] || me.status;
    $("where").textContent = me.returning ? "· driving back to base" : me.eta_min ? `· ETA ${me.eta_min} min` : "";

    const o = me.offer;
    $("offer").hidden = !o || !inc;
    if (o && inc) {
      $("o-sev").textContent = inc.severity;
      $("o-sev").className = `sev ${inc.severity}`;
      $("o-what").textContent = `${VEH[inc.vehicle_type] || inc.vehicle_type}${inc.rollover ? ", rollover" : ""}`;
      $("o-dist").textContent = (inc.recommendation && inc.recommendation.resources.length)
        ? `Bring: ${inc.recommendation.resources.join(", ")}` : "Standard ambulance";
      $("o-left").textContent = o.expires_in_s;
    }

    const active = me.incident && inc && inc.event_id === me.incident;
    $("job").hidden = !active;
    $("idle").hidden = !!(o || active);
    if (active) {
      $("j-id").textContent = inc.event_id;
      $("j-sev").textContent = inc.severity;
      $("j-sev").className = `sev ${inc.severity}`;
      $("j-what").textContent = `${VEH[inc.vehicle_type] || inc.vehicle_type}${inc.rollover ? ", rollover" : ""}`;
      const rec = inc.recommendation || {};
      const h = rec.hospital;
      const facts = [
        ["Location", inc.lat != null ? `${inc.lat.toFixed(5)}, ${inc.lon.toFixed(5)}` : "unknown: call dispatch"],
        ["Bring", (rec.resources || []).join(", ") || "standard"],
        ["Hospital", h ? `${h.name} (trauma: ${h.trauma_capable})` : "dispatch will advise"],
        ["Flags", (inc.flags || []).join(", ") || "none"],
        ["Notes", (rec.notes || []).join("; ") || "–"],
      ];
      $("j-facts").replaceChildren(...facts.flatMap(([k, v]) => [el("dt", "", k), el("dd", "", v)]));
      $("j-nav-crash").hidden = inc.lat == null;
      if (inc.lat != null) $("j-nav-crash").href = navLink(inc.lat, inc.lon);
      $("j-nav-hosp").hidden = !h;
      if (h) $("j-nav-hosp").href = navLink(h.lat, h.lon);
      renderSteps();
    }
  }

  function renderSteps() {
    const steps = [["on_scene", "Arrived on scene"], ["transporting", "Patient on board: to hospital"],
      ["at_hospital", "Arrived at hospital"], ["closed", "Job done: available"]];
    const order = ["dispatched", "on_scene", "transporting", "at_hospital", "closed"];
    const at = order.indexOf(inc.status);
    $("steps").replaceChildren(...steps.map(([s, label], k) => {
      const b = el("button", k + 1 === at + 1 ? "next" : "", label);
      b.type = "button";
      b.disabled = order.indexOf(s) <= at;
      b.addEventListener("click", () => api(`/api/units/${encodeURIComponent(uid)}/status`,
        { method: "POST", body: JSON.stringify({ status: s }) }));
      return b;
    }));
  }

  async function onFleet(units) {
    const u = units.find((x) => x.id === uid);
    if (!u) return;
    const newOffer = u.offer && u.offer.incident !== offerFor;
    me = u;
    offerFor = u.offer ? u.offer.incident : null;
    const want = (u.offer && u.offer.incident) || u.incident;
    if (want && (!inc || inc.event_id !== want || newOffer)) await loadIncident(want);
    if (!want) inc = null;
    if (newOffer) beep();
    render();
  }

  // ---------- actions ----------
  $("o-accept").addEventListener("click", () => api(`/api/units/${encodeURIComponent(uid)}/accept`, { method: "POST" }));
  $("o-decline").addEventListener("click", () => api(`/api/units/${encodeURIComponent(uid)}/decline`, { method: "POST" }));

  // ---------- live GPS ----------
  $("gps").addEventListener("click", () => {
    if (watchId !== null) {
      navigator.geolocation.clearWatch(watchId);
      watchId = null;
      $("gps").textContent = "Share live location";
      $("gps").classList.remove("on");
      $("gps-state").textContent = "Location not shared. The map shows a simulated position.";
      api(`/api/units/${encodeURIComponent(uid)}/simulate`, { method: "POST" });
      return;
    }
    if (!window.isSecureContext || !navigator.geolocation) {
      $("gps-state").textContent = "This browser blocks location on plain http. Open this page over https "
        + "(see docs/DISPATCH.md, 'Crew phones'), or on localhost.";
      return;
    }
    $("gps-state").textContent = "Asking for location permission…";
    watchId = navigator.geolocation.watchPosition(async (p) => {
      $("gps").textContent = "Stop sharing location";
      $("gps").classList.add("on");
      const now = Date.now();
      $("gps-state").textContent = `Sharing live location (±${Math.round(p.coords.accuracy)} m)`;
      if (now - lastSent < 3000) return;  // at most one update every 3 s
      lastSent = now;
      await fetch(withKey(`/api/units/${encodeURIComponent(uid)}/position`), { method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ lat: p.coords.latitude, lon: p.coords.longitude, accuracy: p.coords.accuracy }) });
    }, (err) => {
      $("gps-state").textContent = `Location error: ${err.message}`;
    }, { enableHighAccuracy: true, maximumAge: 2000, timeout: 20000 });
  });

  // ---------- live connection ----------
  function connect() {
    const es = new EventSource(withKey("/api/stream"));
    es.onopen = () => { $("conn").className = "conn on"; $("conn").textContent = "Live"; };
    es.onerror = () => { $("conn").className = "conn off"; $("conn").textContent = "Reconnecting…"; };
    es.addEventListener("fleet", (m) => onFleet(JSON.parse(m.data)));
    es.onmessage = async (m) => {  // a log entry about my job: refresh it
      const e = JSON.parse(m.data);
      if (inc && e.event_id === inc.event_id) { await loadIncident(inc.event_id); render(); }
    };
  }

  if (!uid) {
    showPicker();
  } else {
    $("unit").textContent = uid;
    document.title = `${uid} – ambulance crew`;
    $("me").hidden = false;
    connect();
  }
})();
