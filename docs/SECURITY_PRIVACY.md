# Security and privacy

What protects the dashboard, what it stores, and how that maps to India's Digital Personal Data
Protection Act 2023 (DPDP Act). This describes the demo build. It is not a legal opinion.

## Who can call what

| Caller | Routes | How they prove it |
|---|---|---|
| Crash units | `POST /api/incidents`, `/api/sms`, `/api/telemetry` | HMAC-SHA256 signature per device (`X-CG-Device`, `X-CG-Ts`, `X-CG-Sig`) |
| Operators | everything else under `/api`, control-room pages | `/login` cookie (HttpOnly, SameSite=Strict, 12 h) or `Authorization: Bearer` |
| Ambulance crews | `/crew/<id>` and the calls that page makes | crew key in the link, bound to one unit |
| Relatives | `/track/<event>` | per-incident token in the link from their alert |
| Anyone | `/static`, `/api/hospitals`, `/api/meta`, `/login` | none |

Settings (environment variables):

| Variable | Default | Meaning |
|---|---|---|
| `CS_ADMIN_TOKEN` | unset | operator token. Unset means the control room is open (demo mode); the terminal and `/api/meta` say so |
| `CS_SESSION_SECRET` | from the token | signs operator cookies and crew keys. Set it so crew links survive a token change |
| `CS_DEVICE_AUTH` | `warn` | `off`, `warn` (accept unsigned, mark them, refuse wrong signatures) or `enforce` |
| `CS_DEVICE_KEYS` | unset | `CU-0001:hex,CU-0002:hex`; or `data/device_keys.json` (git-ignored) |
| `CS_NTFY_DETAIL` | `minimal` | `full` only for a self-hosted ntfy with access control (`CS_NTFY_TOKEN`) |
| `CS_DB` | `data/crashguard.db` | SQLite file for alert-path incidents (git-ignored) |
| `CS_RETENTION_DAYS` | `30` | closed incidents older than this are deleted at start-up |

Set up a device:

```
python -m dashboard.security new-device CU-0001     # prints the key for device_config.h
python -m dashboard.security crew-links http://<laptop-ip>:8000
```

The firmware signs with `CS_DEVICE_KEY` (starter build, Wi-Fi). Timestamps use NTP time when the board
has it, otherwise uptime; with a real clock the dashboard refuses anything older than 5 minutes, and every
signature is accepted once. The 4G build does not sign yet: the modem's HTTP stack is a separate task.
SMS cannot carry a signature; the CS1 text has a CRC16 against corruption, not against forgery.

## What is stored

| Data | Where | Personal? | Kept |
|---|---|---|---|
| Alert incidents: device id, time, location, severity, timeline | SQLite `data/crashguard.db` | yes (location of a person) | closed: 30 days; open: until closed |
| Emergency contact: name, phone, relation, ntfy topic, blood group, allergies | `data/ice_profiles.json` | yes, includes health data | until removed |
| Ambulance crew phone positions | memory only | yes | until restart |
| Digital twin incidents | memory only | no (simulated) | until restart |
| Road recordings from `/record` | `data/recordings/` | no personal fields | until deleted |

## DPDP Act 2023 checklist

| Principle | What the build does | Still to do for a real deployment |
|---|---|---|
| Consent (s.6) | ICE profile saves only with `consent: true`; time of consent recorded | consent text in the user's language; consent from the rider for their own location data |
| Purpose limitation | location and contact used only to dispatch and to inform the listed contact | written notice to riders (s.5) |
| Data minimisation | pushes carry no name, vehicle or place, only a token link; relatives' page shows no medical data | review the eCall MSD fields sent to hospitals |
| Storage limitation (s.8(7)) | closed incidents purged after `CS_RETENTION_DAYS` | retention period agreed with the control room |
| Security safeguards (s.8(5)) | signed devices, operator login, HttpOnly cookies, crew links bound to one unit, no secrets in git | HTTPS (put the app behind a TLS proxy), key rotation, audit log export |
| Erasure (s.12) | `DELETE /api/ice/<vehicle>` removes a profile at once | erasure request flow for riders' incident history |
| Breach notice (s.8(6)) | none | process to tell the Data Protection Board and the people affected |
| Emergency exception (s.7(d), (f)) | processing to respond to a medical emergency is a legitimate use without consent | document the reliance on it |
