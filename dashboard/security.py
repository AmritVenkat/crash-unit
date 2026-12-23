"""Who may call what: device signatures, operator login, crew links. Pure ASGI middleware.

Three kinds of caller:

  devices    POST /api/incidents, /api/sms, /api/telemetry. Signed with a per-device key:
               X-CG-Device: <device_id>   X-CG-Ts: <unix seconds, or uptime>   X-CG-Sig: hex(HMAC-SHA256(key, ts + "." + body))
             CS_DEVICE_AUTH=off      no checks
                           =warn     (default) unsigned requests are accepted and marked unsigned; a WRONG
                                     signature is always refused
                           =enforce  unsigned requests are refused too
             Keys: CS_DEVICE_KEYS="CU-0001:hexkey,CU-0002:hexkey" or data/device_keys.json {"CU-0001": "hexkey"}.
             Replay: with a real clock the timestamp must be within 5 minutes; every signature is accepted once.
             The SMS gateway forwards texts as device "sms-gateway" (the CS1 text has its own CRC, not a MAC).

  operators  everything else under /api, and the control-room pages, when CS_ADMIN_TOKEN is set.
             Log in at /login (HttpOnly, SameSite=Strict cookie, 12 h) or send "Authorization: Bearer <token>".
             Without CS_ADMIN_TOKEN the dashboard is OPEN (demo mode) and says so in /api/meta and the terminal.

  crews      /crew/<uid>?ck=<crew key> and the API calls that page makes. The key is printed by
             `python -m dashboard.security crew-links` and is bound to one unit.

  hospitals  /hospital/<id>?hk=<key>: read-only inbound screen for one emergency department.

  public     /static, /track/<id>?k=<token> (relatives, token per incident), /api/hospitals, /api/meta, /login,
             /b/<device> and POST /api/bystander/<device> (the QR sticker; rate limited).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import pathlib
import re
import secrets
import sys
import time
import urllib.parse
from collections import OrderedDict

ROOT = pathlib.Path(__file__).resolve().parents[1]
KEYS_FILE = ROOT / "data" / "device_keys.json"
COOKIE = "cg_op"
SESSION_S = 12 * 3600
REPLAY_WINDOW_S = 300
DEVICE_ROUTES = {("POST", "/api/incidents"), ("POST", "/api/sms"), ("POST", "/api/telemetry")}
PUBLIC_PREFIXES = ("/static/", "/track/", "/api/track/", "/login", "/logout", "/favicon",
                   "/b/", "/api/bystander/")      # bystanders at a crash must never need an account
PUBLIC_EXACT = {"/api/hospitals", "/api/meta", "/api/auth"}
_CREW_UNIT = re.compile(r"^/(?:crew|api/units)/([^/]+)")
_CREW_READ = re.compile(r"^/api/(?:fleet|stream|incidents/[^/]+)$")
_HOSPITAL = re.compile(r"^/(?:hospital|api/hospital)/([^/]+)")


def _sign(key: bytes, msg: str) -> str:
    return hmac.new(key, msg.encode(), hashlib.sha256).hexdigest()


def device_signature(key_hex: str, ts: int | str, body: bytes) -> str:
    """What a device sends in X-CG-Sig. Mirrors the firmware (mbedtls HMAC-SHA256)."""
    return hmac.new(bytes.fromhex(key_hex), str(ts).encode() + b"." + body, hashlib.sha256).hexdigest()


def load_device_keys(env: str | None = None, path: pathlib.Path = KEYS_FILE) -> dict[str, bytes]:
    keys: dict[str, bytes] = {}
    if path.exists():
        try:
            keys.update({k: bytes.fromhex(v) for k, v in json.loads(path.read_text()).items()})
        except Exception as e:  # noqa: BLE001
            print(f"[security] could not read {path}: {e!r}", flush=True)
    for part in filter(None, (env if env is not None else os.environ.get("CS_DEVICE_KEYS", "")).split(",")):
        dev, _, k = part.partition(":")
        keys[dev.strip()] = bytes.fromhex(k.strip())
    return keys


class Policy:
    def __init__(self, admin_token: str | None = None, device_mode: str | None = None,
                 device_keys: dict[str, bytes] | None = None, secret: bytes | None = None, clock=time.time):
        self.admin_token = admin_token if admin_token is not None else (os.environ.get("CS_ADMIN_TOKEN") or None)
        self.device_mode = (device_mode or os.environ.get("CS_DEVICE_AUTH") or "warn").lower()
        if self.device_mode not in ("off", "warn", "enforce"):
            raise ValueError("CS_DEVICE_AUTH must be off, warn or enforce")
        self.device_keys = device_keys if device_keys is not None else load_device_keys()
        env_secret = os.environ.get("CS_SESSION_SECRET")
        self.secret = secret or (env_secret.encode() if env_secret else
                                 hashlib.sha256(b"cg-session:" + (self.admin_token or secrets.token_hex(16)).encode()).digest())
        self.clock = clock
        self._seen: OrderedDict[str, float] = OrderedDict()

    # ---- operators
    @property
    def open(self) -> bool:
        return not self.admin_token

    def session_cookie(self) -> str:
        exp = int(self.clock()) + SESSION_S
        return f"{exp}.{_sign(self.secret, f'op:{exp}')}"

    def session_ok(self, value: str | None) -> bool:
        if not value or "." not in value:
            return False
        exp, _, sig = value.partition(".")
        return exp.isdigit() and int(exp) > self.clock() and hmac.compare_digest(sig, _sign(self.secret, f"op:{exp}"))

    def token_ok(self, token: str | None) -> bool:
        return bool(self.admin_token and token and hmac.compare_digest(token.encode(), self.admin_token.encode()))

    # ---- crews
    def crew_key(self, uid: str) -> str:
        return _sign(self.secret, f"crew:{uid}")[:20]

    def crew_ok(self, uid: str | None, key: str | None) -> bool:
        return bool(uid and key and hmac.compare_digest(key, self.crew_key(uid)))

    def hospital_key(self, hid: str) -> str:
        return _sign(self.secret, f"hospital:{hid}")[:20]

    def hospital_ok(self, hid: str | None, key: str | None) -> bool:
        return bool(hid and key and hmac.compare_digest(key, self.hospital_key(hid)))

    def crew_any(self, key: str | None, units: list[str]) -> bool:
        return bool(key) and any(self.crew_ok(u, key) for u in units)

    # ---- devices
    def check_device(self, headers: dict, body: bytes) -> tuple[str, str | None]:
        """("verified" | "unsigned" | "rejected", reason)."""
        if self.device_mode == "off":
            return "unsigned", None
        dev, ts, sig = headers.get("x-cg-device"), headers.get("x-cg-ts"), headers.get("x-cg-sig")
        if not (dev and ts and sig):
            if self.device_mode == "enforce":
                return "rejected", "unsigned request (CS_DEVICE_AUTH=enforce)"
            return "unsigned", None
        key = self.device_keys.get(dev)
        if key is None:
            return "rejected", f"unknown device {dev}"
        if not ts.isdigit():
            return "rejected", "bad timestamp"
        if int(ts) > 1_700_000_000 and abs(self.clock() - int(ts)) > REPLAY_WINDOW_S:
            return "rejected", "timestamp outside the 5 minute window"
        good = hmac.new(key, ts.encode() + b"." + body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(good, sig.lower()):
            return "rejected", "bad signature"
        if sig in self._seen:
            return "rejected", "replayed signature"
        self._seen[sig] = self.clock()
        while len(self._seen) > 5000:
            self._seen.popitem(last=False)
        if body[:1] == b"{":
            try:
                claimed = json.loads(body).get("device_id")
            except Exception:  # noqa: BLE001
                claimed = None
            if claimed and claimed != dev and dev != "sms-gateway":
                return "rejected", "device_id in the body does not match the signing device"
        return "verified", dev


def _cookies(raw: str) -> dict:
    out = {}
    for part in raw.split(";"):
        k, _, v = part.strip().partition("=")
        if k:
            out[k] = v
    return out


async def _send(send, status: int, body: bytes, ctype: str = "application/json", extra: list | None = None):
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", ctype.encode()), (b"cache-control", b"no-store"), *(extra or [])]})
    await send({"type": "http.response.body", "body": body})


LOGIN_HTML = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>CrashGuard control room login</title>
<style>body{font:16px/1.5 system-ui,sans-serif;background:#0e1620;color:#e8eef4;display:grid;place-items:center;min-height:100vh;margin:0}
form{background:#16212d;padding:28px;border-radius:10px;width:min(340px,90vw)}h1{font-size:20px;margin:0 0 4px}p{color:#a9b8c6;margin:0 0 18px;font-size:14px}
label{display:block;font-size:14px;margin-bottom:6px}input{width:100%;box-sizing:border-box;padding:10px;border-radius:6px;border:1px solid #33475b;background:#0e1620;color:inherit;font-size:16px}
button{margin-top:14px;width:100%;padding:11px;border:0;border-radius:6px;background:#f5b53d;color:#111;font-weight:600;font-size:16px;cursor:pointer}
.err{color:#ff8a80}</style>
<form method="post" action="/login"><h1>Control room</h1><p>Operators only. Relatives use the link in their alert.</p>
__ERR__<label for="t">Access token</label><input id="t" name="token" type="password" autocomplete="current-password" required autofocus>
<input type="hidden" name="next" value="__NEXT__"><button type="submit">Sign in</button></form></html>"""


