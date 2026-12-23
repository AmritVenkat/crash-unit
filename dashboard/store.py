"""Incidents survive a restart: SQLite, one JSON row per incident, with a retention purge (DPDP Act 2023).

  CS_DB              path of the database (default data/crashguard.db; tests use memory)
  CS_RETENTION_DAYS  closed incidents older than this are deleted (default 30). Open incidents are never purged.

Only the alert-path incidents (devices, SMS) are stored. The digital twin's simulated incidents are not.
"""
from __future__ import annotations

import json
import os
import pathlib
import sqlite3
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "data" / "crashguard.db"
DONE = ("closed", "false_alarm")


class IncidentStore:
    def __init__(self, path: str | pathlib.Path | None = None, retention_days: float | None = None):
        self.path = str(path or os.environ.get("CS_DB") or DEFAULT_DB)
        if self.path != ":memory:":
            pathlib.Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.retention_days = float(retention_days if retention_days is not None
                                    else os.environ.get("CS_RETENTION_DAYS", 30))
        self.lock = threading.Lock()
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL") if self.path != ":memory:" else None
        self.db.execute("""CREATE TABLE IF NOT EXISTS incidents (
            event_id TEXT PRIMARY KEY, status TEXT, updated REAL NOT NULL, body TEXT NOT NULL)""")
        self.db.commit()

    def save(self, inc: dict) -> None:
        body = json.dumps({k: v for k, v in inc.items() if not k.startswith("_")}, default=str)
        with self.lock:
            self.db.execute("INSERT INTO incidents(event_id, status, updated, body) VALUES (?,?,?,?) "
                            "ON CONFLICT(event_id) DO UPDATE SET status=excluded.status, updated=excluded.updated, "
                            "body=excluded.body", (inc["event_id"], inc.get("status"), time.time(), body))
            self.db.commit()

    def load_all(self) -> dict[str, dict]:
        with self.lock:
            rows = self.db.execute("SELECT event_id, body FROM incidents ORDER BY updated").fetchall()
        return {eid: json.loads(body) for eid, body in rows}

    def purge(self, now: float | None = None) -> int:
        """Delete closed incidents past the retention period. Returns how many went."""
        cutoff = (now or time.time()) - self.retention_days * 86400
        with self.lock:
            cur = self.db.execute(f"DELETE FROM incidents WHERE status IN ({','.join('?' * len(DONE))}) AND updated < ?",
                                  (*DONE, cutoff))
            self.db.commit()
        return cur.rowcount

    def clear(self) -> None:
        with self.lock:
            self.db.execute("DELETE FROM incidents")
            self.db.commit()

    def count(self) -> int:
        with self.lock:
            return self.db.execute("SELECT COUNT(*) FROM incidents").fetchone()[0]
