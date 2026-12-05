"""SQLite store for the mock Fleet Portal (its own database, separate from the agent's)."""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS vehicles(reg_canonical TEXT PRIMARY KEY, reg_display TEXT, state TEXT, rto INTEGER, series TEXT, num INTEGER, kind TEXT,
  status TEXT, chassis_last6 TEXT, make_model TEXT, hub TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS drivers(dp_id TEXT PRIMARY KEY, name TEXT, name_deva TEXT, phone_masked TEXT, hub TEXT, status TEXT,
  inactive_since TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS assignments(id INTEGER PRIMARY KEY AUTOINCREMENT, vehicle_reg TEXT, dp_id TEXT, active INTEGER, started_at TEXT, ended_at TEXT);
CREATE INDEX IF NOT EXISTS ix_asg_vehicle ON assignments(vehicle_reg, active);
CREATE INDEX IF NOT EXISTS ix_asg_driver ON assignments(dp_id, active);
CREATE TABLE IF NOT EXISTS work_orders(wo_id TEXT PRIMARY KEY, vehicle_reg TEXT, status TEXT, opened_at TEXT, description TEXT, estimate INTEGER,
  invoice_amount INTEGER, invoice_status TEXT, approved_by TEXT);
CREATE TABLE IF NOT EXISTS onboarding(dp_id TEXT PRIMARY KEY, stage TEXT, otp_attempts_24h INTEGER, last_otp_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS documents(id INTEGER PRIMARY KEY AUTOINCREMENT, owner_type TEXT, owner_id TEXT, doc_type TEXT, status TEXT,
  expiry_date TEXT, uploaded_at TEXT);
CREATE INDEX IF NOT EXISTS ix_doc_owner ON documents(owner_type, owner_id);
CREATE TABLE IF NOT EXISTS error_codes(code TEXT PRIMARY KEY, title TEXT, module TEXT, kind_hint TEXT, sop TEXT, portal_check TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, actor TEXT, action TEXT, target TEXT, payload TEXT, idempotency_key TEXT);
CREATE TABLE IF NOT EXISTS idempotency(key TEXT PRIMARY KEY, path TEXT, status_code INTEGER, response TEXT);
"""
TABLES = ["vehicles", "drivers", "assignments", "work_orders", "onboarding", "documents", "error_codes", "audit", "idempotency"]


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class SqliteStore:
    """One connection guarded by an RLock (FastAPI runs sync handlers in a thread pool)."""

    schema = SCHEMA

    def __init__(self, path: str = ":memory:"):
        self.path = path
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(self.schema)

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, tuple(params)).fetchall()]

    def one(self, sql: str, params: Iterable[Any] = ()) -> dict | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def execute(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            return self._conn.execute(sql, tuple(params))

    def executemany(self, sql: str, rows: Iterable[Iterable[Any]]) -> None:
        with self._lock:
            self._conn.executemany(sql, [tuple(r) for r in rows])

    def tx(self):
        return _Tx(self)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ---- idempotency shared by both mock services
    def replay(self, key: str, path: str) -> tuple[int, dict] | None:
        row = self.one("SELECT path, status_code, response FROM idempotency WHERE key=?", (key,))
        if row is None:
            return None
        if row["path"] != path:
            return 409, {"detail": {"code": "IDEMPOTENCY_KEY_REUSED", "message": f"key already used for {row['path']}"}}
        return row["status_code"], json.loads(row["response"])

    def remember(self, key: str, path: str, status_code: int, response: dict) -> None:
        self.execute("INSERT OR REPLACE INTO idempotency(key, path, status_code, response) VALUES(?,?,?,?)",
                     (key, path, status_code, json.dumps(response, ensure_ascii=False, default=str)))


class _Tx:
    def __init__(self, store: SqliteStore):
        self.s = store

    def __enter__(self):
        self.s._lock.acquire()
        self.s._conn.execute("BEGIN IMMEDIATE")
        return self.s

    def __exit__(self, exc_type, exc, tb):
        try:
            self.s._conn.execute("ROLLBACK" if exc_type else "COMMIT")
        finally:
            self.s._lock.release()
        return False


class PortalStore(SqliteStore):
    def count(self, table: str) -> int:
        assert table in TABLES
        return self.query(f"SELECT COUNT(*) AS n FROM {table}")[0]["n"]

    def load(self, dataset: dict) -> None:
        """Replace the contents with a seed dataset (see mocks/data/seed.py)."""
        with self.tx():
            for t in TABLES:
                self.execute(f"DELETE FROM {t}")
            self.execute("DELETE FROM sqlite_sequence")
            v = dataset["vehicles"]
            self.executemany("INSERT INTO vehicles VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                             [(r["reg_canonical"], r["reg_display"], r["state"], r["rto"], r["series"], r["num"], r["kind"], r["status"],
                               r["chassis_last6"], r["make_model"], r["hub"], r["created_at"]) for r in v])
            self.executemany("INSERT INTO drivers VALUES(?,?,?,?,?,?,?,?)",
                             [(r["dp_id"], r["name"], r["name_deva"], r["phone_masked"], r["hub"], r["status"], r["inactive_since"], r["created_at"])
                              for r in dataset["drivers"]])
            self.executemany("INSERT INTO assignments(vehicle_reg, dp_id, active, started_at, ended_at) VALUES(?,?,?,?,?)",
                             [(r["vehicle_reg"], r["dp_id"], r["active"], r["started_at"], r["ended_at"]) for r in dataset["assignments"]])
            self.executemany("INSERT INTO work_orders VALUES(?,?,?,?,?,?,?,?,?)",
                             [(r["wo_id"], r["vehicle_reg"], r["status"], r["opened_at"], r["description"], r["estimate"], r["invoice_amount"],
                               r["invoice_status"], r["approved_by"]) for r in dataset["work_orders"]])
            self.executemany("INSERT INTO onboarding VALUES(?,?,?,?,?)",
                             [(r["dp_id"], r["stage"], r["otp_attempts_24h"], r["last_otp_at"], r["updated_at"]) for r in dataset["onboarding"]])
            self.executemany("INSERT INTO documents(owner_type, owner_id, doc_type, status, expiry_date, uploaded_at) VALUES(?,?,?,?,?,?)",
                             [(r["owner_type"], r["owner_id"], r["doc_type"], r["status"], r["expiry_date"], r["uploaded_at"])
                              for r in dataset["documents"]])
            self.executemany("INSERT INTO error_codes VALUES(?,?,?,?,?,?,?)",
                             [(r["code"], r["title"], r["module"], r["kind_hint"], r.get("sop"), r.get("portal_check"), r.get("note"))
                              for r in dataset["error_codes"]])

    def audit(self, actor: str, action: str, target: str, payload: dict, key: str | None) -> None:
        self.execute("INSERT INTO audit(ts, actor, action, target, payload, idempotency_key) VALUES(?,?,?,?,?,?)",
                     (now(), actor, action, target, json.dumps(payload, ensure_ascii=False, default=str), key))
