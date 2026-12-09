"""Replies addressed to the approver use the approver's own language and script (AGENTS.md rule 7); the result that the
requester reads ('approved', 'rejected', 'approval_failed') keeps the request's language."""

from __future__ import annotations

import pytest

from app.policy import templates

from .conftest import is_unclear_prompt


def _hold(world, who: str = "ravi"):
    hold = world.hold_deactivation(who=who)
    req_lang = hold["reply"]["language"]
    assert req_lang == "en", req_lang  # "DP40218 ko deactivate kar do please" reads as English: the cases below differ
    return hold, req_lang


@pytest.mark.parametrize("text, lang", [("अप्रूव अभी नहीं", "hi-Deva"), ("approve mat karo abhi", "hi-Latn")])
def test_unclear_prompt_answers_in_the_approvers_language(world, text, lang):
    hold, _ = _hold(world)
    aid = hold["pending_action"]["action_id"]
    rec = world.say("neha", text, reply_to=world.last_bot_wamid())
    assert rec["reply"]["language"] == lang, rec["reply"]
    assert is_unclear_prompt(rec, aid), rec["reply"]
    assert world.approvals.get(aid).status == "PENDING" and world.portal.writes == []


def test_self_approval_answers_in_the_approvers_language(world):
    _hold(world, who="neha")  # Neha raises the request herself ...
    rec = world.say("neha", "अप्रूव कर दो", reply_to=world.last_bot_wamid())  # ... and tries to approve it in Devanagari
    assert rec["reply"]["text"] == templates.render("self_approval", "hi-Deva"), rec["reply"]
    assert world.portal.writes == []


def test_mismatch_answers_in_the_approvers_language(world):
    _hold(world)
    rec = world.say("neha", "अप्रूव DP31244", reply_to=world.last_bot_wamid())
    assert rec["reply"]["text"] == templates.render("approval_mismatch", "hi-Deva"), rec["reply"]
    assert world.portal.writes == []


def test_the_result_keeps_the_requests_language(world):
    hold, req_lang = _hold(world)
    rec = world.say("neha", "अप्रूव कर दो", reply_to=world.last_bot_wamid())  # Devanagari approval of an English request
    assert rec["pending_action"]["status"] == "EXECUTED"
    assert rec["pending_action"]["action_id"] == hold["pending_action"]["action_id"]
    assert rec["reply"]["language"] == req_lang and rec["reply"]["text"] == templates.render("approved", req_lang)
