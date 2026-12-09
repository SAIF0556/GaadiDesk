"""Approval by chat, third review round: which quoted message may decide a hold.

Only the bot's own messages that name the hold decide it by quoting: the hold notice ('Ref act_...' line) and the
approval_unclear prompt (which ends with the same line). A reply that quotes any OTHER message of the held request (the
request itself, the requester's same-burst "wait, cancel", a second request in the same burst) decides nothing, whatever
it says: a listed approver gets the approval_unclear prompt, bound to the hold and showing its target and amount, so the
decision is then taken with that hold in view. Before the fix, an approver's 'approved' replying to the requester's own
same-burst "cancel" executed the hold (review repro e2e_burst_retraction2.py)."""

from __future__ import annotations

import pytest

from app.contracts.schemas import ProposedPortalAction
from app.policy import templates

from .conftest import is_unclear_prompt, plan_factory

D5_TEXT = "MH12QW4471 ka maintenance invoice ₹18,500 approve kar do, garage wait kar raha hai"


def _d5_world(make_world):
    return make_world(planner=plan_factory(action="hold_for_approval", reply_text="", proposed_portal_action=ProposedPortalAction(
        type="approve_maintenance_invoice", target_id="WO-311", amount_inr=18500, reason="invoice approval")))


def _nothing_decided(world, aid: str) -> None:
    assert world.approvals.get(aid).status == "PENDING"
    assert world.portal.writes == []
    assert not [a for a in world.audit("action.") if a["event"] in ("action.approved", "action.executed", "action.rejected")]


# ---------------------------------------------------------------- critical: the requester's own retraction, same burst
RETRACTIONS = [  # (world, request, the requester's second message a few seconds later, the approver's reply to it)
    ("rules", "DP40218 ko deactivate kar do please", "sorry wrong driver, cancel this", "approved"),
    ("rules", "deactivate driver DP40218 please", "wait, cancel. galti se bheja", "ok approved 👍"),
    ("rules", "deactivate driver DP40218", "no don't, he is back. cancel it", "approve"),
    ("d5", D5_TEXT, "sorry galat amount, cancel karo", "approved"),
    ("d5", D5_TEXT, "ruko, abhi approve mat karna", "ok approved"),
]


@pytest.mark.parametrize("kind, request_text, retraction, approver_text", RETRACTIONS)
def test_approved_replying_to_the_requesters_same_burst_retraction_decides_nothing(make_world, kind, request_text,
                                                                                    retraction, approver_text):
    w = _d5_world(make_world) if kind == "d5" else make_world()
    m1, m2 = w.burst("ravi", request_text, retraction)
    holds = w.holds_of(w.incident_of(m1))
    if not holds:  # the rules no longer hold a retracted request: then there is nothing an approver could decide
        rec = w.say("neha", approver_text, reply_to=m2)
        assert w.portal.writes == [] and rec["decision"]["rule_id"] != "APPROVAL_CHAT"
        return
    aid = holds[0].action_id
    assert w.incident_of(m2) == w.incident_of(m1)  # the retraction joined the request's incident
    rec = w.say("neha", approver_text, reply_to=m2)
    assert rec["decision"]["rule_id"] == "APPROVAL_CHAT"
    assert is_unclear_prompt(rec, aid), rec["reply"]  # asked again, with the hold (target, amount) in view
    _nothing_decided(w, aid)
    if kind == "rules":
        assert w.portal.driver("DP40218")["status"] == "active"


def test_a_decision_taken_on_the_prompt_after_quoting_a_retraction_is_the_approvers_own(world):
    """The prompt names the hold, so the approver decides it there: here she rejects, and nothing is written."""
    m1, m2 = world.burst("ravi", "deactivate driver DP40218 please", "wait, cancel. galti se bheja")
    holds = world.holds_of(world.incident_of(m1))
    if not holds:
        pytest.skip("the rules no longer hold a retracted request")
    aid = holds[0].action_id
    world.say("neha", "approved", reply_to=m2)
    rec = world.say("neha", "reject", reply_to=world.last_bot_wamid())
    assert rec["pending_action"]["action_id"] == aid and rec["pending_action"]["status"] == "REJECTED"
    assert world.portal.writes == [] and world.portal.driver("DP40218")["status"] == "active"


# ---------------------------------------------------------------- critical: a second request in the same burst
def test_approve_replying_to_a_second_request_in_the_burst_decides_nothing(world):
    """Ravi asks for DP40218 and then, in the same burst, for DP31244 too; only DP40218 is held. Neha's 'approve' to
    the DP31244 message used to deactivate DP40218 (review repro e2e_burst_second_target.py)."""
    m1, m2 = world.burst("ravi", "DP40218 ko deactivate kar do please", "aur DP31244 ko bhi deactivate karna hai")
    holds = world.holds_of(world.incident_of(m1))
    assert len(holds) == 1 and holds[0].args["target_id"] == "DP40218", holds
    aid = holds[0].action_id
    rec = world.say("neha", "approve", reply_to=m2)
    assert is_unclear_prompt(rec, aid), rec["reply"]
    assert rec["reply"]["text"].endswith("deactivate driver DP40218")  # the prompt shows which driver would go
    _nothing_decided(world, aid)
    assert world.portal.driver("DP40218")["status"] == "active" and world.portal.driver("DP31244")["status"] == "active"


