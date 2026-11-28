"""
SQLite persistence for AEGIS-Eco
================================
Two tables:
  readings  one row every few seconds (occupancy, temps, device states, watts)
  kv        small key/value store (savings totals, so a restart keeps them)

Uses only the Python standard library. The database file is created next to
app.py (history.db) and is gitignored.
"""

import math
import sqlite3
import threading
from datetime import datetime, timedelta, UTC

SCHEMA = """
CREATE TABLE IF NOT EXISTS readings (
    ts        TEXT NOT NULL,
    occupants INTEGER,
    indoor    REAL,
    outdoor   REAL,
    fan       INTEGER,
    light_1   INTEGER,
    light_2   INTEGER,
    power_w   REAL,
    saved_kwh REAL
);
CREATE INDEX IF NOT EXISTS idx_readings_ts ON readings(ts);
CREATE TABLE IF NOT EXISTS kv (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""

KEEP_DAYS = 30


class Storage:
    def __init__(self, path: str = "history.db"):
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(SCHEMA)
        self._prune()

    def _prune(self):
        cutoff = (datetime.now(UTC) - timedelta(days=KEEP_DAYS)).isoformat()
        with self._lock:
            self._db.execute("DELETE FROM readings WHERE ts < ?", (cutoff,))
            self._db.commit()

    # ---- key/value -----------------------------------------------------
    def kv_get(self, key: str, default=None):
        with self._lock:
            row = self._db.execute("SELECT value FROM kv WHERE key = ?", (key,)).fetchone()
        return row[0] if row else default

    def kv_set_many(self, items: dict):
        with self._lock:
            self._db.executemany(
                "INSERT INTO kv(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                [(k, str(v)) for k, v in items.items()],
            )
            self._db.commit()

    # ---- readings ------------------------------------------------------
    def insert_reading(self, r: dict):
        with self._lock:
            self._db.execute(
                "INSERT INTO readings VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    datetime.now(UTC).isoformat(),
                    r["occupants"], r["indoor"], r["outdoor"],
                    int(r["fan"]), int(r["light_1"]), int(r["light_2"]),
                    r["power_w"], r["saved_kwh"],
                ),
            )
            self._db.commit()

    def history(self, minutes: int = 60, max_points: int = 240):
        """Rows from the last `minutes`, bucketed down to at most max_points."""
        cutoff = (datetime.now(UTC) - timedelta(minutes=minutes)).isoformat()
        with self._lock:
            rows = self._db.execute(
                "SELECT ts, occupants, indoor, outdoor, fan, light_1, light_2, power_w, saved_kwh "
                "FROM readings WHERE ts >= ? ORDER BY ts",
                (cutoff,),
            ).fetchall()

        step = max(1, math.ceil(len(rows) / max_points))
        out = []
        for i in range(0, len(rows), step):
            b = rows[i:i + step]
            out.append({
                "ts": b[-1][0],
                "occupants": max(x[1] for x in b),               # peak in bucket
                "indoor": round(sum(x[2] for x in b) / len(b), 1),
                "outdoor": round(sum(x[3] for x in b) / len(b), 1),
                "fan": max(x[4] for x in b),
                "power_w": round(sum(x[7] for x in b) / len(b), 1),  # average watts
                "saved_kwh": b[-1][8],
            })
        return out