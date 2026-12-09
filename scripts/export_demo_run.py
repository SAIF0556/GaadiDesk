"""Export a demo run from an agent database: one JSON per incident plus a readable transcript. Read-only, offline.

    uv run python scripts/export_demo_run.py --db <agent sqlite path> --out samples/demo_run [--since <iso>]

The database is opened with sqlite mode=ro (nothing is written to it). For each incident that has a DecisionRecord
(created at or after --since, if given) it writes <out>/<incident_id>.json with the stored DecisionRecord, the incident's
inbound messages (masked text only) and outbound messages, every message actually sent ("sent") and any that was not
delivered ("not_delivered"), its pending action rows and an SIE call summary, and adds a section to <out>/transcript.md:
inbound messages (masked text, format, language), rule id and explanation, every reply sent for the incident (earlier
turns included), the guard verdict, the pending action and its status, then SIE calls and credits.
A record's reply.text is null when its own run sent nothing; reply.sent lists every message sent for the incident. A
dashboard approve/reject writes its own record keyed '<incident>-UI-<action_id>' (rule APPROVAL_UI) whose message is
stored under the decided incident: it is exported right after that incident, with that incident's messages.
No raw PII: messages.text_raw is never read, and every string written goes through app.ingest.redact.mask."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.ingest.lang import detect_language  # noqa: E402
from app.ingest.redact import mask  # noqa: E402

FORMAT_OF_TYPE = {"text": "text", "image": "image", "audio": "voice", "voice": "voice"}
UI_SEP = "-UI-"  # Pipeline.notify_ui_decision keys a dashboard decision's record '<incident>-UI-<action_id>'
MSG_COLS = "wamid, ts, type, sender_role, text_masked, media_asset_id"


def connect_ro(path: str | Path) -> sqlite3.Connection:
    p = Path(path).resolve()
    if not p.is_file():
        raise SystemExit(f"no database at {p}")
    con = sqlite3.connect(f"{p.as_uri()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


# Ids the system generated (never PII). A wamid or an all-digit hold id can look like a mobile number to mask(), and a
# masked id no longer matches the database, the file names or the other records.
_ID_KEYS = frozenset({"action_id", "incident_id", "wamid", "quoted_wamid", "reply_to_wamid", "message_ids", "asset_id",
                      "call_id", "ticket_id", "trace_id", "span_id", "idempotency_key"})


def deep_mask(obj: Any) -> Any:
    """mask() over every string in a JSON-like value (keys kept), except the values of generated-id keys."""
    if isinstance(obj, str):
        return mask(obj)
    if isinstance(obj, dict):
        return {k: v if k in _ID_KEYS else deep_mask(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [deep_mask(v) for v in obj]
    return obj


def origin_incident(iid: str) -> str:
    """The incident a record is about (a dashboard decision's record has its own key, see UI_SEP)."""
    return iid.split(UI_SEP, 1)[0] if UI_SEP in iid else iid


def _dt(s: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(s) if s else None
    except ValueError:
        return None


def _sort_ts(s: str | None) -> datetime:
    t = _dt(s)
    if t is None:
        return datetime.max.replace(tzinfo=UTC)
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def _after(ts: str | None, since: datetime | None) -> bool:
    if since is None:
        return True
    t = _dt(ts)
    if t is None:
        return False
    if (t.tzinfo is None) != (since.tzinfo is None):  # compare naive with aware as wall-clock time in the value's zone
        since = since.replace(tzinfo=t.tzinfo)
    return t >= since


def _loads(s: str | None) -> Any:
    try:
        return json.loads(s) if s else None
    except json.JSONDecodeError:
        return None


def _lang(text: str) -> str | None:
    return detect_language(text).value if text else None


def _format(msg: sqlite3.Row, media: sqlite3.Row | None, rec_inputs: dict[str, str]) -> str:
    if msg["wamid"] in rec_inputs:
        return rec_inputs[msg["wamid"]]
    t = msg["type"] or "text"
    if t == "document":
        mime = (media["mime_type"] if media else "") or ""
        name = (media["filename"] if media else "") or ""
        return "pdf" if "pdf" in mime or name.lower().endswith(".pdf") else "document"
    return FORMAT_OF_TYPE.get(t, t)


def sie_summary(calls: list[dict]) -> dict:
    per: dict[str, dict] = {}
    for c in calls:
        m = per.setdefault(c.get("model") or "?", {"calls": 0, "credits": 0.0, "latency_ms": 0.0})
        m["calls"] += 1
        m["credits"] += float(c.get("credits") or 0)
        m["latency_ms"] += float(c.get("latency_ms") or 0)
    return {"calls": len(calls), "credits": round(sum(v["credits"] for v in per.values()), 4),
            "errors": sum(1 for c in calls if c.get("status") not in (None, "ok", "empty")),
            "per_model": {k: {"calls": v["calls"], "credits": round(v["credits"], 4), "latency_ms": round(v["latency_ms"], 1)}
                          for k, v in sorted(per.items(), key=lambda kv: -kv[1]["credits"])}}


def sent_messages(con: sqlite3.Connection, outbound: list[dict], rec: dict) -> list[dict]:
    """Every message actually sent for this record, earlier turns included: the incident's outbound rows with status
    'sent' (reactions left out), then each message the record itself lists as sent (reply.sent, and reply.text when it has
    a wamid) that has no such row, e.g. a dashboard decision's message, stored under the decided incident. reply.text is
    null when the record's own run sent nothing; a reply without a wamid was never delivered and is not listed."""
    reply = rec.get("reply") or {}
    listed = [m for m in (reply.get("sent") or []) if isinstance(m, dict) and m.get("wamid")]
    if reply.get("text") and reply.get("wamid"):
        listed.append({"kind": None, "text": reply["text"], "language": reply.get("language"), "wamid": reply["wamid"],
                       "quoted_wamid": reply.get("quoted_wamid"), "ts": None})
    info = {m["wamid"]: m for m in listed}
    out = []
    for o in outbound:
        if o["status"] != "sent" or o["kind"] == "reaction":
            continue
        m = info.get(o["wamid"]) or {}
        out.append({"wamid": o["wamid"], "kind": o["kind"], "language": m.get("language") or _lang(o["text"]),
                    "quoted_wamid": o["quote"] or m.get("quoted_wamid"), "ts": o["created_at"], "text": o["text"],
                    "source": "outbound_messages"})
    seen = {m["wamid"] for m in out if m["wamid"]}
    for m in listed:
        if m["wamid"] in seen:
            continue
        seen.add(m["wamid"])
        row = con.execute("SELECT kind, status, created_at FROM outbound_messages WHERE wamid=?", (m["wamid"],)).fetchone()
        if row is not None and row["status"] != "sent":
            continue
        text = mask(m.get("text") or "")
        out.append({"wamid": m["wamid"], "kind": (row["kind"] if row else None) or m.get("kind") or "reply",
                    "language": m.get("language") or _lang(text), "quoted_wamid": m.get("quoted_wamid"),
                    "ts": (row["created_at"] if row else None) or m.get("ts"), "text": text, "source": "decision_record"})
    return out


def export_incident(con: sqlite3.Connection, iid: str, rec: dict, record_created_at: str | None = None) -> dict:
    rec_inputs = {i.get("wamid"): i.get("format") for i in rec.get("inputs") or [] if i.get("wamid") and i.get("format")}
    inc = con.execute("SELECT * FROM incidents WHERE incident_id=?", (iid,)).fetchone()
    lang = rec.get("language") or (inc["language"] if inc else None)  # detected per incident (the burst), not per message
    msgs = con.execute(f"SELECT {MSG_COLS} FROM messages WHERE incident_id=? ORDER BY ts, rowid", (iid,)).fetchall()
    ids = [w for w in rec.get("message_ids") or [] if isinstance(w, str)]
    inbound_of = iid
    if not msgs and ids:  # a dashboard decision's record: the decided incident's messages, named in the record
        msgs = con.execute(f"SELECT {MSG_COLS} FROM messages WHERE wamid IN ({','.join('?' * len(ids))}) ORDER BY ts, rowid",
                           ids).fetchall()
        inbound_of = origin_incident(iid)
    inbound = []
    for m in msgs:
        media = (con.execute("SELECT mime_type, filename, derived_by, derive_status FROM media_assets WHERE asset_id=?",
                             (m["media_asset_id"],)).fetchone() if m["media_asset_id"] else None)
        inbound.append({"wamid": m["wamid"], "ts": m["ts"], "format": _format(m, media, rec_inputs), "language": lang,
                        "sender_role": m["sender_role"], "text_masked": mask(m["text_masked"] or ""),
                        "media": None if media is None else {"mime_type": media["mime_type"], "derived_by": media["derived_by"],
                                                             "derive_status": media["derive_status"]}})
    outbound = []
    for o in con.execute("SELECT wamid, kind, body_json, status, attempts, created_at FROM outbound_messages "
                         "WHERE incident_id=? ORDER BY created_at, rowid", (iid,)):
        body = _loads(o["body_json"]) or {}
        outbound.append({"wamid": o["wamid"], "kind": o["kind"], "status": o["status"], "attempts": o["attempts"],
                         "created_at": o["created_at"], "text": mask(body.get("text") or ""), "quote": body.get("quote")})
    not_delivered = [{"kind": o["kind"], "status": o["status"], "attempts": o["attempts"], "created_at": o["created_at"],
                      "text": o["text"]} for o in outbound if o["status"] != "sent" and o["kind"] != "reaction"]
    pending = [{"action_id": p["action_id"], "action_type": p["action_type"], "amount_inr": p["amount_inr"],
                "risk_tier": p["risk_tier"], "rule_id": p["rule_id"], "status": p["status"], "created_at": p["created_at"],
                "decided_at": p["decided_at"], "decided_by_present": bool(p["decided_by"]),
                "explanation": mask(p["explanation"] or "")}
               for p in con.execute("SELECT * FROM pending_actions WHERE incident_id=? ORDER BY created_at", (iid,))]
    return deep_mask({"incident_id": iid, "origin_incident": origin_incident(iid), "status": inc["status"] if inc else None,
                      "language": lang, "created_at": inc["created_at"] if inc else None,
                      "record_created_at": record_created_at, "decision_record": rec, "inbound": inbound,
                      "inbound_of": inbound_of, "outbound": outbound, "sent": sent_messages(con, outbound, rec),
                      "not_delivered": not_delivered, "pending_actions": pending,
                      "sie": sie_summary(rec.get("sie_calls") or [])})


def transcript_section(x: dict) -> list[str]:
    rec, dec = x["decision_record"], x["decision_record"].get("decision") or {}
    if x["status"] is None and x["origin_incident"] != x["incident_id"]:
        head = (f"Dashboard decision on incident `{x['origin_incident']}` (this record has no incident row of its own), "
                f"language `{x['language']}`, record written {x['record_created_at']}.")
    else:
        head = f"Status `{x['status']}`, language `{x['language']}`, opened {x['created_at']}."
    inb = "**Inbound**" + (f" (the messages of `{x['inbound_of']}`)" if x["inbound_of"] != x["incident_id"] else "")
    out = [f"## {x['incident_id']}", "", head, "", inb, ""]
    for m in x["inbound"]:
        text = (m["text_masked"] or "(no text)").replace("\n", " ")
        out.append(f"- `{m['wamid']}` [{m['format']}, {m['language']}] {text}")
    if not x["inbound"]:
        out.append("- none stored")
    out += ["", f"**Decision** `{dec.get('action')}` by rule `{dec.get('rule_id')}` (risk tier {dec.get('risk_tier')}): "
                f"{dec.get('explanation') or ''}"]
    if dec.get("planner_action"):
        out[-1] += f" Planner proposed `{dec['planner_action']}`" + (", overridden." if dec.get("overrode_planner") else ".")
    out += ["", "**Sent** (every message sent for this incident, earlier turns included)", ""]
    out += [f"- `{s['wamid']}` ({s['kind']}, {s['language']}): {s['text'].replace(chr(10), ' ')}" for s in x["sent"]]
    reply = rec.get("reply") or {}
    if not x["sent"]:
        out.append("- nothing")
    elif not reply.get("text"):
        out.append("- (the last run on this incident sent nothing: the record's reply text is null)")
    if x["not_delivered"]:
        out += ["", "**Not delivered**", ""]
        out += [f"- ({o['kind']}, {o['status']}, {o['attempts']} attempt(s)): {o['text'].replace(chr(10), ' ')}"
                for o in x["not_delivered"]]
    g = rec.get("guard")
    if g:
        failed = [k for k in ("language_ok", "pii_ok", "promise_ok", "id_echo_ok", "grounding_ok") if g.get(k) is False]
        out += ["", f"**Guard** safety `{g.get('safety')}`; failed checks: {', '.join(failed) or 'none'}; regenerated "
                    f"{g.get('regenerated')}, template {g.get('used_template')}. {g.get('detail') or ''}".rstrip()]
    else:
        out += ["", "**Guard** no verdict stored."]
    pa = rec.get("pending_action")
    if pa or x["pending_actions"]:
        rows = x["pending_actions"] or [pa]
        out += ["", "**Pending action**", ""]
        for p in rows:
            amt = f", INR {p.get('amount_inr'):g}" if p.get("amount_inr") is not None else ""
            out.append(f"- `{p.get('action_id')}` {p.get('action_type')}{amt}: status `{p.get('status')}`")
    else:
        out += ["", "**Pending action** none."]
    t = rec.get("ticket")
    if t:
        out += ["", f"**Ticket** `{t.get('ticket_id')}` to {t.get('pod')} ({t.get('module')}, {t.get('severity')})."]
    s = x["sie"]
    per = "; ".join(f"{m} {v['calls']} call(s), {v['credits']:g} cr" for m, v in s["per_model"].items())
    out += ["", f"**SIE** {s['calls']} calls, {s['credits']:g} credits" + (f": {per}." if per else "."), ""]
    return out


def export(db: str | Path, out_dir: str | Path, since: str | None = None) -> dict:
    con = connect_ro(db)
    since_dt = _dt(since) if since else None
    if since and since_dt is None:
        raise SystemExit(f"--since is not an ISO timestamp: {since}")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    opened = {r["incident_id"]: r["created_at"] for r in con.execute("SELECT incident_id, created_at FROM incidents")}
    todo = []
    for r in con.execute("SELECT incident_id, record_json, created_at FROM decision_records"):
        rec = _loads(r["record_json"])
        origin = origin_incident(r["incident_id"])
        when = opened.get(origin) or (rec or {}).get("received_at")
        if rec is None or not _after(when, since_dt):
            continue
        # by the opening time of the incident; a dashboard decision's record right after the incident it decided
        todo.append(((_sort_ts(when), origin, r["incident_id"] != origin, _sort_ts(r["created_at"]), r["incident_id"]),
                     r["incident_id"], rec, r["created_at"]))
    # A re-export replaces the previous one: incident files it does not write again would sit next to a transcript that
    # does not list them. Only incident JSONs ("I-*.json") are removed; anything else in --out is kept.
    keep = {f"{iid}.json" for _, iid, _, _ in todo}
    for stale in out.glob("I-*.json"):
        if stale.name not in keep:
            stale.unlink()
    exported, md = [], []
    for _key, iid, rec, rec_created in sorted(todo, key=lambda t: t[0]):
        x = export_incident(con, iid, rec, rec_created)
        (out / f"{iid}.json").write_text(json.dumps(x, ensure_ascii=False, indent=2))
        md += transcript_section(x)
        exported.append(x)
    con.close()
    total_cr = round(sum(x["sie"]["credits"] for x in exported), 4)
    head = ["# Demo run transcript", "",
            f"{len(exported)} incident(s) exported" + (f" since {since}" if since else "") + f"; {sum(x['sie']['calls'] for x in exported)} "
            f"SIE calls, {total_cr:g} credits. Text is masked (Aadhaar, PAN, DL, phone, bank); plates and DP ids are kept. "
            "One JSON per incident sits next to this file.", ""]
    (out / "transcript.md").write_text("\n".join(head + md) + "\n")
    return {"incidents": [x["incident_id"] for x in exported], "out": str(out), "credits": total_cr}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db", required=True, help="agent sqlite database (opened read-only)")
    ap.add_argument("--out", default="samples/demo_run")
    ap.add_argument("--since", help="only incidents created at or after this ISO timestamp")
    a = ap.parse_args(argv)
    res = export(a.db, a.out, a.since)
    print(f"exported {len(res['incidents'])} incident(s) to {res['out']} ({res['credits']:g} credits)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
