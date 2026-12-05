import hashlib
from datetime import timedelta
from pathlib import Path

import pytest

from app.contracts.schemas import MsgType, StatusEvent
from app.conversation import SendFailed

from .conftest import GROUP, T0, make_msg


def test_burst_20s_apart_is_one_incident_with_quiet_window_over_20s(tmp_path, adapter, settings, clock):
    from app.conversation import ConversationService
    from app.db import Database

    settings.burst_quiet_s = 30
    svc = ConversationService(Database(str(tmp_path / "b.db")), adapter, settings, clock=clock)
    ids = []
    for i, text in enumerate(["MH01EW6115 assign nahi ho rahi", "(screenshot niche)", "urgent hai"]):
        ids += svc.ingest([make_msg(f"w{i}", text, ts=clock())])
        clock.advance(20)
    assert len(set(ids)) == 1
    iid = ids[0]
    assert svc.due_incidents() == []  # last message 20 s ago, quiet window 30 s
    clock.advance(11)
    assert svc.due_incidents() == [iid]
    assert len(svc.messages(iid)) == 3


def test_burst_cap_flushes_even_if_chatter_continues(svc, clock):
    iid = None
    for i in range(12):
        (iid,) = svc.ingest([make_msg(f"w{i}", f"msg {i}", ts=clock())])
        clock.advance(7)  # always inside the 8 s quiet window
        if i < 11:
            assert svc.due_incidents() == [] or clock() >= T0 + timedelta(seconds=90)
    clock.advance(1)
    assert svc.due_incidents() == [iid]


def test_quiet_window_default(svc, clock):
    (iid,) = svc.ingest([make_msg("w1", "hi")])
    clock.advance(7)
    assert svc.due_incidents() == []
    clock.advance(1.5)
    assert svc.due_incidents() == [iid]


def test_duplicate_wamid_ignored(svc):
    m = make_msg("w1", "hello")
    assert len(svc.ingest([m])) == 1
    assert svc.ingest([m]) == []
    assert len(svc.messages(svc.list_incidents()[0]["incident_id"])) == 1
    ev = svc.db.one("SELECT COUNT(*) AS n FROM audit_log WHERE event='R00_DUPLICATE'")
    assert ev["n"] == 1


def test_out_of_order_sorted_by_timestamp(svc, clock):
    late = make_msg("w2", "second", ts=T0 + timedelta(seconds=5))
    early = make_msg("w1", "first", ts=T0)
    (iid,) = svc.ingest([late, early])
    assert [m.wamid for m in svc.messages(iid)] == ["w1", "w2"]


def test_bot_messages_and_statuses_do_not_open_incidents(svc):
    assert svc.ingest([make_msg("b1", "hello", role="bot")]) == []
    assert svc.ingest([StatusEvent(status_id="o1", status="read"), StatusEvent(status_id="o1", status="read")]) == []
    assert svc.list_incidents() == []
    assert svc.db.one("SELECT COUNT(*) AS n FROM processed_statuses")["n"] == 1


def test_different_senders_get_separate_incidents(svc):
    (a,) = svc.ingest([make_msg("w1", "MH01EW6115 problem")])
    (b,) = svc.ingest([make_msg("w2", "MH01EW6115 problem", sender="IN.SUNITA01", name="Sunita")])
    assert a != b


def test_same_plate_different_sender_not_joined_but_same_sender_is(svc, clock):
    (a,) = svc.ingest([make_msg("w1", "MH01EW6115 assign nahi ho rahi")])
    svc.close(a)
    (c,) = svc.ingest([make_msg("w9", "MH01EW6115 again", sender="IN.SUNITA01")])
    assert c != a
    (d,) = svc.ingest([make_msg("w2", "ek aur cheez")])
    (e,) = svc.ingest([make_msg("w3", "MH01EW6115 phir se")])
    assert d == e  # sender's open (buffering) incident


