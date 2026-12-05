"""ConversationService: dedupe, persistence, threading, burst buffering, clarification wait state, outbox.

Everything here is deterministic and offline-testable (inject `clock` and a FakeAdapter). See
docs/conversation_api.md for the method list.

Rulings (spec gaps):
- Thread rule 3 (entity match) only joins the SAME sender's incident. A different sender reporting the same plate
  gets a NEW incident with possible_duplicate_of set, so that distinct reporters stay countable (R09/R15).
- A reply quoting any message that belongs to another incident also yields a new incident with
  possible_duplicate_of = that incident and resume_info()["kind"] == "quote" (D8: "same issue", quoting #1).
- Burst quiet window is measured on ARRIVAL time (service clock), not message timestamps.
"""

from __future__ import annotations

import hashlib
import json
import logging
import mimetypes
import re
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from collections.abc import Callable
from zoneinfo import ZoneInfo

from pydantic import BaseModel

from app.contracts.schemas import ChatRef, InboundEvent, InboundMessage, MediaAsset, MsgType, StatusEvent
from app.db import Database, dumps
from app.matching.plate_regex import find_dp_ids, find_plates
from app.settings import Settings, get_settings

log = logging.getLogger("gaadidesk.conversation")

OPEN_BUFFERING = "BUFFERING"
MEDIA_PURGE_DAYS = 30  # default; the effective value is Settings.media_retention_days
EXT = {"image/jpeg": ".jpg", "image/jpg": ".jpg", "image/png": ".png", "image/webp": ".webp", "application/pdf": ".pdf",
       "audio/ogg": ".ogg", "audio/opus": ".opus", "audio/mpeg": ".mp3", "audio/mp4": ".m4a", "audio/wav": ".wav",
       "audio/x-wav": ".wav", "audio/aac": ".aac", "video/mp4": ".mp4"}


class SendFailed(RuntimeError):
    """The outbound reply could not be delivered after retries; the outbox row is marked reply_failed."""


def _mask(text: str) -> str:
    try:
        from app.ingest.redact import mask  # WP2, optional at import time

        return mask(text)
    except Exception:
        text = re.sub(r"(?<!\d)(?:\+?91[\-\s]?|0)?([6-9]\d{3})\d{4}(\d{2})(?!\d)", r"+91 \1XXXX\2", text)
        return re.sub(r"(?<!\d)[2-9]\d{3}\s?\d{4}(\s?\d{4})(?!\d)", lambda m: "XXXX XXXX " + m.group(0)[-4:], text)


def _default(o: Any):
    if isinstance(o, BaseModel):
        return o.model_dump(mode="json")
    if isinstance(o, datetime):
        return o.isoformat()
    if hasattr(o, "value"):
        return o.value
    return str(o)


