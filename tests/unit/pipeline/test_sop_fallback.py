"""Fix 8: with the planner down, an SOP answer quotes the passage without the English 'title > heading' path, in the
sender's language when the SOP has a quick answer in it, in at most 4 lines."""

from __future__ import annotations

import pytest

import app.agent.pipeline as pl


@pytest.fixture
def no_model_pii(monkeypatch):
    monkeypatch.setattr(pl, "model_pii_spans", lambda *a, **k: [])  # FakeSIE's pii stand-in masks 'ASN-423'


def _lines(t):
    return [x for x in t.splitlines() if x.strip()]


def test_hinglish_sender_gets_the_hinglish_quick_answer(make_world, no_model_pii):
    w = make_world()
    r = w.say("ravi", "MH12QW4471 assign nahi ho rahi, ASN-423 aa raha hai")
    assert r["decision"]["action"] == "reply_sop", r["decision"]
    text = r["reply"]["text"]
    assert " > " not in text and "Quick answer" not in text, text
    assert text.startswith("ASN-423 ka matlab"), text
    assert len(_lines(text)) <= 4 and r["guard"]["language_ok"] and r["guard"]["grounding_ok"]
    assert r["reply"]["language"] == "hi-Latn"


def test_english_sender_gets_an_english_passage_without_the_heading_path(make_world, no_model_pii):
    w = make_world()
    r = w.say("ravi", "Vehicle MH12QW4471 cannot be assigned, the portal shows ASN-423")
    assert r["decision"]["action"] == "reply_sop", r["decision"]
    text = r["reply"]["text"]
    assert " > " not in text and "Quick answer" not in text, text
    assert "ka matlab" not in text  # not the Hinglish paragraph
    assert text.startswith("ASN-423"), text  # the section about this error code, not the generic list
    assert len(_lines(text)) <= 4 and r["guard"]["language_ok"] and r["guard"]["grounding_ok"]
    assert r["decision"]["rule_id"] != "R12_GUARD_FAIL"


# ---- fix 9: SOP answers carry a short source line, in all three reply languages -------------------------------------
def test_source_line_on_fallback_answers(make_world, no_model_pii):
    w = make_world()
    r = w.say("ravi", "MH12QW4471 assign nahi ho rahi, ASN-423 aa raha hai")
    lines = _lines(r["reply"]["text"])
    assert lines[-1] == "Source: SOP-ASN-03 §4" and len(lines) <= 4 and r["guard"]["grounding_ok"], r["reply"]["text"]
    r = w.say("sunita", "Vehicle MH12QW4471 cannot be assigned, the portal shows ASN-423")
    lines = _lines(r["reply"]["text"])
    assert lines[-1] == "Source: SOP-ASN-03 §2" and len(lines) <= 4 and r["decision"]["rule_id"] == "R05_KNOWN_USER_ERROR"


def test_source_line_on_a_devanagari_planner_answer(make_world, no_model_pii):
    from tests.unit.pipeline.conftest import plan_factory

    body = "ASN-423 का मतलब है गाड़ी मेंटेनेंस में है, यह बग नहीं है। वर्क ऑर्डर बंद होने के बाद ही असाइन होगी।"
    w = make_world(planner=plan_factory(action="reply_sop", reply_text=body, reply_language="hi-Deva"))
    r = w.say("sunita", "MH12QW4471 असाइन नहीं हो रही, ASN-423 आ रहा है")
    assert r["decision"]["action"] == "reply_sop", (r["decision"], r["guard"])
    assert r["reply"]["text"].startswith(body) and _lines(r["reply"]["text"])[-1].startswith("स्रोत: SOP-ASN-03 §")
    assert r["guard"]["language_ok"] and r["guard"]["id_echo_ok"] and r["guard"]["grounding_ok"]
