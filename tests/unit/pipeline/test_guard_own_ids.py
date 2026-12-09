"""Fix 1: our own ticket id in a fixed ticket reply must not fail the guard's ID-echo check."""

from __future__ import annotations

from tests.unit.pipeline.conftest import plan_factory


def test_payments_ticket_reply_keeps_its_ticket_id(make_world):
    w = make_world(planner=plan_factory(action="raise_ticket", reply_text="", ticket_title="Payout screen shows wrong amount"))
    r = w.say("ravi", "DP10477 ka payout settlement screen pe wrong amount shown, error aa raha hai")
    assert r["ticket"]["ticket_id"].startswith("PY-"), r["ticket"]
    assert r["decision"]["rule_id"] != "R12_GUARD_FAIL", r["decision"]["explanation"]
    assert r["guard"]["id_echo_ok"], r["guard"]
    assert r["ticket"]["ticket_id"] in r["reply"]["text"]
