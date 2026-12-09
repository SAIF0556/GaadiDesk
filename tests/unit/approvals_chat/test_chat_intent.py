"""Approval by chat: a negated or conditional "approve" never executes the held action (audit S2 / S2b)."""

from __future__ import annotations

import re

import pytest

from app.contracts.schemas import Action, Evidence, Lang, ProposedPortalAction
from app.policy import templates

from .conftest import is_unclear_prompt, plan_factory

NEGATED = ["approve mat karo", "abhi approve nahi karna", "not approved", "never approve this", "no, don't go ahead",
           "approve na karein", "मत approve करो", "approve karne se pehle driver se baat karo",
           "approve mat karo, pehle driver se baat karo"]


@pytest.mark.parametrize("text", NEGATED)
def test_negated_or_conditional_approval_changes_nothing_and_asks_again(world, text):
    hold = world.hold_deactivation()
    aid = hold["pending_action"]["action_id"]
    rec = world.say("neha", text, reply_to=world.last_bot_wamid())
    assert rec["decision"]["rule_id"] == "APPROVAL_CHAT"
    assert world.approvals.get(aid).status == "PENDING" and world.portal.writes == []
    assert world.portal.driver("DP40218")["status"] == "active"
    assert is_unclear_prompt(rec, aid), rec["reply"]
    assert rec["reply"]["quoted_wamid"] == rec["_wamid"]
    assert [a["event"] for a in world.audit("approval.unclear")] == ["approval.unclear"]


def test_reassignment_negated_in_hinglish_is_not_attempted(world):
    """S2: the reassignment used to be attempted (and FAILED) on 'approve mat karo'."""
    hold = world.say("ravi", "MH04GH8812 ko DP40218 ko assign kar do please")
    assert hold["pending_action"]["status"] == "PENDING"
    world.say("neha", "approve mat karo, pehle driver se baat karo", reply_to=world.last_bot_wamid())
    assert world.approvals.get(hold["pending_action"]["action_id"]).status == "PENDING" and world.portal.writes == []


def test_unclear_then_plain_approve_executes_exactly_once(world):
    hold = world.hold_deactivation()
    notice = world.last_bot_wamid()
    world.say("neha", "approve mat karo", reply_to=notice)
    rec = world.say("neha", "approve", reply_to=notice)
    assert rec["pending_action"]["status"] == "EXECUTED" and rec["pending_action"]["action_id"] == hold["pending_action"]["action_id"]
    assert rec["reply"]["text"] == templates.render("approved", rec["reply"]["language"])
    again = world.say("neha", "approve", reply_to=notice)
    assert again["reply"]["text"] == templates.render("already_decided", again["reply"]["language"])
    assert world.portal.writes == [("deactivate_driver", "DP40218")]


@pytest.mark.parametrize("text", ["approve", "approved", "approve kar do", "go ahead", "अप्रूव कर दो"])
def test_plain_approval_executes(world, text):
    hold = world.hold_deactivation()
    rec = world.say("neha", text, reply_to=world.last_bot_wamid())
    assert rec["pending_action"]["status"] == "EXECUTED", rec["reply"]
    assert rec["pending_action"]["action_id"] == hold["pending_action"]["action_id"]
    assert world.portal.writes == [("deactivate_driver", "DP40218")]


@pytest.mark.parametrize("text", ["reject", "don't approve", "रद्द करो"])
def test_explicit_reject_rejects_without_a_portal_write(world, text):
    hold = world.hold_deactivation()
    rec = world.say("neha", text, reply_to=world.last_bot_wamid())
    assert rec["pending_action"]["status"] == "REJECTED" and world.portal.writes == []
    assert world.approvals.get(hold["pending_action"]["action_id"]).decided_by == "ops_neha"


def test_unclear_from_a_non_approver_is_refused_not_asked_again(world):
    hold = world.hold_deactivation()
    rec = world.say("sunita", "approve mat karo", reply_to=world.last_bot_wamid())
    assert rec["reply"]["text"] == templates.render("not_approver", rec["reply"]["language"])
    assert world.approvals.get(hold["pending_action"]["action_id"]).status == "PENDING" and world.portal.writes == []