def test_approve_naming_the_second_driver_replying_to_that_message_is_a_mismatch(world):
    m1, m2 = world.burst("ravi", "DP40218 ko deactivate kar do please", "aur DP31244 ko bhi deactivate karna hai")
    aid = world.holds_of(world.incident_of(m1))[0].action_id
    rec = world.say("neha", "approve DP31244", reply_to=m2)
    assert rec["reply"]["text"] == templates.render("approval_mismatch", rec["reply"]["language"])
    world.say("neha", "approve", reply_to=world.last_bot_wamid())  # the mismatch reply binds to no hold
    _nothing_decided(world, aid)


# ---------------------------------------------------------------- only the bot's notice (or its prompt) decides
@pytest.mark.parametrize("text", ["approve", "approve kar do", "reject", "cancel karo"])
def test_a_decision_replying_to_the_request_message_itself_is_asked_again_not_taken(world, text):
    hold = world.hold_deactivation()
    aid = hold["pending_action"]["action_id"]
    rec = world.say("neha", text, reply_to=hold["_wamid"])  # Ravi's request, not the bot's notice
    assert rec["decision"]["rule_id"] == "APPROVAL_CHAT"
    assert is_unclear_prompt(rec, aid), rec["reply"]
    _nothing_decided(world, aid)
    assert [a["event"] for a in world.audit("approval.unclear")] == ["approval.unclear"]


def test_then_approve_on_the_prompt_executes_exactly_once(world):
    hold = world.hold_deactivation()
    aid = hold["pending_action"]["action_id"]
    world.say("neha", "approve", reply_to=hold["_wamid"])
    prompt = world.last_bot_wamid()
    done = world.say("neha", "approve", reply_to=prompt)
    assert done["pending_action"]["action_id"] == aid and done["pending_action"]["status"] == "EXECUTED"
    again = world.say("neha", "approve", reply_to=prompt)
    assert again["reply"]["text"] == templates.render("already_decided", again["reply"]["language"])
    assert world.portal.writes == [("deactivate_driver", "DP40218")]


def test_naming_the_action_id_while_quoting_the_request_message_is_asked_again(world):
    """Quoting a message of the held request that is not its notice never decides, even with the act_ id typed."""
    hold = world.hold_deactivation()
    aid = hold["pending_action"]["action_id"]
    rec = world.say("neha", f"approve {aid}", reply_to=hold["_wamid"])
    assert is_unclear_prompt(rec, aid), rec["reply"]
    _nothing_decided(world, aid)


def test_naming_another_action_id_while_quoting_a_request_message_is_a_mismatch(world):
    a = world.hold_deactivation(dp="DP40218")
    b = world.hold_deactivation(dp="DP31244")
    rec = world.say("neha", f"approve {b['pending_action']['action_id']}", reply_to=a["_wamid"])
    assert rec["reply"]["text"] == templates.render("approval_mismatch", rec["reply"]["language"])
    _nothing_decided(world, a["pending_action"]["action_id"])
    _nothing_decided(world, b["pending_action"]["action_id"])


def test_the_hold_notice_still_decides_and_the_action_id_alone_still_decides(world):
    a = world.hold_deactivation(dp="DP40218")
    rec = world.say("neha", "approve", reply_to=a["reply"]["wamid"])
    assert rec["pending_action"]["status"] == "EXECUTED"
    b = world.hold_deactivation(dp="DP31244")
    rec = world.say("neha", f"reject {b['pending_action']['action_id']}")  # quotes nothing, names the act_ id
    assert rec["pending_action"]["status"] == "REJECTED"
    assert world.portal.writes == [("deactivate_driver", "DP40218")]


@pytest.mark.parametrize("who", ["sunita", "ravi"])  # a field agent, and the requester: neither is a listed approver
def test_a_non_approvers_decision_replying_to_the_request_message_is_refused_as_before(world, who):
    hold = world.hold_deactivation()
    rec = world.say(who, "approve", reply_to=hold["_wamid"])
    assert rec["reply"]["text"] == templates.render("not_approver", rec["reply"]["language"])
    _nothing_decided(world, hold["pending_action"]["action_id"])


def test_a_field_agents_report_replying_to_the_request_message_goes_through_triage(world):
    hold = world.hold_deactivation()
    rec = world.say("sunita", "mera bhi cancel button kaam nahi kar raha app mein", reply_to=hold["_wamid"])
    assert rec["decision"]["rule_id"] != "APPROVAL_CHAT"
    _nothing_decided(world, hold["pending_action"]["action_id"])
