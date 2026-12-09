"""scripts/export_demo_run.py on a tiny agent database built offline (FakeSIE, in-memory mocks, stub planner)."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from app.contracts.schemas import ProposedPortalAction
from app.ingest.redact import mask
from scripts.export_demo_run import export, main
from tests.unit.pipeline.conftest import World, no_planner, plan_factory

AADHAAR = "2345 6789 0123"
PHONE = "9876543210"
FAILED_TEXT = "This reply never reached WhatsApp"


@pytest.fixture(scope="module")
def demo_db(tmp_path_factory) -> Path:
    tmp = tmp_path_factory.mktemp("demo_db")
    (tmp / "idx").mkdir()
    prop = ProposedPortalAction(type="deactivate_driver", target_id="DP10477", reason=f"sender asked; call {PHONE}")
    w = World(tmp, tmp / "idx", planner=plan_factory(action="hold_for_approval", reply_text="", proposed_portal_action=prop))
    held = w.say("ravi", f"DP10477 ko deactivate kar do please, uska number {PHONE}")
    assert held["pending_action"] is not None, held["decision"]
    w.pipe.planner = plan_factory(action="raise_ticket", reply_text="", ticket_title="Assign fails")
    w.say("sunita", f"MH01EW6115 assign nahi ho rahi, error aa raha hai, mera aadhaar {AADHAAR} hai")
    return Path(w.s.db_path)


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_export_writes_one_json_per_incident_and_a_transcript(demo_db: Path, tmp_path: Path) -> None:
    before = _sha(demo_db)
    res = export(demo_db, tmp_path / "out")
    assert _sha(demo_db) == before  # read-only
    assert len(res["incidents"]) == 2
    files = sorted(p.name for p in (tmp_path / "out").iterdir())
    assert files == sorted([f"{i}.json" for i in res["incidents"]] + ["transcript.md"])
    docs = [json.loads((tmp_path / "out" / f"{i}.json").read_text()) for i in res["incidents"]]
    for d in docs:
        assert {"decision_record", "inbound", "outbound", "pending_actions", "sie"} <= set(d)
        assert d["decision_record"]["incident_id"] == d["incident_id"]
        assert d["inbound"] and all(m["format"] == "text" and m["language"] for m in d["inbound"])
        assert d["sie"]["calls"] == len(d["decision_record"]["sie_calls"]) > 0
    held = next(d for d in docs if d["decision_record"]["decision"]["action"] == "hold_for_approval")
    assert held["pending_actions"] and held["pending_actions"][0]["status"]
    assert held["outbound"], "the held incident still tells the sender it is waiting for approval"
    md = (tmp_path / "out" / "transcript.md").read_text()
    for i in res["incidents"]:
        assert f"## {i}" in md
    assert "**Decision** `hold_for_approval`" in md and "**Pending action**" in md and "**Guard**" in md
    assert "**SIE**" in md and "MH01EW6115" in md and "DP10477" in md  # plates and DP ids are kept


def test_export_has_no_raw_pii(demo_db: Path, tmp_path: Path) -> None:
    export(demo_db, tmp_path / "out")
    blob = "\n".join(p.read_text() for p in (tmp_path / "out").iterdir())
    for raw in (AADHAAR, AADHAAR.replace(" ", ""), PHONE):
        assert raw not in blob


def test_since_filters_incidents(demo_db: Path, tmp_path: Path) -> None:
    assert len(export(demo_db, tmp_path / "a", since="2026-12-07T10:00:10+05:30")["incidents"]) == 1
    assert export(demo_db, tmp_path / "b", since="2030-01-01T00:00:00+05:30")["incidents"] == []
    assert main(["--db", str(demo_db), "--out", str(tmp_path / "c")]) == 0


def test_missing_db_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        export(tmp_path / "nope.db", tmp_path / "out")


# ---- every sent message, a null reply text, the dashboard-decision record --------------------------------------------

@pytest.fixture(scope="module")
def turns_db(tmp_path_factory) -> tuple[Path, dict]:
    """A hold approved from the dashboard (its APPROVAL_UI record's message is stored under the decided incident) and a
    two-turn incident (a question, then the answer)."""
    tmp = tmp_path_factory.mktemp("turns_db")
    (tmp / "idx").mkdir()
    prop = ProposedPortalAction(type="deactivate_driver", target_id="DP10477", reason="sender asked")
    w = World(tmp, tmp / "idx", planner=plan_factory(action="hold_for_approval", reply_text="", proposed_portal_action=prop))
    held = w.say("ravi", "DP10477 ko deactivate kar do please")
    pa = w.approvals.approve(held["pending_action"]["action_id"], "ops_neha", note="ok from the dashboard")
    ui = w.pipe.notify_ui_decision(pa)
    assert ui is not None and ui.reply and ui.reply["wamid"]
    w.pipe.planner = no_planner
    r1 = w.say("sunita", "assign nahi ho rahi, error aa raha hai")
    r2 = w.say("sunita", "MH01EW6115", reply_to=w.last_bot_wamid())
    assert r1["decision"]["action"] == "ask_clarification" and r2["_iid"] == r1["_iid"], (r1["decision"], r2["decision"])
    assert len(r2["reply"]["sent"]) == 2
    return Path(w.s.db_path), {"held": held["_iid"], "ui": ui.incident_id, "turns": r2["_iid"]}


def _copy_db(src: Path, dst: Path) -> Path:
    """A private copy (sqlite backup API, so rows still in the WAL come along) the test may change."""
    s, d = sqlite3.connect(f"{src.resolve().as_uri()}?mode=ro", uri=True), sqlite3.connect(dst)
    s.backup(d)
    s.close()
    d.close()
    return dst


def _section(md: str, iid: str) -> str:
    start = md.index(f"## {iid}\n")
    nxt = md.find("\n## ", start + 1)
    return md[start:] if nxt < 0 else md[start:nxt]


def _block(sec: str, head: str) -> str:
    """The lines of one bold-headed block of a transcript section (up to the next bold heading)."""
    start = sec.index(f"**{head}**")
    nxt = sec.find("\n**", start + 1)
    return sec[start:] if nxt < 0 else sec[start:nxt]


def test_null_reply_text_still_prints_every_sent_message(turns_db, tmp_path: Path) -> None:
    """reply = {text: null, ..., sent: [...]}: nothing was sent on the last run, reply.sent lists the incident's messages."""
    src, ids = turns_db
    db = _copy_db(src, tmp_path / "copy.db")
    con = sqlite3.connect(db)
    rec = json.loads(con.execute("SELECT record_json FROM decision_records WHERE incident_id=?", (ids["turns"],)).fetchone()[0])
    sent = rec["reply"]["sent"]
    rec["reply"] = {"text": None, "language": None, "wamid": None, "quoted_wamid": None, "sent": sent}
    con.execute("UPDATE decision_records SET record_json=? WHERE incident_id=?", (json.dumps(rec), ids["turns"]))
    con.commit()
    con.close()
    export(db, tmp_path / "out")
    x = json.loads((tmp_path / "out" / f"{ids['turns']}.json").read_text())
    assert [(s["wamid"], s["kind"], s["language"]) for s in x["sent"]] == [(s["wamid"], s["kind"], s["language"]) for s in sent]
    assert [s["text"] for s in x["sent"]] == [mask(s["text"]) for s in sent]
    block = _block(_section((tmp_path / "out" / "transcript.md").read_text(), ids["turns"]), "Sent")
    for s in sent:
        assert s["wamid"] in block and mask(s["text"]).replace("\n", " ") in block
    assert "nothing" in block.lower()  # says the last run sent nothing


def test_dashboard_decision_record_prints_the_message_it_sent(turns_db, tmp_path: Path) -> None:
    """The APPROVAL_UI record (key <incident>-UI-<action>) has no incident or message rows of its own: its reply comes
    from the record, its inbound from the record's message ids, and it sits after the incident it decided."""
    src, ids = turns_db
    res = export(src, tmp_path / "out")
    assert res["incidents"].index(ids["ui"]) == res["incidents"].index(ids["held"]) + 1
    x = json.loads((tmp_path / "out" / f"{ids['ui']}.json").read_text())
    reply = x["decision_record"]["reply"]
    assert [(s["wamid"], s["text"]) for s in x["sent"]] == [(reply["wamid"], reply["text"])]
    assert [m["wamid"] for m in x["inbound"]] == x["decision_record"]["message_ids"]
    sec = _section((tmp_path / "out" / "transcript.md").read_text(), ids["ui"])
    assert reply["text"] in _block(sec, "Sent") and "DP10477" in _block(sec, "Inbound")
    assert ids["held"] in sec.split("\n\n")[1]  # the header line names the incident the dashboard decided
    held = json.loads((tmp_path / "out" / f"{ids['held']}.json").read_text())
    assert reply["wamid"] in [s["wamid"] for s in held["sent"]]  # stored under the decided incident, listed there too


def test_undelivered_messages_are_not_listed_as_sent(turns_db, tmp_path: Path) -> None:
    src, ids = turns_db
    db = _copy_db(src, tmp_path / "copy.db")
    con = sqlite3.connect(db)
    con.execute("INSERT INTO outbound_messages (idempotency_key, incident_id, wamid, kind, body_json, status, attempts,"
                " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                ("k-failed", ids["turns"], None, "reply", json.dumps({"text": FAILED_TEXT, "quote": None}), "reply_failed", 3,
                 "2026-12-07T10:59:00+05:30", "2026-12-07T10:59:00+05:30"))
    con.commit()
    con.close()
    export(db, tmp_path / "out")
    x = json.loads((tmp_path / "out" / f"{ids['turns']}.json").read_text())
    assert FAILED_TEXT not in [s["text"] for s in x["sent"]] and len(x["sent"]) == 2
    sec = _section((tmp_path / "out" / "transcript.md").read_text(), ids["turns"])
    assert FAILED_TEXT not in _block(sec, "Sent")
    assert FAILED_TEXT in _block(sec, "Not delivered") and "reply_failed" in _block(sec, "Not delivered")