def test_plate_in_later_message_joins_senders_open_incident(svc, clock):
    (a,) = svc.ingest([make_msg("w1", "MH01EW6115 problem hai", ts=clock())])
    svc.claim(a)  # not BUFFERING anymore, but let's put it AWAITING
    svc.mark_awaiting(a, "dp_id", "wamid.Q1")
    clock.advance(60)
    (b,) = svc.ingest([make_msg("w2", "MH01EW6115 ka DP id DP-48213", ts=clock())])
    assert a == b


def test_resume_via_context_id(svc, clock):
    (iid,) = svc.ingest([make_msg("w1", "driver ka naam pata nahi")])
    svc.claim(iid)
    q = svc.send_reply(iid, "Kaunsa vehicle?", quote_wamid="w1")
    svc.mark_awaiting(iid, "plate", q)
    clock.advance(120)
    (again,) = svc.ingest([make_msg("w2", "MH12AB1234", reply_to=q, ts=clock())])
    assert again == iid
    info = svc.resume_info(iid)
    assert info["kind"] == "resume" and info["slot"] == "plate" and info["question_wamid"] == q
    assert svc.incident(iid)["status"] == "BUFFERING"
    assert [m.wamid for m in svc.messages(iid)] == ["w1", "w2"]


def test_resume_via_same_sender_ttl_without_quote(svc, clock):
    (iid,) = svc.ingest([make_msg("w1", "koi gaadi assign nahi ho rahi")])
    svc.mark_awaiting(iid, "plate", "wamid.Q")
    clock.advance(600)
    (again,) = svc.ingest([make_msg("w2", "MH12AB1234", ts=clock())])
    assert again == iid and svc.resume_info(iid)["kind"] == "resume"


def test_other_sender_does_not_resume(svc):
    (iid,) = svc.ingest([make_msg("w1", "koi gaadi assign nahi ho rahi")])
    svc.mark_awaiting(iid, "plate", "wamid.Q")
    (other,) = svc.ingest([make_msg("w2", "MH12AB1234", sender="IN.SUNITA01")])
    assert other != iid


def test_ttl_expiry(svc, clock):
    (iid,) = svc.ingest([make_msg("w1", "kuch")])
    svc.mark_awaiting(iid, "plate", "wamid.Q")
    clock.advance(31 * 60)
    svc.due_incidents()
    assert svc.incident(iid)["status"] == "EXPIRED"
    (new,) = svc.ingest([make_msg("w2", "MH12AB1234", ts=clock())])
    assert new != iid


def test_quote_of_closed_incident_makes_new_possible_duplicate(svc, clock):
    (a,) = svc.ingest([make_msg("w1", "MH01EW6115 issue")])
    svc.set_entities(a, [{"normalised": "MH01EW6115"}])
    svc.claim(a)
    wamid = svc.send_reply(a, "ticket raised", quote_wamid="w1")
    svc.close(a)
    (b,) = svc.ingest([make_msg("w2", "abhi bhi same hai", reply_to=wamid, sender="IN.SUNITA01", ts=clock())])
    assert b != a
    assert svc.incident(b)["possible_duplicate_of"] == a
    info = svc.resume_info(b)
    assert info["kind"] == "quote" and info["quoted_incident_id"] == a and info["entities"] == [{"normalised": "MH01EW6115"}]


def test_late_media_after_closed_incident(svc, adapter, clock):
    adapter.media["M1"] = (b"PNG", "image/png")
    (a,) = svc.ingest([make_msg("w1", "MH01EW6115 issue", ts=clock())])
    svc.close(a)
    clock.advance(120)
    (b,) = svc.ingest([make_msg("w2", None, media_id="M1", ts=clock())])
    assert b != a and svc.incident(b)["possible_duplicate_of"] == a and svc.resume_info(b)["kind"] == "late_evidence"
    svc.close(b)
    clock.advance(11 * 60)
    (c,) = svc.ingest([make_msg("w3", "x", media_id="M1", ts=clock())])
    assert c not in (a, b) and svc.incident(c)["possible_duplicate_of"] is None  # too late to count as evidence


