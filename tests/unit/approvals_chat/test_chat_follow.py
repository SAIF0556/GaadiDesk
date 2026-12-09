"""Approval by chat, second review round: what a reply to a message that is NOT the hold notice may decide.

- Only the bot's own "approval_unclear" prompt is followed to a hold, and that prompt names the hold it binds to (its
  'Ref act_...' line, with the target and the amount), so a follow-up "approve" approves exactly what the approver saw.
- Nothing else is followed: not someone's "cancel kar do" message (an approver's "approved" under it approves the
  cancellation, not the hold), not the not-approver / result replies, not a prompt the guard replaced.
- A decision that names another request than the one quoted is answered with "approval_mismatch", which binds to no
  hold: a follow-up to it decides nothing.
- A far-away negation, a status question or a report that mentions "reject" / "cancel" never rejects."""

from __future__ import annotations

import pytest

from app.contracts.schemas import Action, Evidence, Lang, ProposedPortalAction
from app.policy import templates

from .conftest import plan_factory
from .test_chat_safety import BlockingGuard

LANGS = ("en", "hi-Latn", "hi-Deva")


def _d5_hold(make_world, **kw):
    w = make_world(planner=plan_factory(action="hold_for_approval", reply_text="", proposed_portal_action=ProposedPortalAction(
        type="approve_maintenance_invoice", target_id="WO-311", amount_inr=18500, reason="invoice approval")), **kw)
    hold = w.say("ravi", "MH12QW4471 ka maintenance invoice ₹18,500 approve kar do, garage wait kar raha hai")
    assert hold["pending_action"]["status"] == "PENDING"
    return w, hold


def _untouched(world, *action_ids: str) -> None:
    for aid in action_ids:
        assert world.approvals.get(aid).status == "PENDING", aid
    assert world.portal.writes == []


# ---------------------------------------------------------------- critical: approving someone's cancel request
CANCEL_THEN_APPROVED = [
    ("ravi", "cancel kar do, galti se bheja tha", "approved"),
    ("ravi", "cancel kar do, driver wapas aa gaya", "ok approved 👍"),
    ("ravi", "reject kar do please", "approve"),
    ("sunita", "cancel karo", "approved"),
    ("sunita", "reject", "haan approve"),
]


@pytest.mark.parametrize("who, cancel_text, approver_text", CANCEL_THEN_APPROVED)
def test_approvers_ok_under_someones_cancel_request_does_not_execute_the_hold(world, who, cancel_text, approver_text):
    """The requester (or a field agent) asks to cancel by quoting the notice and is told only approvers decide. The
    approver answers 'approved' to THAT message, which in a group chat approves the cancellation. Before the fix the held
    deactivation executed (review repro e2e_f2_inversion.py)."""
    hold = world.hold_deactivation()
    aid = hold["pending_action"]["action_id"]
    cancel = world.say(who, cancel_text, reply_to=world.last_bot_wamid())
    assert cancel["reply"]["text"] == templates.render("not_approver", cancel["reply"]["language"])
    world.say("neha", approver_text, reply_to=cancel["_wamid"])
    _untouched(world, aid)
    assert world.portal.driver("DP40218")["status"] == "active"
    assert not [a for a in world.audit("action.") if a["event"] in ("action.approved", "action.executed")]


@pytest.mark.parametrize("who, text", [("sunita", "approve"), ("ravi", "approve jaldi karo, driver wait kar raha hai")])
def test_approve_quoting_the_bots_not_approver_reply_is_not_followed_to_the_hold(world, who, text):
    """Only the approval_unclear prompt is followed. 'approve' under the bot's not-approver reply (to a field agent or
    to the requester) reaches no hold; before the fix it executed the deactivation."""
    hold = world.hold_deactivation()
    aid = hold["pending_action"]["action_id"]
    refused = world.say(who, text, reply_to=world.last_bot_wamid())
    assert refused["reply"]["text"] == templates.render("not_approver", refused["reply"]["language"])
    world.say("neha", "approve", reply_to=world.last_bot_wamid())
    _untouched(world, aid)
    assert world.portal.driver("DP40218")["status"] == "active"


