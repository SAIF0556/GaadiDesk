"""Append-only audit log; callable inside a transaction (shares the connection)."""

from __future__ import annotations

from datetime import UTC, datetime

from app.db import Database, dumps


def log_audit(db: Database, actor: str, event: str, ref_id: str, payload: dict) -> None:
    db.execute("INSERT INTO audit_log(ts, actor, event, ref_id, payload_json) VALUES(?,?,?,?,?)",
               (datetime.now(UTC).isoformat(), actor, event, ref_id, dumps(payload or {})))