def test_media_persisted_with_sha256_and_loadable(svc, adapter):
    adapter.media["M1"] = (b"\x89PNGDATA", "image/png")
    (iid,) = svc.ingest([make_msg("w1", None, media_id="M1", caption="ye dekho")])
    (m,) = svc.messages(iid)
    assert m.type == MsgType.image and m.media.sha256 == hashlib.sha256(b"\x89PNGDATA").hexdigest()
    assert Path(m.media.local_path).exists() and m.media.local_path.endswith(".png")
    assert svc.load_media(m.media) == b"\x89PNGDATA" and m.media.size_bytes == 8
    row = svc.db.one("SELECT * FROM media_assets WHERE asset_id=?", (m.media.asset_id,))
    assert row["sha256"] == m.media.sha256 and row["purge_after"]


def test_media_download_failure_keeps_message_and_marks_failed(svc):
    (iid,) = svc.ingest([make_msg("w1", None, media_id="MISSING")])
    (m,) = svc.messages(iid)
    assert m.media.derive_status == "failed" and m.media.local_path is None
    with pytest.raises(FileNotFoundError):
        svc.load_media(m.media)


def test_derived_text_survives_save_media(svc, adapter):
    adapter.media["M1"] = (b"OggS", "audio/ogg")
    (iid,) = svc.ingest([make_msg("w1", None, media_id="M1", mime="audio/ogg", voice=True)])
    (m,) = svc.messages(iid)
    m.media.derived_text, m.media.derived_by, m.media.derive_status = "MH12AB1234 assign nahi", "whisper", "ok"
    svc.save_media(m.media)
    (m2,) = svc.messages(iid)
    assert m2.media.derived_text == "MH12AB1234 assign nahi" and m2.media.derive_status == "ok" and m2.media.is_voice


def test_edit_while_buffering_replaces_text(svc):
    (iid,) = svc.ingest([make_msg("w1", "MH01EW6l15 issue")])
    edit = make_msg("w2", "MH01EW6115 issue", mtype=MsgType.edit)
    edit.edit_of_wamid = "w1"
    assert svc.ingest([edit]) == [iid]
    assert [m.text for m in svc.messages(iid) if m.type == MsgType.text] == ["MH01EW6115 issue"]


def test_reaction_is_stored_but_opens_nothing(svc):
    r = make_msg("w5", None, mtype=MsgType.reaction)
    r.reaction_emoji, r.reply_to_wamid = "\U0001F44D", "w1"
    assert svc.ingest([r]) == [] and svc.list_incidents() == []
    assert svc.db.one("SELECT type FROM messages WHERE wamid='w5'")["type"] == "reaction"


def test_claim_is_atomic_and_recover_stuck(svc, clock):
    (iid,) = svc.ingest([make_msg("w1", "hi")])
    clock.advance(10)
    assert svc.claim(iid) is True and svc.claim(iid) is False
    assert svc.due_incidents() == []
    clock.advance(100)
    assert svc.recover_stuck() == []
    clock.advance(100)
    assert svc.recover_stuck() == [iid] and svc.incident(iid)["status"] == "BUFFERING"
    assert svc.due_incidents() == [iid]


def test_outputs_state_language_entities_attempts(svc):
    (iid,) = svc.ingest([make_msg("w1", "hi")])
    svc.save_output(iid, "EXTRACTED", {"plates": ["MH01EW6115"]})
    svc.save_output(iid, "EXTRACTED", {"plates": ["MH01EW6116"]})
    assert svc.load_output(iid, "EXTRACTED") == {"plates": ["MH01EW6116"]} and svc.load_output(iid, "MATCHED") is None
    svc.set_state(iid, "MATCHED")
    svc.set_language(iid, "hi-Latn")
    svc.set_entities(iid, [{"normalised": "MH01EW6116"}])
    inc = svc.incident(iid)
    assert inc["state"] == "MATCHED" and inc["language"] == "hi-Latn" and inc["entities"] == [{"normalised": "MH01EW6116"}]
    assert svc.bump_attempts(iid) == 1 and svc.bump_attempts(iid) == 2


