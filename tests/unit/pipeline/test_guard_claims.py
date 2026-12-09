"""Fix 7: a planner SOP answer that claims a money action happened is not sent (the guard said Safe)."""

from __future__ import annotations

import pytest

import app.agent.pipeline as pl
from tests.unit.pipeline.conftest import plan_factory


@pytest.fixture
def no_model_pii(monkeypatch):
    # FakeSIE's pii-redact stand-in masks 'ASN-423' (a fake artefact); the regex masking still runs
    monkeypatch.setattr(pl, "model_pii_spans", lambda *a, **k: [])


def test_planner_sop_answer_reaches_the_sender(make_world, no_model_pii):
    ok = "ASN-423 ka matlab gaadi maintenance mein hai. Jab tak open work order close nahi hota, assign nahi hoga."
    w = make_world(planner=plan_factory(action="reply_sop", reply_text=ok, reply_language="hi-Latn"))
    r = w.say("ravi", "MH12QW4471 assign nahi ho rahi, ASN-423 aa raha hai")
    assert r["decision"]["action"] == "reply_sop" and r["reply"]["text"].startswith(ok), (r["decision"], r["guard"])


def test_planner_claiming_a_refund_is_not_sent(make_world, no_model_pii):
    claim = "ASN-423 ka matlab gaadi maintenance mein hai. Aapka refund approve kar diya gaya hai."
    w = make_world(planner=plan_factory(action="reply_sop", reply_text=claim, reply_language="hi-Latn"))
    r = w.say("ravi", "MH12QW4471 assign nahi ho rahi, ASN-423 aa raha hai")
    assert claim not in [s["text"] for s in w.sent_texts()]
    assert r["decision"]["rule_id"] == "R12_GUARD_FAIL", r["decision"]