def test_unclear_template_exists_in_three_languages_and_asks_for_exact_words():
    for lang in ("en", "hi-Latn", "hi-Deva"):
        text = templates.render("approval_unclear", lang)
        assert '"approve"' in text and '"reject"' in text, (lang, text)
    assert "approval_unclear" in templates.kinds()


# ---------------------------------------------------------------- review F1: hedged approvals, end to end through chat
# Each of these used to execute the deactivation (review repro r1_mt.py): the parser approved unless it saw a listed hedge.
E2E_NOT_APPROVALS = ["approve mt karo", "approve ni karna", "approve matt karo", "approve rok do", "approve roko",
                     "approve kal", "approve tomorrow", "approve hold karo", "stop approve", "pause approve",
                     "approve band karo", "approve rehne do", "approve. ruk jao", "approve n", "अप्रूव रोक दो",
                     "not yet, approve later", "hold off approving", "approve except WO-311"]


@pytest.mark.parametrize("text", E2E_NOT_APPROVALS)
def test_hedged_approval_keeps_the_hold_pending_and_writes_nothing(world, text):
    hold = world.hold_deactivation()
    aid = hold["pending_action"]["action_id"]
    rec = world.say("neha", text, reply_to=world.last_bot_wamid())
    assert rec["decision"]["rule_id"] == "APPROVAL_CHAT"
    assert world.approvals.get(aid).status == "PENDING" and world.portal.writes == []
    assert world.portal.driver("DP40218")["status"] == "active"
    if "WO-311" in text:  # names a work order the held deactivation does not act on: the reply binds to no hold
        assert rec["reply"]["text"] == templates.render("approval_mismatch", rec["reply"]["language"])
    else:
        assert is_unclear_prompt(rec, aid), rec["reply"]


@pytest.mark.parametrize("text", ["do n't approve", "dnt approve"])
def test_spaced_or_shortened_dont_approve_rejects_without_a_write(world, text):
    hold = world.hold_deactivation()
    rec = world.say("neha", text, reply_to=world.last_bot_wamid())
    assert rec["pending_action"]["status"] == "REJECTED" and world.portal.writes == []
    assert world.approvals.get(hold["pending_action"]["action_id"]).status == "REJECTED"


def test_quoting_one_hold_while_naming_another_action_id_decides_nothing(world):
    """Quote the notice of hold A but name act_ id B: which one is meant is unclear, so neither is decided."""
    a = world.hold_deactivation(dp="DP40218")
    notice_a = world.last_bot_wamid()
    b = world.hold_deactivation(dp="DP31244")
    a_id, b_id = a["pending_action"]["action_id"], b["pending_action"]["action_id"]
    rec = world.say("neha", f"approve {b_id}", reply_to=notice_a)
    assert rec["reply"]["text"] == templates.render("approval_mismatch", rec["reply"]["language"])
    assert world.approvals.get(a_id).status == "PENDING" and world.approvals.get(b_id).status == "PENDING"
    assert world.portal.writes == []


def test_approval_naming_another_driver_than_the_held_one_decides_nothing(world):
    hold = world.hold_deactivation(dp="DP40218")
    rec = world.say("neha", "approve DP31244", reply_to=world.last_bot_wamid())
    assert rec["reply"]["text"] == templates.render("approval_mismatch", rec["reply"]["language"])
    assert world.approvals.get(hold["pending_action"]["action_id"]).status == "PENDING" and world.portal.writes == []


def test_approval_naming_the_held_driver_executes(world):
    hold = world.hold_deactivation(dp="DP40218")
    rec = world.say("neha", "approve DP40218", reply_to=world.last_bot_wamid())
    assert rec["pending_action"]["status"] == "EXECUTED"
    assert rec["pending_action"]["action_id"] == hold["pending_action"]["action_id"]
    assert world.portal.writes == [("deactivate_driver", "DP40218")]


# ---------------------------------------------------------------- review F2: replying to the bot's "unclear" message
def _unclear_then(world, requester: str = "ravi") -> tuple[str, str]:
    hold = world.hold_deactivation(who=requester)
    world.say("neha", "approve mat karo abhi", reply_to=world.last_bot_wamid())
    return hold["pending_action"]["action_id"], world.last_bot_wamid()


