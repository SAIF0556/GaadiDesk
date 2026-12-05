"""SQLite (WAL) wrapper. One shared connection guarded by a re-entrant lock; no ORM."""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any
from collections.abc import Iterable

SCHEMA = Path(__file__).with_name("schema.sql")


class Database:
    def __init__(self, path: str):
        self.path = path
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(SCHEMA.read_text())

    def execute(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            return self._conn.execute(sql, tuple(params))

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, tuple(params)).fetchall()]

    def one(self, sql: str, params: Iterable[Any] = ()) -> dict[str, Any] | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def transaction(self):
        """Use as `with db.transaction(): ...` for atomic multi-statement work (BEGIN IMMEDIATE)."""
        return _Tx(self)

    def close(self) -> None:
        with self._lock:
            self._conn.close()


class _Tx:
    def __init__(self, db: Database):
        self.db = db

    def __enter__(self):
        self.db._lock.acquire()
        self.db._conn.execute("BEGIN IMMEDIATE")
        return self.db

    def __exit__(self, exc_type, exc, tb):
        try:
            self.db._conn.execute("ROLLBACK" if exc_type else "COMMIT")
        finally:
            self.db._lock.release()
        return False


def dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)


def open_db(path: str | None = None) -> Database:
    from .settings import get_settings

    return Database(path or get_settings().db_path)
