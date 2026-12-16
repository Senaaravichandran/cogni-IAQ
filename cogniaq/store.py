"""SQLite persistence for readings, decisions and events (data/cogniaq.db)."""

from __future__ import annotations

import os
import sqlite3
import threading
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS readings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts REAL, room_t REAL, seq INTEGER,
  co2 REAL, pm25 REAL, temp REAL, rh REAL, tvoc REAL,
  snn INTEGER, rule INTEGER, fused INTEGER, level INTEGER, engine TEXT, source TEXT
);
CREATE INDEX IF NOT EXISTS ix_readings_ts ON readings(ts);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts REAL, room_t REAL, kind TEXT, level INTEGER, title TEXT, detail TEXT, engine TEXT
);
CREATE INDEX IF NOT EXISTS ix_events_ts ON events(ts);
"""


class Store:
    def __init__(self, path: str):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript(SCHEMA)
        self.lock = threading.Lock()
        self._pending = 0

    def add_reading(self, r: dict):
        with self.lock:
            self.db.execute(
                "INSERT INTO readings (ts, room_t, seq, co2, pm25, temp, rh, tvoc, snn, rule, fused, level, engine, source)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (r["ts"], r.get("room_t"), r.get("seq"), r["co2"], r["pm25"], r["temp"], r["rh"], r["tvoc"],
                 r.get("snn"), r.get("rule"), r.get("fused"), r.get("level"), r.get("engine"), r.get("source")))
            self._pending += 1
            if self._pending >= 20:
                self.db.commit()
                self._pending = 0

    def add_event(self, e: dict):
        with self.lock:
            self.db.execute("INSERT INTO events (ts, room_t, kind, level, title, detail, engine) VALUES (?,?,?,?,?,?,?)",
                            (e["ts"], e.get("room_t"), e["kind"], e.get("level", 0), e["title"], e.get("detail", ""),
                             e.get("engine")))
            self.db.commit()

    def readings(self, since: float | None = None, limit: int = 5000) -> list:
        since = since or (time.time() - 3600)
        with self.lock:
            cur = self.db.execute(
                "SELECT ts, room_t, co2, pm25, temp, rh, tvoc, snn, rule, fused, level, engine, source FROM readings"
                " WHERE ts >= ? ORDER BY ts DESC LIMIT ?", (since, limit))
            rows = cur.fetchall()
        keys = ["ts", "room_t", "co2", "pm25", "temp", "rh", "tvoc", "snn", "rule", "fused", "level", "engine", "source"]
        return [dict(zip(keys, r)) for r in reversed(rows)]

    def events(self, limit: int = 200) -> list:
        with self.lock:
            cur = self.db.execute("SELECT ts, room_t, kind, level, title, detail, engine FROM events"
                                  " ORDER BY ts DESC LIMIT ?", (limit,))
            rows = cur.fetchall()
        keys = ["ts", "room_t", "kind", "level", "title", "detail", "engine"]
        return [dict(zip(keys, r)) for r in rows]

    def stats(self) -> dict:
        with self.lock:
            n = self.db.execute("SELECT COUNT(*) FROM readings").fetchone()[0]
            e = self.db.execute("SELECT COUNT(*) FROM events WHERE kind='alert'").fetchone()[0]
            v = self.db.execute("SELECT COUNT(*) FROM events WHERE kind='verified'").fetchone()[0]
            x = self.db.execute("SELECT COUNT(*) FROM events WHERE kind='escalation'").fetchone()[0]
        return {"readings": n, "alerts": e, "verified": v, "escalations": x}

    def flush(self):
        with self.lock:
            self.db.commit()