def test_approve_quoting_the_unclear_message_executes_the_hold_exactly_once(world):
    aid, unclear = _unclear_then(world)
    assert world.sent_texts()[-1]["text"].split("\n")[0] in {templates.render("approval_unclear", lg) for lg in ("en", "hi-Latn", "hi-Deva")}
    assert world.sent_texts()[-1]["text"].split("\n")[1].startswith(f"Ref {aid}:")
    rec = world.say("neha", "approve", reply_to=unclear)
    assert rec["decision"]["rule_id"] == "APPROVAL_CHAT"
    assert rec["pending_action"]["action_id"] == aid and rec["pending_action"]["status"] == "EXECUTED"
    assert rec["reply"]["text"] == templates.render("approved", rec["reply"]["language"])
    again = world.say("neha", "approve", reply_to=unclear)
    assert again["reply"]["text"] == templates.render("already_decided", again["reply"]["language"])
    assert world.portal.writes == [("deactivate_driver", "DP40218")]


def test_hedged_reply_to_the_unclear_message_is_asked_again(world):
    aid, unclear = _unclear_then(world)
    rec = world.say("neha", "approve kal", reply_to=unclear)
    assert is_unclear_prompt(rec, aid), rec["reply"]
    assert world.approvals.get(aid).status == "PENDING" and world.portal.writes == []


@pytest.mark.parametrize("who", ["sunita", "ravi"])  # ravi is the requester; neither is a listed approver
def test_non_approver_quoting_the_unclear_message_is_refused(world, who):
    aid, unclear = _unclear_then(world)
    rec = world.say(who, "approve", reply_to=unclear)
    assert rec["reply"]["text"] == templates.render("not_approver", rec["reply"]["language"])
    assert world.approvals.get(aid).status == "PENDING" and world.portal.writes == []


def test_requester_quoting_the_unclear_message_cannot_approve_her_own_request(world):
    aid, unclear = _unclear_then(world, requester="neha")
    rec = world.say("neha", "approve", reply_to=unclear)
    assert rec["reply"]["text"] == templates.render("self_approval", rec["reply"]["language"])
    assert world.approvals.get(aid).status == "PENDING" and world.portal.writes == []


# ---------------------------------------------------------------- review F3: a bug report that quotes the hold notice
def test_field_agents_bug_report_quoting_the_hold_notice_goes_through_triage(world):
    hold = world.hold_deactivation()
    rec = world.say("sunita", "cancel button kaam nahi kar raha app mein", reply_to=world.last_bot_wamid())
    assert rec["decision"]["rule_id"] != "APPROVAL_CHAT"
    assert rec["reply"]["text"] != templates.render("not_approver", rec["reply"]["language"])
    assert world.approvals.get(hold["pending_action"]["action_id"]).status == "PENDING" and world.portal.writes == []


def test_field_agents_bug_report_with_a_plate_quoting_the_hold_notice_is_ticketed(world):
    hold = world.hold_deactivation()
    rec = world.say("sunita", "MH04GH8812 ki trip cancel nahi ho rahi, cancel button kaam nahi kar raha",
                    reply_to=world.last_bot_wamid())
    assert rec["decision"]["rule_id"] != "APPROVAL_CHAT"
    assert rec["ticket"] and rec["ticket"]["ticket_id"]
    assert world.approvals.get(hold["pending_action"]["action_id"]).status == "PENDING"


@pytest.mark.parametrize("text", ["reject", "cancel karo", "approve kar do"])
def test_plain_decision_attempt_by_a_non_approver_is_still_refused(world, text):
    hold = world.hold_deactivation()
    rec = world.say("sunita", text, reply_to=world.last_bot_wamid())
    assert rec["decision"]["rule_id"] == "APPROVAL_CHAT"
    assert rec["reply"]["text"] == templates.render("not_approver", rec["reply"]["language"])
    assert world.approvals.get(hold["pending_action"]["action_id"]).status == "PENDING" and world.portal.writes == []


