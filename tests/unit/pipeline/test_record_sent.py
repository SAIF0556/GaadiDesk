"""Fix 3: the DecisionRecord carries every message sent for the incident (reply['sent']), earlier turns included."""

from __future__ import annotations

import json

from tests.unit.pipeline.conftest import plan_factory


def test_record_keeps_the_clarifying_question_after_the_answer(make_world):
    w = make_world()
    r1 = w.say("ravi", "assign nahi ho rahi, error aa raha hai")
    assert r1["decision"]["action"] == "ask_clarification", r1["decision"]
    q_wamid = w.last_bot_wamid()
    r2 = w.say("ravi", "MH01EW6115", reply_to=q_wamid)
    assert r2["_iid"] == r1["_iid"]
    sent = r2["reply"]["sent"]
    texts = [s["text"] for s in w.sent_texts()]
    assert [s["text"] for s in sent] == texts and len(sent) == 2, sent
    assert sent[0]["kind"] == "question" and sent[0]["wamid"] == q_wamid
    assert sent[1]["wamid"] == r2["reply"]["wamid"] and sent[1]["text"] == r2["reply"]["text"]
    for s in sent:
        assert set(s) == {"kind", "text", "language", "wamid", "quoted_wamid", "ts"}
        assert s["language"] in ("en", "hi-Latn", "hi-Deva") and s["ts"]
    assert sent[0]["quoted_wamid"] == "wamid.TEST.1" and sent[1]["quoted_wamid"] == "wamid.TEST.2"
    # the stored record (decision_records row) carries it too, and reply['text'] etc. are unchanged
    row = w.db.one("SELECT record_json FROM decision_records WHERE incident_id=?", (r2["_iid"],))
    stored = json.loads(row["record_json"])["reply"]
    assert len(stored["sent"]) == 2 and {"text", "language", "wamid", "quoted_wamid"} <= set(stored)


def test_single_turn_record_lists_its_one_message(make_world):
    w = make_world(planner=plan_factory(action="raise_ticket", reply_text="", ticket_title="Assign fails"))
    r = w.say("ravi", "MH01EW6115 assign nahi ho rahi, error aa raha hai")
    assert [s["text"] for s in r["reply"]["sent"]] == [r["reply"]["text"]]
    assert r["reply"]["sent"][0]["kind"] == "reply"