class ConversationService:
    def __init__(self, db: Database, adapter, settings: Settings | None = None, clock: Callable[[], datetime] | None = None,
                 send_tries: int = 2, send_retry_sleep: float = 0.3):
        self.db, self.adapter = db, adapter
        self.s = settings or get_settings()
        self.tz = ZoneInfo(self.s.tz)
        self._clock = clock or (lambda: datetime.now(self.tz))
        self.send_tries, self.send_retry_sleep = send_tries, send_retry_sleep
        Path(self.s.media_dir).mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ small helpers
    def now(self) -> datetime:
        return self._clock()

    @staticmethod
    def _p(s: str | None) -> datetime | None:
        return datetime.fromisoformat(s) if s else None

    def _audit(self, event: str, ref_id: str, payload: dict, actor: str = "conversation") -> None:
        self.db.execute("INSERT INTO audit_log (ts, actor, event, ref_id, payload_json) VALUES (?,?,?,?,?)",
                        (self.now().isoformat(), actor, event, ref_id, dumps(payload)))

    def dead_letter(self, raw: bytes | str, error: str) -> None:
        text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
        self._audit("dead_letter", hashlib.sha1(text.encode()).hexdigest()[:12], {"error": error, "raw": text[:4000]}, "webhook")

    def _new_incident_id(self, now: datetime) -> str:
        prefix = f"I-{now:%Y%m%d}-"
        row = self.db.one("SELECT COUNT(*) AS n FROM incidents WHERE incident_id LIKE ?", (prefix + "%",))
        return f"{prefix}{(row['n'] if row else 0) + 1:04d}"

    # ------------------------------------------------------------------ ingest
    def ingest(self, events: list[InboundEvent]) -> list[str]:
        """Dedupe, persist, thread and burst-buffer. Returns the incident ids touched (in order, unique)."""
        touched: list[str] = []
        for ev in events:
            try:
                iid = self._ingest_one(ev)
            except Exception as exc:
                log.exception("ingest event failed")
                self.dead_letter(ev.model_dump_json(), f"ingest_one: {exc!r}")
                continue
            if iid and iid not in touched:
                touched.append(iid)
        return touched

    def _ingest_one(self, ev: InboundEvent) -> str | None:
        if isinstance(ev, StatusEvent):
            self.db.execute("INSERT OR IGNORE INTO processed_statuses (status_id, status) VALUES (?,?)", (ev.status_id, ev.status))
            return None
        m: InboundMessage = ev
        if m.sender_role == "bot":
            return None
        if self.db.one("SELECT 1 FROM processed_webhooks WHERE wamid=?", (m.wamid,)):
            self._audit("R00_DUPLICATE", m.wamid, {"explanation": f"Duplicate delivery of {m.wamid}; ignored."})
            return None
        if m.media and m.media.provider_media_id:  # network I/O before taking the DB lock
            self._store_media(m)
        with self.db.transaction():
            cur = self.db.execute("INSERT OR IGNORE INTO processed_webhooks (wamid, received_at) VALUES (?,?)",
                                  (m.wamid, self.now().isoformat()))
            if cur.rowcount == 0:
                return None
            if m.type == MsgType.reaction:
                self._insert_message(m, None)
                return None
            if m.type == MsgType.edit:
                return self._apply_edit(m)
            incident_id = self._resolve_incident(m)
            self._insert_message(m, incident_id)
        return incident_id

    def _store_media(self, m: InboundMessage) -> None:
        a = m.media
        assert a is not None
        try:
            data, mime = self.adapter.download_media(a.provider_media_id, (m.raw or {}).get("media_url"))
        except Exception as exc:
            log.warning("media download failed for %s: %s", a.provider_media_id, exc)
            a.derive_status = "failed"
            self._audit("media_download_failed", m.wamid, {"error": repr(exc)})
            return
        mime = (mime or a.mime_type or "").split(";")[0].strip() or "application/octet-stream"
        ext = EXT.get(mime) or mimetypes.guess_extension(mime) or ".bin"
        path = Path(self.s.media_dir) / f"{a.asset_id}{ext}"
        path.write_bytes(data)
        a.local_path, a.size_bytes, a.sha256 = str(path), len(data), hashlib.sha256(data).hexdigest()
        if not a.mime_type or a.mime_type == "application/octet-stream":
            a.mime_type = mime

    def _insert_message(self, m: InboundMessage, incident_id: str | None) -> None:
        if m.media:
            a = m.media
            purge = (self.now() + timedelta(days=self.s.media_retention_days)).isoformat()
            self.db.execute(
                "INSERT OR REPLACE INTO media_assets (asset_id, wamid, provider_media_id, mime_type, sha256, filename, is_voice,"
                " local_path, size_bytes, derived_text, derived_by, derive_status, purge_after) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (a.asset_id, m.wamid, a.provider_media_id, a.mime_type, a.sha256, a.filename, int(a.is_voice), a.local_path,
                 a.size_bytes, a.derived_text, a.derived_by, a.derive_status, purge))
        masked = _mask(m.text or "")
        self.db.execute(
            "INSERT OR REPLACE INTO messages (wamid, incident_id, chat_id, chat_type, sender_id, sender_name, sender_role, ts,"
            " type, text_raw, text_masked, reply_to_wamid, media_asset_id, raw_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (m.wamid, incident_id, m.chat_id, m.chat_type, m.sender_id, m.sender_name, m.sender_role, m.ts.isoformat(),
             m.type.value, m.text, masked, m.reply_to_wamid, m.media.asset_id if m.media else None, m.model_dump_json()))

    # ------------------------------------------------------------------ edits
    def _apply_edit(self, m: InboundMessage) -> str | None:
        orig = self.db.one("SELECT * FROM messages WHERE wamid=?", (m.edit_of_wamid,)) if m.edit_of_wamid else None
        if not orig or not orig["incident_id"]:
            self._insert_message(m, None)
            return None
        inc = self.db.one("SELECT status FROM incidents WHERE incident_id=?", (orig["incident_id"],))
        if inc and inc["status"] == OPEN_BUFFERING:
            old = InboundMessage.model_validate_json(orig["raw_json"])
            old.text = m.text
            self.db.execute("UPDATE messages SET text_raw=?, text_masked=?, raw_json=? WHERE wamid=?",
                            (m.text, _mask(m.text or ""), old.model_dump_json(), orig["wamid"]))
            self._insert_message(m, None)
        else:
            self._insert_message(m, orig["incident_id"])  # appended as a note (type 'edit')
        return orig["incident_id"]

    # ------------------------------------------------------------------ threading
    def _entities_of(self, incident: dict) -> set[str]:
        ents: set[str] = set()
        try:
            for e in json.loads(incident.get("entities_json") or "[]"):
                v = e.get("normalised") or e.get("raw") if isinstance(e, dict) else str(e)
                if v:
                    ents.add(str(v).upper())
        except (ValueError, AttributeError):
            pass
        for r in self.db.query("SELECT text_raw FROM messages WHERE incident_id=?", (incident["incident_id"],)):
            ents.update(c for _, c in find_plates(r["text_raw"] or ""))
            ents.update(c for _, c in find_dp_ids(r["text_raw"] or ""))
        return ents

    def _burst(self, incident_id: str, now: datetime, restart: bool = False) -> str:
        key = self.db.one("SELECT output_json FROM state_outputs WHERE incident_id=? AND state='__burst__'", (incident_id,))
        start = now if (restart or not key) else self._p(json.loads(key["output_json"])["start"])
        if restart or not key:
            self._put_output(incident_id, "__burst__", {"start": now.isoformat()})
        flush = min(now + timedelta(seconds=self.s.burst_quiet_s), start + timedelta(seconds=self.s.burst_max_wait_s))
        return flush.isoformat()

    def _put_output(self, incident_id: str, state: str, obj: Any) -> None:
        self.db.execute("INSERT OR REPLACE INTO state_outputs (incident_id, state, output_json, created_at) VALUES (?,?,?,?)",
                        (incident_id, state, json.dumps(obj, ensure_ascii=False, default=_default), self.now().isoformat()))

    def _touch(self, incident_id: str, now: datetime, *, restart_burst: bool = False, state: str | None = None) -> None:
        flush = self._burst(incident_id, now, restart_burst)
        self.db.execute("UPDATE incidents SET status='BUFFERING', flush_at=?, updated_at=?, ttl_at=NULL,"
                        " state=COALESCE(?, state) WHERE incident_id=?", (flush, now.isoformat(), state, incident_id))

    def _resume(self, inc: dict, now: datetime) -> str:
        self._put_output(inc["incident_id"], "__thread__", {
            "kind": "resume", "slot": inc["expected_slot"], "question_wamid": inc["question_wamid"],
            "entities": json.loads(inc["entities_json"] or "[]")})
        self._touch(inc["incident_id"], now, restart_burst=True, state="RESUMED")
        return inc["incident_id"]

    def _incident_of_wamid(self, wamid: str | None) -> str | None:
        if not wamid:
            return None
        row = self.db.one("SELECT incident_id FROM messages WHERE wamid=?", (wamid,))
        if row and row["incident_id"]:
            return row["incident_id"]
        row = self.db.one("SELECT incident_id FROM outbound_messages WHERE wamid=?", (wamid,))
        return row["incident_id"] if row else None

    def incident_of_wamid(self, wamid: str | None) -> str | None:
        """Incident that owns an inbound message or one of our replies (used to resolve 'quote the held notice')."""
        return self._incident_of_wamid(wamid)

    def _resolve_incident(self, m: InboundMessage) -> str:
        now = self.now()
        quoted_incident = self._incident_of_wamid(m.reply_to_wamid)
        # 1. quotes a bot question -> resume that incident
        if m.reply_to_wamid:
            inc = self.db.one("SELECT * FROM incidents WHERE question_wamid=? AND status='AWAITING'", (m.reply_to_wamid,))
            if inc:
                return self._resume(inc, now)
        # 2. same sender has an AWAITING incident in this chat within the clarification TTL
        rows = self.db.query("SELECT * FROM incidents WHERE chat_id=? AND sender_id=? AND status='AWAITING' ORDER BY updated_at DESC",
                             (m.chat_id, m.sender_id))
        for inc in rows:
            ttl = self._p(inc["ttl_at"])
            if (ttl is None or ttl > now) and (not quoted_incident or quoted_incident == inc["incident_id"]):
                return self._resume(inc, now)
        # 3. a plate / DP id in the message matches this sender's open incident (<= 24 h)
        found = {c for _, c in find_plates(self._text_of(m))} | {c for _, c in find_dp_ids(self._text_of(m))}
        if found:
            for inc in self.db.query("SELECT * FROM incidents WHERE chat_id=? AND sender_id=? AND status IN ('BUFFERING','AWAITING')"
                                     " ORDER BY updated_at DESC", (m.chat_id, m.sender_id)):
                if now - self._p(inc["updated_at"]) <= timedelta(hours=24) and found & self._entities_of(inc):
                    return self._resume(inc, now) if inc["status"] == "AWAITING" else self._join(inc, now)
        # 4. sender has a BUFFERING incident in this chat -> join
        inc = self.db.one("SELECT * FROM incidents WHERE chat_id=? AND sender_id=? AND status='BUFFERING' ORDER BY updated_at DESC"
                          " LIMIT 1", (m.chat_id, m.sender_id))
        if inc and not (quoted_incident and quoted_incident != inc["incident_id"]):
            return self._join(inc, now)
        # 5. new incident
        return self._new_incident(m, now, quoted_incident)

    @staticmethod
    def _text_of(m: InboundMessage) -> str:
        return " ".join(x for x in (m.text, m.media.caption if m.media else None) if x)

    def _join(self, inc: dict, now: datetime) -> str:
        self._touch(inc["incident_id"], now)
        return inc["incident_id"]

    def _new_incident(self, m: InboundMessage, now: datetime, quoted_incident: str | None) -> str:
        iid = self._new_incident_id(now)
        dup_of, thread = quoted_incident, None
        if quoted_incident:
            q = self.db.one("SELECT entities_json FROM incidents WHERE incident_id=?", (quoted_incident,))
            ents = json.loads((q or {}).get("entities_json") or "[]")
            if not ents:
                ents = sorted(self._entities_of({"incident_id": quoted_incident, "entities_json": None}))
            thread = {"kind": "quote", "quoted_incident_id": quoted_incident, "entities": ents}
        elif m.media is not None:  # late evidence: media shortly after this sender's last closed incident
            last = self.db.one("SELECT incident_id, updated_at FROM incidents WHERE chat_id=? AND sender_id=? AND status='CLOSED'"
                               " ORDER BY updated_at DESC LIMIT 1", (m.chat_id, m.sender_id))
            if last and now - self._p(last["updated_at"]) <= timedelta(minutes=10):
                dup_of = last["incident_id"]
                thread = {"kind": "late_evidence", "quoted_incident_id": dup_of, "entities": []}
        self.db.execute("INSERT INTO incidents (incident_id, chat_id, sender_id, status, state, expected_slot, question_wamid,"
                        " first_wamid, flush_at, entities_json, language, attempts, possible_duplicate_of, created_at, updated_at,"
                        " ttl_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (iid, m.chat_id, m.sender_id, "BUFFERING", "RECEIVED", None, None, m.wamid, None, "[]", None, 0, dup_of,
                         now.isoformat(), now.isoformat(), None))
        if thread:
            self._put_output(iid, "__thread__", thread)
        self.db.execute("UPDATE incidents SET flush_at=? WHERE incident_id=?", (self._burst(iid, now, True), iid))
        return iid

    # ------------------------------------------------------------------ worker-facing API
    def expire_stale(self, now: datetime | None = None) -> list[str]:
        now = now or self.now()
        out = []
        for inc in self.db.query("SELECT incident_id, ttl_at FROM incidents WHERE status='AWAITING' AND ttl_at IS NOT NULL"):
            if self._p(inc["ttl_at"]) <= now:
                self.db.execute("UPDATE incidents SET status='EXPIRED', updated_at=? WHERE incident_id=?",
                                (now.isoformat(), inc["incident_id"]))
                out.append(inc["incident_id"])
        return out

    def due_incidents(self, now: datetime | None = None) -> list[str]:
        """BUFFERING incidents whose quiet window (or 90 s cap) has elapsed. Also expires stale AWAITING ones."""
        now = now or self.now()
        self.expire_stale(now)
        rows = self.db.query("SELECT incident_id, flush_at FROM incidents WHERE status='BUFFERING' ORDER BY flush_at")
        return [r["incident_id"] for r in rows if r["flush_at"] and self._p(r["flush_at"]) <= now]

    def recover_stuck(self, older_than_s: float = 180, now: datetime | None = None) -> list[str]:
        """Crash recovery: PROCESSING incidents untouched for a while go back to BUFFERING (state outputs are kept)."""
        now = now or self.now()
        out = []
        for r in self.db.query("SELECT incident_id, updated_at FROM incidents WHERE status='PROCESSING'"):
            if (now - self._p(r["updated_at"])).total_seconds() > older_than_s:
                self.db.execute("UPDATE incidents SET status='BUFFERING', flush_at=?, updated_at=? WHERE incident_id=?",
                                (now.isoformat(), now.isoformat(), r["incident_id"]))
                out.append(r["incident_id"])
        return out

    def claim(self, incident_id: str) -> bool:
        cur = self.db.execute("UPDATE incidents SET status='PROCESSING', updated_at=? WHERE incident_id=? AND status='BUFFERING'",
                              (self.now().isoformat(), incident_id))
        return cur.rowcount == 1

    def incident(self, incident_id: str) -> dict:
        row = self.db.one("SELECT * FROM incidents WHERE incident_id=?", (incident_id,))
        if not row:
            raise KeyError(incident_id)
        msgs = self.db.query("SELECT wamid, sender_name, text_masked, type FROM messages WHERE incident_id=? ORDER BY ts, rowid",
                             (incident_id,))
        row["message_ids"] = [x["wamid"] for x in msgs]
        row["sender_name"] = next((x["sender_name"] for x in msgs if x["sender_name"]), None)
        row["first_text_masked"] = next((x["text_masked"] for x in msgs if x["text_masked"]), "")
        row["entities"] = json.loads(row.get("entities_json") or "[]")
        return row

    def list_incidents(self, status: str | None = None, limit: int = 50) -> list[dict]:
        sql, params = "SELECT incident_id FROM incidents", []
        if status:
            sql += " WHERE status=?"
            params.append(status)
        rows = self.db.query(sql + " ORDER BY created_at DESC LIMIT ?", (*params, limit))
        return [self.incident(r["incident_id"]) for r in rows]

    def messages(self, incident_id: str) -> list[InboundMessage]:
        """All messages of the incident sorted by WhatsApp timestamp, then arrival. Media assets are refreshed from
        media_assets (so derived_text saved with save_media shows up)."""
        rows = self.db.query("SELECT raw_json, media_asset_id, rowid AS rid FROM messages WHERE incident_id=?", (incident_id,))
        out: list[tuple[datetime, int, InboundMessage]] = []
        for r in rows:
            msg = InboundMessage.model_validate_json(r["raw_json"])
            if r["media_asset_id"]:
                a = self.db.one("SELECT * FROM media_assets WHERE asset_id=?", (r["media_asset_id"],))
                if a and msg.media:
                    msg.media = msg.media.model_copy(update={
                        "local_path": a["local_path"], "size_bytes": a["size_bytes"], "sha256": a["sha256"],
                        "derived_text": a["derived_text"], "derived_by": a["derived_by"], "derive_status": a["derive_status"]})
            out.append((msg.ts, r["rid"], msg))
        out.sort(key=lambda t: (t[0], t[1]))
        return [t[2] for t in out]

    def load_media(self, asset: MediaAsset) -> bytes:
        if not asset.local_path:
            raise FileNotFoundError(f"media {asset.asset_id} was not downloaded")
        return Path(asset.local_path).read_bytes()

    def save_media(self, asset: MediaAsset) -> None:
        """Persist derived_text / derived_by / derive_status written by the ingest step."""
        self.db.execute("UPDATE media_assets SET derived_text=?, derived_by=?, derive_status=? WHERE asset_id=?",
                        (asset.derived_text, asset.derived_by, asset.derive_status, asset.asset_id))

    def save_output(self, incident_id: str, state: str, obj: Any) -> None:
        self._put_output(incident_id, state, obj)

    def load_output(self, incident_id: str, state: str) -> Any | None:
        row = self.db.one("SELECT output_json FROM state_outputs WHERE incident_id=? AND state=?", (incident_id, state))
        return json.loads(row["output_json"]) if row else None

    def set_state(self, incident_id: str, state: str) -> None:
        self.db.execute("UPDATE incidents SET state=?, updated_at=? WHERE incident_id=?", (state, self.now().isoformat(), incident_id))

    def set_language(self, incident_id: str, language: str) -> None:
        self.db.execute("UPDATE incidents SET language=? WHERE incident_id=?", (getattr(language, "value", language), incident_id))

    def set_entities(self, incident_id: str, entities: list) -> None:
        self.db.execute("UPDATE incidents SET entities_json=? WHERE incident_id=?",
                        (json.dumps(entities, ensure_ascii=False, default=_default), incident_id))

    def mark_awaiting(self, incident_id: str, slot: str, question_wamid: str | None) -> None:
        now = self.now()
        self.db.execute("UPDATE incidents SET status='AWAITING', expected_slot=?, question_wamid=?, ttl_at=?, state='AWAITING',"
                        " updated_at=? WHERE incident_id=?",
                        (slot, question_wamid, (now + timedelta(minutes=self.s.clarify_ttl_min)).isoformat(), now.isoformat(),
                         incident_id))

    def mark_held(self, incident_id: str) -> None:
        self.db.execute("UPDATE incidents SET status='HELD', state='HELD', updated_at=?, ttl_at=NULL WHERE incident_id=?",
                        (self.now().isoformat(), incident_id))

    def close(self, incident_id: str) -> None:
        now = self.now()
        self.db.execute("UPDATE incidents SET status='CLOSED', state='CLOSED', updated_at=?, ttl_at=NULL WHERE incident_id=?",
                        (now.isoformat(), incident_id))
        purge = (now + timedelta(days=self.s.media_retention_days)).isoformat()
        self.db.execute("UPDATE media_assets SET purge_after=? WHERE wamid IN (SELECT wamid FROM messages WHERE incident_id=?)",
                        (purge, incident_id))

    def bump_attempts(self, incident_id: str) -> int:
        self.db.execute("UPDATE incidents SET attempts=attempts+1 WHERE incident_id=?", (incident_id,))
        return int(self.db.one("SELECT attempts FROM incidents WHERE incident_id=?", (incident_id,))["attempts"])

    def resume_info(self, incident_id: str) -> dict | None:
        """{"kind": "resume"|"quote"|"late_evidence", "slot", "question_wamid", "quoted_incident_id", "entities"} or None.
        `entities` are the entity dicts the earlier incident stored with set_entities (or plates found in its text)."""
        return self.load_output(incident_id, "__thread__")

    # ------------------------------------------------------------------ outbox
    def _chat_ref(self, incident_id: str) -> ChatRef:
        inc = self.db.one("SELECT chat_id FROM incidents WHERE incident_id=?", (incident_id,))
        if not inc:
            raise KeyError(incident_id)
        first = self.db.one("SELECT chat_type, raw_json FROM messages WHERE incident_id=? ORDER BY rowid LIMIT 1", (incident_id,))
        pid = self.s.default_phone_number_id
        ctype = "group"
        if first:
            ctype = first["chat_type"] or "group"
            pid = json.loads(first["raw_json"]).get("phone_number_id") or pid
        return ChatRef(chat_id=inc["chat_id"], chat_type=ctype, phone_number_id=pid)

    def send_reply(self, incident_id: str, text: str, *, quote_wamid: str | None = None, kind: str = "reply") -> str:
        """Idempotent outbox send. A repeat call with the same incident, kind, text and quote returns the earlier
        wamid without sending again (safe after a crash). Raises SendFailed after retries."""
        chat = self._chat_ref(incident_id)
        body = {"text": text, "quote": quote_wamid}
        with self.db.transaction():
            rows = self.db.query("SELECT * FROM outbound_messages WHERE incident_id=? AND kind=? ORDER BY created_at, rowid",
                                 (incident_id, kind))
            key = None
            for r in rows:
                if json.loads(r["body_json"]) == body:
                    if r["status"] == "sent":
                        return r["wamid"]
                    key = r["idempotency_key"]
                    break
            if key is None:
                key = hashlib.sha1(f"{incident_id}|{kind}|{len(rows) + 1}".encode()).hexdigest()
                now = self.now().isoformat()
                self.db.execute("INSERT INTO outbound_messages (idempotency_key, incident_id, wamid, kind, body_json, status,"
                                " attempts, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                                (key, incident_id, None, kind, dumps(body), "pending", 0, now, now))
        last: Exception | None = None
        for attempt in range(1, self.send_tries + 1):
            try:
                wamid = self.adapter.send_text(chat, text, reply_to=quote_wamid, idempotency_key=key)
                self.db.execute("UPDATE outbound_messages SET wamid=?, status='sent', attempts=attempts+1, updated_at=?"
                                " WHERE idempotency_key=?", (wamid, self.now().isoformat(), key))
                return wamid
            except Exception as exc:
                last = exc
                self.db.execute("UPDATE outbound_messages SET attempts=attempts+1, status='failed', updated_at=? WHERE idempotency_key=?",
                                (self.now().isoformat(), key))
                if attempt < self.send_tries and self.send_retry_sleep:
                    time.sleep(self.send_retry_sleep)
        self.db.execute("UPDATE outbound_messages SET status='reply_failed' WHERE idempotency_key=?", (key,))
        raise SendFailed(f"reply for {incident_id} not delivered: {last}")

    def react(self, incident_id: str, wamid: str, emoji: str) -> None:
        """Best-effort reaction (never raises). Sent once per (incident, message, emoji)."""
        key = hashlib.sha1(f"{incident_id}|react|{wamid}|{emoji}".encode()).hexdigest()
        now = self.now().isoformat()
        cur = self.db.execute("INSERT OR IGNORE INTO outbound_messages (idempotency_key, incident_id, wamid, kind, body_json, status,"
                              " attempts, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                              (key, incident_id, None, "reaction", dumps({"message_id": wamid, "emoji": emoji}), "pending", 0, now, now))
        if cur.rowcount == 0:
            return
        try:
            self.adapter.send_reaction(self._chat_ref(incident_id), wamid, emoji)
            self.db.execute("UPDATE outbound_messages SET status='sent' WHERE idempotency_key=?", (key,))
        except Exception as exc:
            log.warning("reaction failed: %s", exc)
            self.db.execute("UPDATE outbound_messages SET status='failed' WHERE idempotency_key=?", (key,))
