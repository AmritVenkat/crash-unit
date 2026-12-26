"""Retry queue with SMS fallback and duplicate suppression. firmware/src/cs_comms.cpp mirrors it.

- HTTP is tried first. Retries back off 5, 10, 20, 40 s, then every 60 s.
- After 2 failed HTTP attempts the compact SMS is sent (its own backoff), once it succeeds it
  is not sent again. HTTP keeps retrying so the dashboard gets the full JSON when coverage returns.
- An event_id is accepted only once.
- service() saves the queue BEFORE it sends, so a power cut during a slow send cannot lose an alert. After a restart
  restore() brings back every alert that was not acknowledged, due at once.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass

from .sms import encode_sms

BACKOFF_S = (5.0, 10.0, 20.0, 40.0, 60.0)
HTTP_FAILS_BEFORE_SMS = 2
MAX_HTTP_ATTEMPTS = 1440  # ~24 h at the 60 s cap (firmware: same)


def _backoff(n_fail: int) -> float:
    return BACKOFF_S[min(n_fail - 1, len(BACKOFF_S) - 1)]


@dataclass
class _Item:
    payload: dict
    http_fail: int = 0
    http_due: float = 0.0
    sms_fail: int = 0
    sms_due: float = 0.0
    sms_ok: bool = False
    done: bool = False


class Outbox:
    def __init__(self):
        self._items: list[_Item] = []
        self._seen: set[str] = set()
        self.log: list[str] = []
        self._dirty = False

    def enqueue(self, payload: dict, now: float = 0.0) -> bool:
        eid = payload["event_id"]
        if eid in self._seen:
            self.log.append(f"duplicate {eid} suppressed")
            return False
        self._seen.add(eid)
        self._items.append(_Item(payload, http_due=now, sms_due=now))
        self._dirty = True
        return True

    # ---- persistence (firmware: NVS blob)
    def dump(self) -> str:
        return json.dumps([asdict(i) for i in self._items if not i.done])

    def restore(self, saved: str) -> None:
        for d in json.loads(saved):
            it = _Item(**d)
            it.http_due = it.sms_due = 0.0
            self._items.append(it)
            self._seen.add(it.payload["event_id"])

    def flush(self, save) -> None:
        """Save if anything changed. save(self) -> bool; on failure the queue stays dirty and is saved next time."""
        if self._dirty and save(self):
            self._dirty = False

    def service(self, now: float, send_http, send_sms, save) -> None:
        self.flush(save)
        self.tick(now, send_http, send_sms)
        self.flush(save)

    @property
    def pending(self) -> int:
        return sum(1 for i in self._items if not i.done)

    def tick(self, now: float, send_http, send_sms) -> None:
        for it in self._items:
            if it.done:
                continue
            if now >= it.http_due:
                if send_http(it.payload):
                    it.done = self._dirty = True
                    self.log.append(f"{now:.0f} http ok {it.payload['event_id']}")
                    continue
                it.http_fail += 1
                it.http_due = now + _backoff(it.http_fail)
                if it.http_fail >= MAX_HTTP_ATTEMPTS:
                    it.done = self._dirty = True
                    self.log.append(f"{now:.0f} http gave up {it.payload['event_id']}")
                if it.http_fail == HTTP_FAILS_BEFORE_SMS:
                    it.sms_due = now
            if not it.sms_ok and it.http_fail >= HTTP_FAILS_BEFORE_SMS and now >= it.sms_due:
                if send_sms(encode_sms(it.payload)):
                    it.sms_ok = self._dirty = True
                    self.log.append(f"{now:.0f} sms ok {it.payload['event_id']}")
                else:
                    it.sms_fail += 1
                    it.sms_due = now + _backoff(it.sms_fail)
