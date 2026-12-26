"""Family (ICE) notifications over ntfy, emergency-contact profiles, and the share links for one incident.

ntfy (https://ntfy.sh, or a self-hosted server) delivers a push notification to every phone subscribed to a topic.
Each vehicle can have one ICE profile with the relative's ntfy topic. When an alert leaves the cancel window,
the relative gets ONE high-priority push (alarm sound, a Google Maps link, a link to the read-only tracking page).
If the dispatcher later marks it a false alarm, they get ONE "CANCELLED" follow-up with the same event_id.

Rules this module enforces:
  * one alert per event_id: 4G and SMS copies, and retries, never notify twice;
  * a CANCELLED follow-up only goes out if the alert itself went out (a CANCEL during the window sends nothing);
  * delivery runs on a background thread: a slow or dead network never delays dispatch;
  * nothing is sent unless the vehicle has a profile with an ntfy topic.

The CrashGuard phone app gets every crash alert, not only one vehicle's: it listens to one shared random topic, the
"alert code" shown on /phone. The code is made the first time /phone is opened; before that nothing is sent.
Simulated crashes (virtual boards, the twin's Simulate button) are marked SIMULATED and limited to 6 a minute.

Privacy: anyone who knows an ntfy.sh topic name can read it. Use a long random topic, or a self-hosted server
with access control (CS_NTFY_SERVER, CS_NTFY_TOKEN). Tracking links carry an HMAC token so event ids alone cannot
be used to look up a crash.

Environment:
  CS_ICE_FILE        profiles file (default data/ice_profiles.json; git-ignored)
  CS_APP_TOPIC       alert code for the phone app (default: random, kept in data/app_alerts.txt; git-ignored)
  CS_NTFY_SERVER     default https://ntfy.sh
  CS_NTFY_TOKEN      optional bearer token for a protected server
  CS_PUBLIC_URL      base URL relatives can open, e.g. https://crashguard.example.org (default http://localhost:8000)
  CS_TRACK_SECRET    HMAC key for tracking tokens (default: random per server start, so links die on restart)
  CS_CONTROL_PHONE   control-room phone number shown as a tel: button on the tracking page
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import pathlib
import queue
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable

ROOT = pathlib.Path(__file__).resolve().parents[1]
DEFAULT_ICE = ROOT / "data" / "ice_profiles.json"
PROFILE_FIELDS = {"name": 80, "relation": 40, "phone": 20, "ntfy_topic": 64, "blood_group": 8, "allergies": 200,
                  "notes": 200, "consent_at": 24}
_TOPIC = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_PHONE = re.compile(r"^\+?[0-9 ()-]{6,20}$")
RETRIES = 3
CODE_CHARS = "abcdefghjkmnpqrstuvwxyz23456789"      # no 0/o or 1/l/i: people type this
APP_SIM_PER_MIN = 6


# ---------------------------------------------------------------------------------------------- links
def track_token(event_id: str, secret: bytes) -> str:
    return hmac.new(secret, str(event_id).encode(), hashlib.sha256).hexdigest()[:20]


def token_ok(event_id: str, token: str | None, secret: bytes) -> bool:
    return bool(token) and hmac.compare_digest(track_token(event_id, secret), str(token))


def jitsi_url(event_id: str, token: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]", "", str(event_id)).lower()
    return f"https://meet.jit.si/crash-{slug}-{token[:8]}"


def maps_url(lat, lon) -> str | None:
    if lat is None or lon is None:
        return None
    return f"https://www.google.com/maps/search/?api=1&query={float(lat):.6f},{float(lon):.6f}"


def tel_url(phone: str | None) -> str | None:
    if not phone:
        return None
    return "tel:" + re.sub(r"[^0-9+]", "", phone)


# ---------------------------------------------------------------------------------------------- ICE profiles
def clean_profile(body: dict) -> dict:
    """Validate and trim one profile. Raises ValueError with a message the API can show."""
    if not isinstance(body, dict):
        raise ValueError("profile must be a JSON object")
    out = {}
    for k, cap in PROFILE_FIELDS.items():
        v = body.get(k)
        if v is None or str(v).strip() == "":
            continue
        out[k] = str(v).strip()[:cap]
    if not out.get("name"):
        raise ValueError("name is required")
    if "ntfy_topic" in out and not _TOPIC.match(out["ntfy_topic"]):
        raise ValueError("ntfy_topic: letters, digits, - and _ only, at most 64")
    if "phone" in out and not _PHONE.match(out["phone"]):
        raise ValueError("phone: digits, spaces, + ( ) - only")
    return out


class IceStore:
    """Emergency-contact profiles keyed by vehicle or device id, kept in a JSON file."""

    def __init__(self, path: pathlib.Path | str | None = None):
        self.path = pathlib.Path(path or os.environ.get("CS_ICE_FILE") or DEFAULT_ICE)
        self.lock = threading.Lock()
        self.profiles: dict[str, dict] = {}
        if self.path.exists():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                for vid, p in (raw.get("profiles") or {}).items():
                    try:
                        self.profiles[str(vid)] = clean_profile(p)
                    except ValueError as e:
                        print(f"ICE profile {vid} skipped: {e}", flush=True)
            except (OSError, ValueError) as e:
                print(f"ICE profiles not loaded from {self.path}: {e}", flush=True)

    def get(self, vehicle_id: str | None) -> dict | None:
        return self.profiles.get(str(vehicle_id)) if vehicle_id else None

    def put(self, vehicle_id: str, body: dict) -> dict:
        p = clean_profile(body)
        with self.lock:
            self.profiles[str(vehicle_id)[:40]] = p
            self._save()
        return p

    def delete(self, vehicle_id: str) -> bool:
        with self.lock:
            gone = self.profiles.pop(str(vehicle_id), None) is not None
            if gone:
                self._save()
        return gone

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"profiles": self.profiles}, indent=1), encoding="utf-8")
        tmp.replace(self.path)


# ---------------------------------------------------------------------------------------------- delivery
PRIORITY = {"urgent": 5, "high": 4, "default": 3}


def ntfy_post(server: str, topic: str, message: str, headers: dict, token: str | None = None,
              timeout: float = 8.0) -> int:
    """Publish as JSON (POST to the server root): URLs with commas, such as map links, are safe in JSON but break
    ntfy's comma-separated Actions header."""
    body = {"topic": topic, "message": message, "title": headers.get("Title", ""),
            "priority": PRIORITY.get(headers.get("Priority", "default"), 3),
            "tags": [t for t in headers.get("Tags", "").split(",") if t]}
    if headers.get("Click"):
        body["click"] = headers["Click"]
    if headers.get("Actions"):
        body["actions"] = [{"action": "view", "label": label, "url": url, "clear": False}
                           for label, url in headers["Actions"]][:3]
    hdrs = {"Content-Type": "application/json"}
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(server.rstrip("/") + "/", data=json.dumps(body).encode("utf-8"), headers=hdrs,
                                 method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 - server URL comes from the operator
        return r.status


SEV_TEXT = {"RED": "SEVERE", "YELLOW": "MODERATE", "GREEN": "MINOR", "critical": "CRITICAL", "severe": "SEVERE",
            "moderate": "MODERATE", "minor": "MINOR", "manual_sos": "SOS PRESSED"}


class Notifier:
    def __init__(self, ice: IceStore | None = None, sender: Callable[..., int] | None = None,
                 server: str | None = None, public_url: str | None = None, secret: bytes | None = None,
                 token: str | None = None, retry_wait_s: float = 2.0, start: bool = True,
                 detail: str | None = None):
        self.ice = ice if ice is not None else IceStore()
        self.sender = sender or ntfy_post
        self.server = server or os.environ.get("CS_NTFY_SERVER") or "https://ntfy.sh"
        self.token = token or os.environ.get("CS_NTFY_TOKEN") or None
        self.public_url = (public_url or os.environ.get("CS_PUBLIC_URL") or "http://localhost:8000").rstrip("/")
        env_secret = os.environ.get("CS_TRACK_SECRET")
        self.secret = secret or (env_secret.encode() if env_secret else secrets.token_bytes(32))
        self.control_phone = os.environ.get("CS_CONTROL_PHONE") or None
        # What the push itself may say. A public ntfy.sh topic can be read by anyone who guesses its name, so by
        # default the push carries no name, vehicle id or location: only "open this link" (the link needs a
        # per-incident token). "full" is for a self-hosted server with access control (CS_NTFY_TOKEN set).
        self.detail = (detail or os.environ.get("CS_NTFY_DETAIL") or ("full" if self.token else "minimal")).lower()
        self.retry_wait_s = retry_wait_s
        self.app_file = pathlib.Path(os.environ.get("CS_APP_ALERTS_FILE") or ROOT / "data" / "app_alerts.txt")
        self.app_topic = os.environ.get("CS_APP_TOPIC") or (
            self.app_file.read_text(encoding="utf-8").strip() if self.app_file.exists() else None)
        self.sim_times: list[float] = []
        self.sent: dict[tuple[str, str], float] = {}     # (event_id, kind) -> when queued
        self.log: list[dict] = []
        self.lock = threading.Lock()
        self.q: queue.Queue = queue.Queue()
        self.worker = None
        if start:
            self.worker = threading.Thread(target=self._run, name="ntfy", daemon=True)
            self.worker.start()

    # ---- links for one incident
    def links(self, event_id: str, lat=None, lon=None) -> dict:
        tok = track_token(event_id, self.secret)
        return {"track_url": f"{self.public_url}/track/{event_id}?k={tok}", "jitsi_url": jitsi_url(event_id, tok),
                "maps_url": maps_url(lat, lon), "control_phone": self.control_phone,
                "control_tel": tel_url(self.control_phone)}

    def token_ok(self, event_id: str, token: str | None) -> bool:
        return token_ok(event_id, token, self.secret)

    def status(self, event_id: str) -> list[dict]:
        with self.lock:
            return [e for e in self.log if e["event_id"] == event_id]

    # ---- the two messages
    def alert(self, ev: dict) -> bool:
        """ev: event_id, vehicle_id, severity, lat, lon, gps_fix, vehicle_label?, hospital?. Returns True if queued."""
        eid = str(ev["event_id"])
        prof = self.ice.get(ev.get("vehicle_id"))
        if not prof or not prof.get("ntfy_topic"):
            return False
        with self.lock:
            if (eid, "alert") in self.sent:
                return False
            self.sent[(eid, "alert")] = time.time()
        sev = SEV_TEXT.get(str(ev.get("severity")), str(ev.get("severity") or "UNKNOWN").upper())
        links = self.links(eid, ev.get("lat"), ev.get("lon"))
        if self.detail != "full":
            lines = ["CrashGuard: a crash alert involves someone who listed you as their emergency contact.",
                     "Nobody cancelled during the countdown, so the control room has been alerted.",
                     f"Open the secure link for location and status: {links['track_url']}",
                     "Do not drive to the scene if it is unsafe; follow the control room's advice."]
            actions = [("Open secure link", links["track_url"])]
            if links["control_tel"]:
                actions.append(("Call control room", links["control_tel"]))
            headers = {"Title": f"CRASH ALERT: {sev}", "Priority": "urgent" if sev != "MINOR" else "high",
                       "Tags": "rotating_light,ambulance", "Actions": actions, "Click": links["track_url"]}
            self._queue(eid, "alert", prof["ntfy_topic"], "\n".join(lines), headers)
            return True
        who = prof.get("name", "your contact")
        veh = ev.get("vehicle_label") or ev.get("vehicle_id")
        lines = [f"CrashGuard detected a {sev} crash involving {veh} ({who}'s ICE contact list).",
                 "Nobody cancelled during the countdown, so the control room has been alerted."]
        if ev.get("gps_fix") is False or links["maps_url"] is None:
            lines.append("Location: NO GPS FIX - the position may be old or missing.")
        elif links["maps_url"]:
            lines.append(f"Location: {links['maps_url']}")
        lines.append(f"Live status: {links['track_url']}")
        lines.append(f"Event {eid}. Do not drive to the scene if it is unsafe; follow the control room's advice.")
        actions = [("Track", links["track_url"])]
        if links["maps_url"]:
            actions.append(("Map", links["maps_url"]))
        if links["control_tel"]:
            actions.append(("Call control room", links["control_tel"]))
        headers = {"Title": f"CRASH ALERT: {sev} - {veh}"[:120], "Priority": "urgent" if sev != "MINOR" else "high",
                   "Tags": "rotating_light,ambulance", "Actions": actions}
        if links["maps_url"]:
            headers["Click"] = links["maps_url"]
        self._queue(eid, "alert", prof["ntfy_topic"], "\n".join(lines), headers)
        return True

    def cancelled(self, event_id: str, vehicle_id: str | None, reason: str = "marked a false alarm") -> bool:
        eid = str(event_id)
        prof = self.ice.get(vehicle_id)
        with self.lock:
            if (eid, "alert") not in self.sent or (eid, "cancelled") in self.sent:
                return False
            self.sent[(eid, "cancelled")] = time.time()
        if not prof or not prof.get("ntfy_topic"):
            return False
        msg = (f"CANCELLED: the crash alert for event {eid} was {reason} by the control room. "
               "No ambulance is needed. If you cannot reach your contact, call them or the control room.")
        headers = {"Title": f"CANCELLED - crash alert {eid}"[:120], "Priority": "high", "Tags": "white_check_mark"}
        self._queue(eid, "cancelled", prof["ntfy_topic"], msg, headers)
        return True

    # ---- the CrashGuard phone app
    def app_code(self) -> str:
        """The app's topic. Made on first use, then kept, so phones stay subscribed after a restart."""
        with self.lock:
            if not self.app_topic:
                part = "-".join("".join(secrets.choice(CODE_CHARS) for _ in range(4)) for _ in range(3))
                self.app_file.parent.mkdir(parents=True, exist_ok=True)
                self.app_file.write_text(f"cg-{part}", encoding="utf-8")
                self.app_topic = f"cg-{part}"
            return self.app_topic

    def app_alert(self, event_id: str, severity, simulated: bool) -> bool:
        """Tell every phone running the app. The tags let the app replace the alert when it is cancelled."""
        eid, now = str(event_id), time.time()
        with self.lock:
            if not self.app_topic or (eid, "app") in self.sent:
                return False
            if simulated:       # never limits a real unit
                self.sim_times = [t for t in self.sim_times if now - t < 60]
                if len(self.sim_times) >= APP_SIM_PER_MIN:
                    return False
                self.sim_times.append(now)
            self.sent[(eid, "app")] = now
        sev = SEV_TEXT.get(str(severity), str(severity or "UNKNOWN").upper())
        url = self.links(eid)["track_url"]
        title = f"{'SIMULATED crash' if simulated else 'Crash'}: {sev}"
        msg = "Nobody pressed CANCEL within 15 seconds. The control room has the alert. "
        headers = {"Title": title, "Priority": "urgent", "Tags": f"rotating_light,crash,event_{eid}"}
        if urllib.parse.urlsplit(url).hostname in ("localhost", "127.0.0.1"):     # a phone cannot open that
            msg += "Location and ambulance status are on the dashboard."
        else:
            msg += "Open for location and ambulance status."
            headers["Click"] = url
        self._queue(eid, "app", self.app_topic, msg, headers)
        return True

    def app_cancelled(self, event_id: str) -> bool:
        eid = str(event_id)
        with self.lock:
            if (eid, "app") not in self.sent or (eid, "app_cancelled") in self.sent:
                return False
            self.sent[(eid, "app_cancelled")] = time.time()
        self._queue(eid, "app_cancelled", self.app_topic, "The control room marked this alert as a false alarm.",
                    {"Title": "Crash alert cancelled", "Priority": "high",
                     "Tags": f"white_check_mark,cancelled,event_{eid}"})
        return True

    def app_test(self) -> dict:
        eid = f"test-{secrets.token_hex(4)}"
        self._queue(eid, "app_test", self.app_code(), "Crash alerts reach this phone.",
                    {"Title": "Test alert", "Priority": "high", "Tags": f"test,event_{eid}"})
        return {"event_id": eid}

    # ---- background queue
    def _queue(self, eid, kind, topic, msg, headers):
        entry = {"event_id": eid, "kind": kind, "topic": topic, "state": "queued", "attempts": 0,
                 "queued_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "error": None}
        with self.lock:
            self.log.append(entry)
            del self.log[:-500]
        self.q.put((entry, msg, headers))

    def _run(self):
        while True:
            item = self.q.get()
            try:
                self._deliver(*item)
            finally:
                self.q.task_done()

    def _deliver(self, entry, msg, headers):
        for attempt in range(1, RETRIES + 1):
            entry["attempts"] = attempt
            try:
                code = self.sender(self.server, entry["topic"], msg, headers, self.token)
                if code and 200 <= int(code) < 300:
                    entry.update(state="sent", error=None)
                    return
                entry["error"] = f"HTTP {code}"
            except (urllib.error.URLError, OSError, ValueError) as e:
                entry["error"] = str(e)[:200]
            if attempt < RETRIES:
                time.sleep(self.retry_wait_s * attempt)
        entry["state"] = "failed"
        print(f"ntfy {entry['kind']} for {entry['event_id']} failed: {entry['error']}", flush=True)

    def flush(self, timeout: float = 5.0) -> bool:
        """Wait until the queue is empty (tests)."""
        end = time.time() + timeout
        while time.time() < end:
            if self.q.unfinished_tasks == 0:
                return True
            time.sleep(0.01)
        return False
