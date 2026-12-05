"""SQLite store for the mock ticketing service (per-prefix sequence counters; first ticket of a prefix is <PFX>-0142)."""

from __future__ import annotations

import json

from mocks.portal.store import SqliteStore, now

SCHEMA = """
CREATE TABLE IF NOT EXISTS tickets(ticket_id TEXT PRIMARY KEY, pod TEXT, module TEXT, title TEXT, summary_masked TEXT, severity TEXT,
  dedupe_key TEXT, entity_refs TEXT, error_code TEXT, evidence TEXT, reporters TEXT, portal_snapshot TEXT, source_incident_ids TEXT,
  status TEXT, created_at TEXT, updated_at TEXT);
CREATE INDEX IF NOT EXISTS ix_t_dedupe ON tickets(dedupe_key, status);
CREATE TABLE IF NOT EXISTS comments(id INTEGER PRIMARY KEY AUTOINCREMENT, ticket_id TEXT, author TEXT, body_masked TEXT, evidence TEXT,
  reporter TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS counters(prefix TEXT PRIMARY KEY, seq INTEGER);
CREATE TABLE IF NOT EXISTS idempotency(key TEXT PRIMARY KEY, path TEXT, status_code INTEGER, response TEXT);
"""
START_SEQ = 141  # first ticket of every prefix is 0142
JSON_COLS = ("entity_refs", "evidence", "reporters", "portal_snapshot", "source_incident_ids")


class TicketStore(SqliteStore):
    schema = SCHEMA

    def next_id(self, prefix: str) -> str:
        """Call inside `with store.tx()` so the read-increment-write is atomic."""
        row = self.one("SELECT seq FROM counters WHERE prefix=?", (prefix,))
        seq = (row["seq"] if row else START_SEQ) + 1
        self.execute("INSERT OR REPLACE INTO counters(prefix, seq) VALUES(?,?)", (prefix, seq))
        return f"{prefix}-{seq:04d}"

    @staticmethod
    def hydrate(row: dict) -> dict:
        out = dict(row)
        for c in JSON_COLS:
            out[c] = json.loads(out[c]) if out.get(c) else ([] if c != "portal_snapshot" else {})
        return out

    def get(self, ticket_id: str) -> dict | None:
        row = self.one("SELECT * FROM tickets WHERE ticket_id=?", (ticket_id.upper(),))
        if row is None:
            return None
        t = self.hydrate(row)
        t["comments"] = self.query("SELECT author, body_masked, evidence, reporter, created_at FROM comments WHERE ticket_id=? ORDER BY id",
                                   (row["ticket_id"],))
        for c in t["comments"]:
            c["evidence"] = json.loads(c["evidence"]) if c["evidence"] else []
        return t

    def insert(self, ticket_id: str, t: dict) -> None:
        ts = now()
        self.execute(
            "INSERT INTO tickets VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (ticket_id, t["pod"], t["module"], t["title"], t["summary_masked"], t.get("severity", "normal"), t["dedupe_key"],
             json.dumps(t.get("entity_refs", [])), t.get("error_code"), json.dumps(t.get("evidence", []), ensure_ascii=False),
             json.dumps(t.get("reporters", [])), json.dumps(t.get("portal_snapshot", {}), ensure_ascii=False, default=str),
             json.dumps(t.get("source_incident_ids", [])), t.get("status", "open"), ts, ts))

    def update_json(self, ticket_id: str, **cols) -> None:
        sets = ", ".join(f"{k}=?" for k in cols)
        vals = [json.dumps(v, ensure_ascii=False, default=str) if k in JSON_COLS else v for k, v in cols.items()]
        self.execute(f"UPDATE tickets SET {sets}, updated_at=? WHERE ticket_id=?", (*vals, now(), ticket_id))