class AuthMiddleware:
    def __init__(self, app, policy: Policy, units=lambda: []):
        self.app, self.policy, self.units = app, policy, units

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        p = self.policy
        path, method = scope["path"], scope.get("method", "GET")
        headers = {k.decode().lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        query = urllib.parse.parse_qs(scope.get("query_string", b"").decode())
        scope.setdefault("state", {})

        if scope["type"] == "http" and (method, path) in DEVICE_ROUTES:
            body, more = b"", True
            while more:
                msg = await receive()
                body += msg.get("body", b"")
                more = msg.get("more_body", False)
            verdict, info = p.check_device(headers, body)
            if verdict == "rejected":         # a wrong signature is refused for everyone, operators included
                return await _send(send, 401, json.dumps({"detail": f"device auth: {info}"}).encode())
            scope["state"]["device_auth"] = verdict
            sent = False

            async def replay():
                nonlocal sent
                if not sent:
                    sent = True
                    return {"type": "http.request", "body": body, "more_body": False}
                return await receive()
            return await self.app(scope, replay, send)

        if scope["type"] == "http" and path in ("/login", "/logout"):
            return await self._login(scope, receive, send, method, path, query)
        if p.open or path in PUBLIC_EXACT or path.startswith(PUBLIC_PREFIXES):
            return await self.app(scope, receive, send)
        if self._operator(headers, query):
            scope["state"]["operator"] = True
            return await self.app(scope, receive, send)
        ck = (query.get("ck") or [None])[0] or headers.get("x-crew-key")
        m = _CREW_UNIT.match(path)
        if ck and ((m and p.crew_ok(urllib.parse.unquote(m.group(1)), ck)) or
                   (method == "GET" and _CREW_READ.match(path) and p.crew_any(ck, self.units()))):
            scope["state"]["crew"] = True
            return await self.app(scope, receive, send)
        hk = (query.get("hk") or [None])[0]
        hm = _HOSPITAL.match(path)
        if hk and hm and method == "GET" and p.hospital_ok(urllib.parse.unquote(hm.group(1)), hk):
            return await self.app(scope, receive, send)
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 4401})
            return
        if method == "GET" and not path.startswith("/api/") and "text/html" in headers.get("accept", "text/html"):
            nxt = urllib.parse.quote(path + ("?" + scope["query_string"].decode() if scope.get("query_string") else ""))
            return await _send(send, 303, b"", "text/plain", [(b"location", f"/login?next={nxt}".encode())])
        return await _send(send, 401, b'{"detail":"operator login required (see /login)"}')

    def _operator(self, headers, query) -> bool:
        auth = headers.get("authorization", "")
        if auth.lower().startswith("bearer ") and self.policy.token_ok(auth[7:].strip()):
            return True
        return self.policy.session_ok(_cookies(headers.get("cookie", "")).get(COOKIE))

    async def _login(self, scope, receive, send, method, path, query):
        p = self.policy
        secure = b"; Secure" if scope.get("scheme") == "https" else b""
        if path == "/logout":
            return await _send(send, 303, b"", "text/plain", [
                (b"location", b"/login"), (b"set-cookie", f"{COOKIE}=; Max-Age=0; Path=/; HttpOnly; SameSite=Strict".encode() + secure)])
        nxt = (query.get("next") or ["/admin"])[0]
        if method == "POST":
            body, more = b"", True
            while more:
                msg = await receive()
                body += msg.get("body", b"")
                more = msg.get("more_body", False)
            form = urllib.parse.parse_qs(body.decode())
            nxt = (form.get("next") or [nxt])[0]
            if p.token_ok((form.get("token") or [""])[0]):
                if not nxt.startswith("/") or nxt.startswith("//"):
                    nxt = "/admin"          # never redirect off-site
                cookie = f"{COOKIE}={p.session_cookie()}; Max-Age={SESSION_S}; Path=/; HttpOnly; SameSite=Strict".encode() + secure
                return await _send(send, 303, b"", "text/plain", [(b"location", nxt.encode()), (b"set-cookie", cookie)])
            time.sleep(0.4)                  # slow down guessing
            err = '<p class="err" role="alert">That token is not right.</p>'
        else:
            err = '<p>Auth is off (demo mode): no login needed.</p>' if p.open else ""
        html = LOGIN_HTML.replace("__ERR__", err).replace("__NEXT__", _esc(nxt))
        return await _send(send, 200 if method == "GET" else 401, html.encode(), "text/html; charset=utf-8")


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;").replace(">", "&gt;")


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    cmd = argv[0] if argv else "help"
    if cmd == "new-device":
        dev = argv[1]
        key = secrets.token_hex(32)
        keys = json.loads(KEYS_FILE.read_text()) if KEYS_FILE.exists() else {}
        keys[dev] = key
        KEYS_FILE.parent.mkdir(parents=True, exist_ok=True)
        KEYS_FILE.write_text(json.dumps(keys, indent=1))
        print(f"device {dev}: key saved to {KEYS_FILE.relative_to(ROOT)} (git-ignored)")
        print(f'put this in firmware/include/device_config.h:\n#define CS_DEVICE_KEY "{key}"')
    elif cmd == "crew-links":
        from . import fleet
        p = Policy()
        base = argv[1] if len(argv) > 1 else "http://localhost:8000"
        for u in fleet.new_fleet():
            print(f"{u['id']}: {base}/crew/{u['id']}?ck={p.crew_key(u['id'])}")
        if p.open:
            print("note: CS_ADMIN_TOKEN is not set, so crew keys are not checked yet")
        elif not os.environ.get("CS_SESSION_SECRET"):
            print("note: set CS_SESSION_SECRET too, or these links change when the token changes")
    else:
        print("python -m dashboard.security new-device <device_id>   make a device key\n"
              "python -m dashboard.security crew-links [base_url]   print crew page links")


if __name__ == "__main__":
    main()