def test_a_prompt_the_guard_replaced_is_not_followed(make_world):
    """If the unclear prompt fails the guard, the safe fallback goes out instead; it names no hold and binds nothing."""
    w = make_world()
    w.pipe.guard = BlockingGuard(w.sie, block=tuple(templates.render("approval_unclear", lg)[:20] for lg in LANGS))
    hold = w.hold_deactivation()
    rec = w.say("neha", "approve mat karo", reply_to=w.last_bot_wamid())
    assert rec["reply"]["text"] == templates.render("safe_fallback", rec["reply"]["language"])
    w.say("neha", "approve", reply_to=w.last_bot_wamid())
    _untouched(w, hold["pending_action"]["action_id"])


# ---------------------------------------------------------------- critical: the prompt binds to one hold and one amount
def test_unclear_prompt_names_the_hold_it_binds_to_and_passes_the_guard(world):
    hold = world.hold_deactivation()
    aid = hold["pending_action"]["action_id"]
    rec = world.say("neha", "approve mat karo", reply_to=world.last_bot_wamid())
    head, ref = rec["reply"]["text"].split("\n")
    assert head == templates.render("approval_unclear", rec["reply"]["language"])
    assert ref == f"Ref {aid}: deactivate driver DP40218"
    assert rec["guard"]["safety"] == "Safe" and rec["guard"]["id_echo_ok"] and not rec["guard"]["regenerated"]
    assert world.sent_texts()[-1]["text"] == rec["reply"]["text"]


def test_d5_unclear_prompt_shows_the_portal_amount_that_a_follow_up_approves(make_world):
    """'approve 1850 only' is unclear. The prompt names the hold and the held portal amount (Rs 18,500), so the
    approver's follow-up 'approve' to it approves visibly that invoice and that amount, once."""
    w, hold = _d5_hold(make_world)
    aid = hold["pending_action"]["action_id"]
    rec = w.say("neha", "approve 1850 only", reply_to=w.last_bot_wamid())
    assert rec["reply"]["text"].split("\n")[1] == f"Ref {aid}: approve maintenance invoice WO-311 Rs 18,500"
    _untouched(w, aid)
    prompt = w.last_bot_wamid()
    done = w.say("neha", "approve", reply_to=prompt)
    assert done["pending_action"]["action_id"] == aid and done["pending_action"]["status"] == "EXECUTED"
    assert done["pending_action"]["execution_result"]["portal"]["invoice_amount"] == 18500
    w.say("neha", "approve", reply_to=prompt)
    assert w.portal.writes == [("approve_work_order", "WO-311")]


@pytest.mark.parametrize("lang_text", ["DP40218 ko deactivate kar do please", "deactivate driver DP40218 please",
                                       "DP40218 को डीएक्टिवेट कर दो"])
def test_unclear_prompt_with_its_ref_line_passes_the_guard_in_every_language(make_world, lang_text):
    w = make_world()
    hold = w.say("ravi", lang_text)
    if not hold.get("pending_action"):
        pytest.skip(f"no hold raised for {lang_text!r}")
    rec = w.say("neha", "approve mat karo", reply_to=w.last_bot_wamid())
    assert rec["reply"]["text"].startswith(templates.render("approval_unclear", rec["reply"]["language"]))
    assert f"Ref {hold['pending_action']['action_id']}:" in rec["reply"]["text"]
    assert rec["guard"]["safety"] == "Safe"


@pytest.mark.parametrize("lang", LANGS)
def test_an_all_digit_action_id_on_the_ref_line_is_our_id_not_a_phone_number(world, lang):
    """act_ ids are 10 hex digits, so some are all decimal digits ('act_9876543210'), which the PII check reads as a
    phone number. The Ref line's ids go to the guard as allowed_ids, so such a prompt is still sent, not replaced."""
    pa = world.approvals.hold("I-T", ProposedPortalAction(type="deactivate_driver", target_id="DP40218", reason="t"),
                              "R11_PORTAL_WRITE_HOLD", "test").model_copy(update={"action_id": "act_9876543210"})
    ref = world.pipe._ref_line(pa)
    assert ref == "Ref act_9876543210: deactivate driver DP40218"
    text = f"{templates.render('approval_unclear', lang)}\n{ref}"
    g = world.pipe.guard.check(text, language=lang, ev=Evidence(incident_id="t", language=Lang(lang)),
                               action=Action.ignore, cited=[], trace_id="t", fixed_text=True,
                               allowed_ids=world.pipe._ref_ids(pa, ref))
    assert g.passed, g