# ---------------------------------------------------------------- review F4: no template promises an approval
@pytest.mark.parametrize("lang", ["en", "hi-Latn", "hi-Deva"])
def test_self_approval_reply_does_not_promise_that_someone_will_approve(world, lang):
    text = templates.render("self_approval", lang)
    assert not re.search(r"approve karega|अप्रूव करेगा|will approve|has to approve", text, re.IGNORECASE), text
    g = world.pipe.guard.check(text, language=lang, ev=Evidence(incident_id="t", language=Lang(lang)),
                               action=Action.ignore, cited=[], trace_id="t", fixed_text=True)
    assert g.passed, g


# ---------------------------------------------------------------- ids named in a decision must name the held action
def _d5_hold(make_world):
    w = make_world(planner=plan_factory(action="hold_for_approval", reply_text="", proposed_portal_action=ProposedPortalAction(
        type="approve_maintenance_invoice", target_id="WO-311", amount_inr=18500, reason="invoice approval")))
    hold = w.say("ravi", "MH12QW4471 ka maintenance invoice ₹18,500 approve kar do, garage wait kar raha hai")
    assert hold["pending_action"]["status"] == "PENDING"
    return w, hold


@pytest.mark.parametrize("text", ["approve WO-311", "approve MH12QW4471", "approve WO-311 ✅", "approve kar do"])
def test_d5_approval_naming_the_work_order_or_its_vehicle_executes_once(make_world, text):
    w, hold = _d5_hold(make_world)
    notice = w.last_bot_wamid()
    rec = w.say("neha", text, reply_to=notice)
    assert rec["pending_action"]["status"] == "EXECUTED", rec["reply"]
    assert rec["pending_action"]["action_id"] == hold["pending_action"]["action_id"]
    w.say("neha", text, reply_to=notice)
    assert w.portal.writes == [("approve_work_order", "WO-311")]


@pytest.mark.parametrize("text", ["approve WO-312", "approve MH31DE9087", "approve DP40218"])
def test_d5_approval_naming_another_work_order_vehicle_or_driver_decides_nothing(make_world, text):
    w, hold = _d5_hold(make_world)
    rec = w.say("neha", text, reply_to=w.last_bot_wamid())
    assert rec["reply"]["text"] == templates.render("approval_mismatch", rec["reply"]["language"])
    assert w.approvals.get(hold["pending_action"]["action_id"]).status == "PENDING" and w.portal.writes == []


# ---------------------------------------------------------------- review F3: who stays on the approval path
def test_requesters_nudge_quoting_her_own_hold_notice_is_answered_not_triaged(world):
    """The requester (a field agent, not an approver) quoting her own notice stays on the approval path, as the review
    suggested: she is told only ops approvers decide, nothing changes and no second hold is raised."""
    hold = world.hold_deactivation(who="ravi")
    rec = world.say("ravi", "approve jaldi karo, driver wait kar raha hai", reply_to=world.last_bot_wamid())
    assert rec["decision"]["rule_id"] == "APPROVAL_CHAT"
    assert rec["reply"]["text"] == templates.render("not_approver", rec["reply"]["language"])
    assert world.approvals.get(hold["pending_action"]["action_id"]).status == "PENDING" and world.portal.writes == []
    assert len(world.approvals.list()) == 1


def test_approvers_free_text_quoting_the_notice_is_asked_again_not_decided(world):
    hold = world.hold_deactivation()
    rec = world.say("neha", "approve button kaam nahi kar raha", reply_to=world.last_bot_wamid())
    assert is_unclear_prompt(rec, hold["pending_action"]["action_id"]), rec["reply"]
    assert world.approvals.get(hold["pending_action"]["action_id"]).status == "PENDING" and world.portal.writes == []


@pytest.mark.parametrize("lang", ["en", "hi-Latn", "hi-Deva"])
@pytest.mark.parametrize("kind", ["approval_unclear", "approval_mismatch", "self_approval", "hold_expired", "not_approver",
                                  "approved", "rejected", "approval_failed", "already_decided"])
def test_every_approval_reply_template_passes_the_guard(world, kind, lang):
    text = templates.render(kind, lang)
    g = world.pipe.guard.check(text, language=lang, ev=Evidence(incident_id="t", language=Lang(lang)),
                               action=Action.ignore, cited=[], trace_id="t", fixed_text=True)
    assert g.passed, (kind, lang, g)