def test_incident_summary_masks_digits_and_lookup_errors(svc):
    (iid,) = svc.ingest([make_msg("w1", "call me on 9876543210 about MH01EW6115")])
    inc = svc.incident(iid)
    assert "9876543210" not in inc["first_text_masked"] and inc["sender_name"] == "Ravi" and inc["message_ids"] == ["w1"]
    with pytest.raises(KeyError):
        svc.incident("I-nope")


def test_close_sets_purge_after_and_hold(svc, adapter, clock):
    adapter.media["M1"] = (b"PNG", "image/png")
    (iid,) = svc.ingest([make_msg("w1", None, media_id="M1")])
    svc.mark_held(iid)
    assert svc.incident(iid)["status"] == "HELD"
    svc.close(iid)
    assert svc.incident(iid)["status"] == "CLOSED"
    purge = svc.db.one("SELECT purge_after FROM media_assets")["purge_after"]
    assert purge > clock().isoformat()


def test_incident_ids_are_daily_sequential(svc):
    (a,) = svc.ingest([make_msg("w1", "x")])
    (b,) = svc.ingest([make_msg("w2", "y", sender="IN.SUNITA01")])
    assert (a, b) == ("I-20261205-0001", "I-20261205-0002")


# ------------------------------------------------------------------ outbox
def test_send_reply_is_idempotent(svc, adapter):
    (iid,) = svc.ingest([make_msg("w1", "hi")])
    w1 = svc.send_reply(iid, "ticket TKT-1 raised", quote_wamid="w1")
    w2 = svc.send_reply(iid, "ticket TKT-1 raised", quote_wamid="w1")
    assert w1 == w2 and len([s for s in adapter.sent if s["kind"] == "text"]) == 1
    sent = adapter.sent[0]
    assert sent["chat"] == GROUP and sent["reply_to"] == "w1" and sent["key"]
    svc.send_reply(iid, "different text", quote_wamid="w1")
    assert len([s for s in adapter.sent if s["kind"] == "text"]) == 2


def test_send_reply_retries_then_succeeds_with_same_key(svc, adapter):
    (iid,) = svc.ingest([make_msg("w1", "hi")])
    adapter.fail_next = 1
    wamid = svc.send_reply(iid, "hello")
    assert wamid and len(adapter.sent) == 1
    row = svc.db.one("SELECT status, attempts FROM outbound_messages WHERE wamid=?", (wamid,))
    assert row["status"] == "sent" and row["attempts"] == 2


def test_send_reply_failure_raises_and_later_retry_reuses_key(svc, adapter):
    (iid,) = svc.ingest([make_msg("w1", "hi")])
    adapter.fail_next = 2
    with pytest.raises(SendFailed):
        svc.send_reply(iid, "hello")
    row = svc.db.one("SELECT * FROM outbound_messages")
    assert row["status"] == "reply_failed"
    key = row["idempotency_key"]
    assert svc.send_reply(iid, "hello")
    assert adapter.sent[0]["key"] == key and svc.db.one("SELECT COUNT(*) AS n FROM outbound_messages")["n"] == 1


def test_react_is_best_effort_and_once(svc, adapter):
    (iid,) = svc.ingest([make_msg("w1", "hi")])
    svc.react(iid, "w1", "\U0001F440")
    svc.react(iid, "w1", "\U0001F440")
    assert [s for s in adapter.sent if s["kind"] == "reaction"] == [
        {"kind": "reaction", "chat": GROUP, "message_id": "w1", "emoji": "\U0001F440"}]

    def boom(*a, **k):
        raise RuntimeError("graph down")

    adapter.send_reaction = boom
    svc.react(iid, "w1", "✅")  # must not raise


def test_dead_letter_goes_to_audit_log(svc):
    svc.dead_letter(b'{"bad": true}', "parse: boom")
    row = svc.db.one("SELECT * FROM audit_log WHERE event='dead_letter'")
    assert "boom" in row["payload_json"]
