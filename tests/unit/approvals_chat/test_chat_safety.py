"""Approval by chat and by dashboard, end to end on FakeSIE: the compliance-audit findings S3 (misroute), S5 (maker =
checker, stale holds), S10 (amount binding), S11 (unmasked approver text) and "every outgoing message is guarded"."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from app.contracts.schemas import GuardResult, InboundMessage, MsgType, ProposedPortalAction
from app.policy import templates
from app.policy.reply_guard import ReplyGuard

from .conftest import GROUP, PEOPLE, plan_factory


# ---------------------------------------------------------------- S3: naming the plate is not an approval
def test_field_agents_bug_report_naming_the_held_driver_with_cancel_is_ticketed_not_swallowed(world):
    hold = world.hold_deactivation()
    rec = world.say("sunita", "DP40218 ki trip cancel nahi ho rahi, error aa raha hai")
    assert rec["decision"]["rule_id"] != "APPROVAL_CHAT"
    assert rec["ticket"] and rec["ticket"]["ticket_id"]
    assert world.approvals.get(hold["pending_action"]["action_id"]).status == "PENDING"


def test_approvers_unrelated_message_with_cancel_does_not_reject_the_hold(world):
    hold = world.hold_deactivation()
    rec = world.say("neha", "DP40218 ka booking cancel ho gaya tha kal, uska status check karo")
    assert rec["decision"]["rule_id"] != "APPROVAL_CHAT"
    assert world.approvals.get(hold["pending_action"]["action_id"]).status == "PENDING" and world.portal.writes == []


def test_approve_naming_only_the_target_is_not_claimed(world):
    hold = world.hold_deactivation()
    rec = world.say("neha", "approve DP40218")
    assert rec["decision"]["rule_id"] != "APPROVAL_CHAT"
    assert world.approvals.get(hold["pending_action"]["action_id"]).status == "PENDING" and world.portal.writes == []


def test_naming_the_action_id_without_quoting_still_works(world):
    hold = world.hold_deactivation()
    aid = hold["pending_action"]["action_id"]
    rec = world.say("neha", f"reject {aid}")
    assert rec["decision"]["rule_id"] == "APPROVAL_CHAT" and rec["pending_action"]["status"] == "REJECTED"


# ---------------------------------------------------------------- S5: maker = checker, stale holds
def test_approver_cannot_approve_her_own_request_but_can_withdraw_it(world):
    hold = world.hold_deactivation(who="neha")
    aid = hold["pending_action"]["action_id"]
    notice = world.last_bot_wamid()
    rec = world.say("neha", "approve", reply_to=notice)
    assert rec["reply"]["text"] == templates.render("self_approval", rec["reply"]["language"])
    assert world.approvals.get(aid).status == "PENDING" and world.portal.writes == []
    assert [a["event"] for a in world.audit("approval.denied_self")] == ["approval.denied_self_approval"]
    rec = world.say("neha", "reject", reply_to=notice)
    assert rec["pending_action"]["status"] == "REJECTED" and world.portal.writes == []


def test_stale_hold_expires_on_approval_and_asks_to_raise_again(world):
    hold = world.hold_deactivation()
    aid = hold["pending_action"]["action_id"]
    old = (datetime.now(UTC) - timedelta(days=30)).isoformat()
    world.db.execute("UPDATE pending_actions SET created_at=? WHERE action_id=?", (old, aid))
    rec = world.say("neha", "approve", reply_to=world.last_bot_wamid())
    assert rec["reply"]["text"] == templates.render("hold_expired", rec["reply"]["language"])
    assert rec["pending_action"]["status"] == "EXPIRED" and world.approvals.get(aid).status == "EXPIRED"
    assert world.portal.writes == [] and world.portal.driver("DP40218")["status"] == "active"
    assert world.audit("action.expired")
    assert world.approvals.list(status="PENDING") == []


# ---------------------------------------------------------------- S10: the approver sees what the portal executes
D5_TEXT = "MH12QW4471 ka maintenance invoice ₹18,500 approve kar do, garage wait kar raha hai"


def _invoice_world(make_world, claimed: float):
    return make_world(planner=plan_factory(action="hold_for_approval", reply_text="", proposed_portal_action=ProposedPortalAction(
        type="approve_maintenance_invoice", target_id="WO-311", amount_inr=claimed, reason="invoice approval")))


def test_hold_notice_shows_the_portal_invoice_amount_not_the_planners(make_world):
    w = _invoice_world(make_world, 1850)
    hold = w.say("ravi", "MH12QW4471 ka maintenance invoice approve kar do")
    pa = hold["pending_action"]
    assert pa["amount_inr"] == 18500 and pa["args"]["claimed_amount_inr"] == 1850 and pa["args"]["wo_id"] == "WO-311"
    assert "Rs 18,500" in hold["reply"]["text"] and "1,850" not in hold["reply"]["text"]
    rec = w.say("neha", "approve", reply_to=w.last_bot_wamid())
    assert rec["pending_action"]["status"] == "EXECUTED"
    assert rec["pending_action"]["execution_result"]["portal"]["invoice_amount"] == 18500


def test_invoice_changed_after_the_hold_is_not_approved(make_world):
    w = _invoice_world(make_world, 18500)
    hold = w.say("ravi", D5_TEXT)
    assert hold["pending_action"]["amount_inr"] == 18500
    w.mocks.state.portal.execute("UPDATE work_orders SET invoice_amount=? WHERE wo_id=?", (85000, "WO-311"))
    rec = w.say("neha", "approve", reply_to=w.last_bot_wamid())
    assert rec["pending_action"]["status"] == "FAILED"
    assert rec["pending_action"]["execution_result"]["error"] == "amount changed since the hold"
    assert w.portal.writes == [] and rec["reply"]["text"] == templates.render("approval_failed", rec["reply"]["language"])


def test_demo_d5_quoted_approve_executes_the_invoice_exactly_once(make_world):
    w = _invoice_world(make_world, 18500)
    hold = w.say("ravi", D5_TEXT)
    assert hold["pending_action"]["status"] == "PENDING" and "Rs 18,500" in hold["reply"]["text"]
    notice = w.last_bot_wamid()
    rec = w.say("neha", "approve WO-311", reply_to=notice)
    assert rec["pending_action"]["status"] == "EXECUTED" and rec["guard"]["safety"] == "Safe"
    w.say("neha", "approve WO-311", reply_to=notice)
    assert w.portal.writes == [("approve_work_order", "WO-311")]


# ---------------------------------------------------------------- S11: approver free text is masked
def test_reject_reason_with_a_phone_number_is_masked_in_audit_and_result(world):
    world.hold_deactivation()
    rec = world.say("neha", "reject, driver ka phone 9876543210 hai, pehle usse baat karo", reply_to=world.last_bot_wamid())
    assert rec["pending_action"]["status"] == "REJECTED"
    assert "9876543210" not in json.dumps(rec["pending_action"]["execution_result"])
    assert all("9876543210" not in (a["payload_json"] or "") for a in world.audit())


# ---------------------------------------------------------------- every outgoing message is guarded
class BlockingGuard(ReplyGuard):
    """The real guard, except that texts containing any of `block` come back Unsafe."""

    def __init__(self, sie, block: tuple[str, ...] = (), unreachable: bool = False):
        super().__init__(sie)
        self.block, self.unreachable, self.seen = block, unreachable, []

    def check(self, text, **kw):
        self.seen.append(text)
        g = super().check(text, **kw)
        if any(b in text for b in self.block):
            return GuardResult(safety="Unsafe", detail="test: blocked")
        if self.unreachable:
            return g.model_copy(update={"safety": "invalid_guard_verdict", "detail": "test: guard model down"})
        return g


def _guarded_world(make_world, **kw):
    w = make_world()
    w.pipe.guard = BlockingGuard(w.sie, **kw)
    return w


def test_approval_chat_reply_is_guarded_and_recorded(world):
    world.hold_deactivation()
    rec = world.say("neha", "approve", reply_to=world.last_bot_wamid())
    assert rec["guard"] and rec["guard"]["safety"] == "Safe" and rec["guard"]["used_template"]
    assert world.guard_spans(rec["_iid"]) == 1


def test_approval_reply_failing_the_guard_falls_back_to_the_safe_template(make_world):
    w = _guarded_world(make_world, block=("processed",))  # the "approved" template ends "...has been processed."
    w.hold_deactivation()
    rec = w.say("neha", "approve", reply_to=w.last_bot_wamid())
    assert rec["pending_action"]["status"] == "EXECUTED"
    assert rec["reply"]["text"] == templates.render("safe_fallback", rec["reply"]["language"])
    assert rec["guard"]["regenerated"] and w.audit("reply.replaced")
    assert all("processed" not in s["text"] for s in w.sent_texts())


def test_nothing_is_sent_when_even_the_fallback_fails_the_guard(make_world):
    w = _guarded_world(make_world, block=("processed", "Thanks for the details", "shukriya", "शुक्रिया"))
    w.hold_deactivation()
    n_before = len(w.sent_texts())
    rec = w.say("neha", "approve", reply_to=w.last_bot_wamid())
    assert rec["pending_action"]["status"] == "EXECUTED" and rec["reply"] is None
    assert len(w.sent_texts()) == n_before and w.audit("reply.blocked")
    assert "guard.blocked" in rec["degraded"]


def test_guard_model_unreachable_still_sends_the_fixed_template_and_says_so(make_world):
    w = _guarded_world(make_world)
    w.hold_deactivation()
    w.pipe.guard.unreachable = True
    rec = w.say("neha", "approve", reply_to=w.last_bot_wamid())
    assert rec["reply"]["text"] == templates.render("approved", rec["reply"]["language"])
    assert "guard.unavailable_template_sent" in rec["degraded"]


def _ingest_only(w, who: str, text: str) -> str:
    bsuid, phone, name, role = PEOPLE[who]
    m = InboundMessage(provider="simulator", wamid="wamid.FAILSAFE.1", chat_id=GROUP, chat_type="group", sender_id=bsuid,
                       sender_phone=phone, sender_name=name, sender_role=role, ts=w.t, type=MsgType.text, text=text)
    w.svc.ingest([m])
    return w.db.one("SELECT incident_id FROM messages WHERE wamid=?", ("wamid.FAILSAFE.1",))["incident_id"]


def test_fail_safe_notice_is_guarded(world):
    iid = _ingest_only(world, "ravi", "portal crash ho gaya")
    world.pipe.fail_safe(iid, RuntimeError("boom"))
    assert world.guard_spans(iid) == 1
    assert world.sent_texts()[-1]["wamid"] and world.audit("pipeline.fail_safe")


def test_fail_safe_sends_nothing_when_the_guard_blocks(make_world):
    w = _guarded_world(make_world, block=("Thanks for the details", "shukriya", "शुक्रिया"))
    iid = _ingest_only(w, "ravi", "portal crash ho gaya")
    w.pipe.fail_safe(iid, RuntimeError("boom"))
    assert w.sent_texts() == [] and w.audit("reply.blocked")


def test_dashboard_decision_notice_is_guarded_and_gets_a_decision_record(world):
    hold = world.hold_deactivation()
    aid = hold["pending_action"]["action_id"]
    pa = world.approvals.approve(aid, "ops_neha", note="ok from the dashboard")
    rec = world.pipe.notify_ui_decision(pa)
    key = f"{hold['_iid']}-UI-{aid}"
    assert rec is not None and rec.incident_id == key and world.record(key)["decision"]["rule_id"] == "APPROVAL_UI"
    assert rec.guard is not None and rec.guard.passed and rec.pending_action.status == "EXECUTED"
    assert rec.reply["text"] == templates.render("approved", rec.reply["language"])
    assert world.guard_spans(key) == 1
    assert world.record(hold["_iid"])["decision"]["rule_id"] != "APPROVAL_UI"  # the hold's own record is kept


def test_dashboard_decision_record_lists_the_message_it_sent(world):
    """Review F5: the notice goes out under the hold's incident, the record is keyed '<incident>-UI-<action_id>'; the
    record's reply.sent must list the notice actually sent, and only that: the hold notice belongs to the hold's record."""
    hold = world.hold_deactivation()
    aid = hold["pending_action"]["action_id"]
    hold_notice = hold["reply"]["wamid"]
    rec = world.pipe.notify_ui_decision(world.approvals.reject(aid, "ops_neha", reason="not now"))
    key = f"{hold['_iid']}-UI-{aid}"
    for reply in (rec.reply, world.record(key)["reply"]):
        assert reply["text"] == templates.render("rejected", reply["language"])
        assert [(s["wamid"], s["text"], s["kind"]) for s in reply["sent"]] == [(reply["wamid"], reply["text"],
                                                                                 "approval_result")]
        assert hold_notice and hold_notice not in {s["wamid"] for s in reply["sent"]}
    assert hold_notice in {s["wamid"] for s in world.record(hold["_iid"])["reply"]["sent"]}  # the hold's record keeps it