def test_deep_mask_keeps_generated_ids_and_masks_free_text() -> None:
    # A generated id can look like a mobile number (a WhatsApp wamid, an all-digit hold id): masking it broke the link
    # between files. Free text next to it is still masked.
    from scripts.export_demo_run import deep_mask
    rec = {"wamid": "wamid.SIM7012345678", "pending_action": {"action_id": "act_8012345679", "reason": f"call {PHONE}"},
           "reply": {"quoted_wamid": "wamid.SIM7012345670", "text": f"call {PHONE}"}, "message_ids": ["wamid.SIM7012345671"]}
    out = deep_mask(rec)
    assert out["wamid"] == "wamid.SIM7012345678" and out["message_ids"] == ["wamid.SIM7012345671"]
    assert out["pending_action"]["action_id"] == "act_8012345679" and out["reply"]["quoted_wamid"] == "wamid.SIM7012345670"
    assert out["pending_action"]["reason"] == mask(f"call {PHONE}") == out["reply"]["text"]
    assert PHONE not in json.dumps(out)


def test_re_export_removes_incident_files_it_did_not_write(demo_db: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    out.mkdir()
    (out / "I-20000101-9999.json").write_text("{}")  # left over from an earlier export
    (out / "README.md").write_text("keep me")
    res = export(demo_db, out)
    assert not (out / "I-20000101-9999.json").exists() and (out / "README.md").read_text() == "keep me"
    assert sorted(p.stem for p in out.glob("*.json")) == sorted(res["incidents"])