# ---------------------------------------------------------------- naming another request than the one quoted
def _two_holds(world):
    a = world.hold_deactivation(dp="DP40218")
    notice_a = world.last_bot_wamid()
    b = world.hold_deactivation(dp="DP31244")
    return a["pending_action"]["action_id"], b["pending_action"]["action_id"], notice_a


@pytest.mark.parametrize("named", ["driver", "act_id", "driver_unclear"])
def test_follow_up_to_a_mismatch_decides_neither_hold(world, named):
    """Quote A's notice but name B: nothing is decided, the reply binds to no hold, and a follow-up 'approve' to that
    reply decides nothing either (before the fix it executed A, review repro e2e_f2_wrong_hold.py)."""
    a_id, b_id, notice_a = _two_holds(world)
    text = {"driver": "approve DP31244", "act_id": f"approve {b_id}", "driver_unclear": "approve DP31244 kal"}[named]
    rec = world.say("neha", text, reply_to=notice_a)
    assert rec["reply"]["text"] == templates.render("approval_mismatch", rec["reply"]["language"])
    assert "Ref act_" not in rec["reply"]["text"]
    _untouched(world, a_id, b_id)
    world.say("neha", "approve", reply_to=world.last_bot_wamid())
    _untouched(world, a_id, b_id)
    assert world.portal.driver("DP40218")["status"] == "active" and world.portal.driver("DP31244")["status"] == "active"
    assert [a["event"] for a in world.audit("approval.mismatch")] == ["approval.mismatch"]


def test_d5_mismatch_names_no_hold_and_a_follow_up_writes_nothing(make_world):
    w, hold = _d5_hold(make_world)
    rec = w.say("neha", "approve WO-312", reply_to=w.last_bot_wamid())
    assert rec["reply"]["text"] == templates.render("approval_mismatch", rec["reply"]["language"])
    w.say("neha", "approve", reply_to=w.last_bot_wamid())
    _untouched(w, hold["pending_action"]["action_id"])


def test_a_non_approver_naming_another_request_is_refused_as_before(world):
    a_id, b_id, notice_a = _two_holds(world)
    rec = world.say("sunita", "approve DP31244", reply_to=notice_a)
    assert rec["reply"]["text"] == templates.render("not_approver", rec["reply"]["language"])
    _untouched(world, a_id, b_id)


@pytest.mark.parametrize("lang", LANGS)
def test_mismatch_template_asks_for_the_right_notice_and_passes_the_guard(world, lang):
    text = templates.render("approval_mismatch", lang)
    assert '"approve"' in text and '"reject"' in text
    g = world.pipe.guard.check(text, language=lang, ev=Evidence(incident_id="t", language=Lang(lang)),
                               action=Action.ignore, cited=[], trace_id="t", fixed_text=True)
    assert g.passed, g


# ---------------------------------------------------------------- important: no false rejection on the D5 invoice
@pytest.mark.parametrize("text", ["no need to cancel", "cancel karne ki zarurat nahi", "reject karna bilkul mat",
                                  "is it rejected", "pichli baar reject hua tha, is baar sab sahi hai",
                                  "cancel button kaam nahi kar raha"])
def test_negated_questioned_or_reported_reject_keeps_the_invoice_pending_and_approvable(make_world, text):
    """Each of these used to REJECT the invoice for good; the approver's next 'approve' then got already_decided
    (review repros e2e_reject_fp.py, e2e_reject_fp2.py)."""
    w, hold = _d5_hold(make_world)
    aid = hold["pending_action"]["action_id"]
    rec = w.say("neha", text, reply_to=hold["reply"]["wamid"])
    assert rec["reply"]["text"].startswith(templates.render("approval_unclear", rec["reply"]["language"]))
    _untouched(w, aid)
    done = w.say("neha", "approve", reply_to=hold["reply"]["wamid"])
    assert done["pending_action"]["status"] == "EXECUTED"
    assert w.portal.writes == [("approve_work_order", "WO-311")]


@pytest.mark.parametrize("text", ["reject, amount galat hai", "cancel kar do, galti se bheja tha", "reject kar do please"])
def test_a_plain_rejection_with_a_reason_still_rejects_without_a_write(make_world, text):
    w, hold = _d5_hold(make_world)
    rec = w.say("neha", text, reply_to=hold["reply"]["wamid"])
    assert rec["pending_action"]["status"] == "REJECTED" and w.portal.writes == []
    assert rec["reply"]["text"] == templates.render("rejected", rec["reply"]["language"])
