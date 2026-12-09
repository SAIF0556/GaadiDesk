from __future__ import annotations

import json
import threading
from datetime import UTC, datetime, timedelta

import pytest

from app.contracts.schemas import ProposedPortalAction, RiskTier
from app.db import Database
from app.policy.approvals import (
    ActionNotFound,
    AlreadyDecided,
    ApprovalError,
    ApprovalService,
    HoldExpired,
    NotApprover,
    SelfApprovalRefused,
)

APPROVERS = {"approvers": [{"id": "ops_neha", "name": "Neha", "bsuid": "IN.NEHA0001", "phone": "919800000001"}]}


# the portal's work orders: WO-7 is invoiced at Rs 8,200; MH12AB1234's open WO-42 too
WORK_ORDERS = ({"wo_id": "WO-42", "vehicle_reg": "MH12AB1234", "status": "open", "invoice_amount": 8200},
               {"wo_id": "WO-7", "vehicle_reg": "KA01AB0007", "status": "open", "invoice_amount": 8200})


class FakePortal:
    def __init__(self, fail=False):
        self.calls: list[tuple] = []
        self.fail = fail
        self.lock = threading.Lock()
        self.wos = [dict(w) for w in WORK_ORDERS]  # per instance: a test that edits an invoice must not leak into others

    def _rec(self, *a):
        if self.fail:
            raise RuntimeError("portal down")
        with self.lock:
            self.calls.append(a)
        return {"ok": True, "key": a[-1]}

    def assign(self, vehicle, dp_id, idempotency_key):
        return self._rec("assign", vehicle, dp_id, idempotency_key)

    def deactivate_vehicle(self, reg, idempotency_key):
        return self._rec("deactivate_vehicle", reg, idempotency_key)

    def deactivate_driver(self, dp_id, idempotency_key):
        return self._rec("deactivate_driver", dp_id, idempotency_key)

    def approve_work_order(self, wo_id, idempotency_key):
        return self._rec("approve_work_order", wo_id, idempotency_key)

    def work_orders(self, vehicle=None, status=None):
        return [dict(w) for w in self.wos if (vehicle is None or w["vehicle_reg"] == vehicle)
                and (status is None or w["status"] == status)]


@pytest.fixture()
def env(tmp_path):
    db = Database(str(tmp_path / "t.db"))
    portal = FakePortal()
    events: list[tuple[str, str]] = []
    svc = ApprovalService(db, portal, APPROVERS, on_event=lambda e, pa: events.append((e, pa.action_id)))
    return svc, portal, db, events


def hold(svc, type_="deactivate_driver", target="DP10452", amount=0, incident="inc1", reason=""):
    return svc.hold(incident, ProposedPortalAction(type=type_, target_id=target, amount_inr=amount, reason=reason), "R11_PORTAL_WRITE_HOLD", "why")


def audit_events(db):
    return [r["event"] for r in db.query("SELECT event FROM audit_log ORDER BY id")]


def test_hold_creates_pending_with_tier_and_audit(env):
    svc, portal, db, events = env
    pa = hold(svc)
    assert pa.status == "PENDING" and pa.risk_tier == RiskTier.approve and pa.idempotency_key
    assert svc.list("PENDING")[0].action_id == pa.action_id and not portal.calls
    assert "action.held" in audit_events(db) and events == [("held", pa.action_id)]


def test_hold_is_idempotent_per_incident_type_target(env):
    svc, *_ = env
    a, b = hold(svc), hold(svc)
    assert a.action_id == b.action_id and len(svc.list()) == 1
    assert hold(svc, incident="inc2").action_id != a.action_id


def test_approve_executes_once_with_idempotency_key(env):
    svc, portal, db, events = env
    pa = hold(svc)
    done = svc.approve(pa.action_id, "ops_neha", note="ok")
    assert done.status == "EXECUTED" and done.decided_by == "ops_neha" and done.decided_at
    assert portal.calls == [("deactivate_driver", "DP10452", pa.idempotency_key)]
    assert {"action.approved", "action.executed"} <= set(audit_events(db))
    assert events[-1][0] == "executed"


def test_double_approve_one_write_and_already_decided(env):
    svc, portal, db, _ = env
    pa = hold(svc)
    svc.approve(pa.action_id, "ops_neha")
    with pytest.raises(AlreadyDecided) as ei:
        svc.approve(pa.action_id, "ops_neha")
    assert ei.value.action.status == "EXECUTED" and len(portal.calls) == 1
    assert "approval.already_decided" in audit_events(db)  # the refusal is audited, not rolled back


def test_concurrent_approvals_write_exactly_once(env):
    svc, portal, *_ = env
    pa = hold(svc)
    results = []

    def go():
        try:
            svc.approve(pa.action_id, "ops_neha")
            results.append("ok")
        except AlreadyDecided:
            results.append("dup")

    ts = [threading.Thread(target=go) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(results) == ["dup"] * 7 + ["ok"] and len(portal.calls) == 1


@pytest.mark.parametrize("who", ["random_agent", "", None, "919999999999", "IN.NEHA0002", "ops_neha_fake"])
def test_non_approver_cannot_approve_or_reject(env, who):
    svc, portal, db, _ = env
    pa = hold(svc)
    with pytest.raises(NotApprover):
        svc.approve(pa.action_id, who)
    with pytest.raises(NotApprover):
        svc.reject(pa.action_id, who)
    assert svc.get(pa.action_id).status == "PENDING" and not portal.calls
    assert "approval.denied_not_approver" in audit_events(db)


@pytest.mark.parametrize("who", ["ops_neha", "IN.NEHA0001", "919800000001", "+91 98000 00001"])
def test_approver_by_id_bsuid_or_phone(env, who):
    svc, portal, *_ = env
    pa = hold(svc)
    # "+91 98000 00001" -> digits 919800000001 matches the configured phone
    assert svc.approve(pa.action_id, who).decided_by == "ops_neha" and len(portal.calls) == 1


def test_reject_never_touches_portal(env):
    svc, portal, _db, events = env
    pa = hold(svc)
    r = svc.reject(pa.action_id, "ops_neha", reason="not legit")
    assert r.status == "REJECTED" and r.execution_result == {"reason": "not legit"} and not portal.calls
    with pytest.raises(AlreadyDecided):
        svc.approve(pa.action_id, "ops_neha")
    with pytest.raises(AlreadyDecided):
        svc.reject(pa.action_id, "ops_neha")
    assert not portal.calls and events[-1][0] == "rejected"


def test_unknown_action(env):
    svc, *_ = env
    with pytest.raises(ActionNotFound):
        svc.approve("act_missing", "ops_neha")


def test_portal_failure_marks_failed_and_is_not_retried_by_second_approve(tmp_path):
    db = Database(str(tmp_path / "f.db"))
    svc = ApprovalService(db, FakePortal(fail=True), APPROVERS)
    pa = hold(svc)
    done = svc.approve(pa.action_id, "ops_neha")
    assert done.status == "FAILED" and "portal down" in done.execution_result["error"]
    with pytest.raises(AlreadyDecided):
        svc.approve(pa.action_id, "ops_neha")
    assert "action.failed" in audit_events(db)


@pytest.mark.parametrize("type_,target,reason,expected", [
    ("deactivate_vehicle", "MH12AB1234", "", "deactivate_vehicle"),
    ("deactivate_driver", "DP10452", "", "deactivate_driver"),
    ("reassign_vehicle", "MH12AB1234", "give to DP10452", "assign"),
    ("approve_maintenance_invoice", "WO-7", "", "approve_work_order"),
    ("approve_maintenance_invoice", "MH12AB1234", "", "approve_work_order"),
])
def test_execution_mapping(env, type_, target, reason, expected):
    svc, portal, *_ = env
    pa = hold(svc, type_, target, amount=8200 if "invoice" in type_ else 0, reason=reason)
    assert svc.approve(pa.action_id, "ops_neha").status == "EXECUTED"
    assert portal.calls[0][0] == expected


def test_money_without_portal_endpoint_is_recorded_as_simulated(env):
    svc, portal, *_ = env
    pa = hold(svc, "reimburse_expense", "DP10452", amount=1200)
    done = svc.approve(pa.action_id, "ops_neha")
    assert done.status == "EXECUTED" and done.execution_result["simulated"] and done.amount_inr == 1200 and not portal.calls


def test_missing_arguments_fail_without_write(env):
    svc, portal, *_ = env
    pa = hold(svc, "reassign_vehicle", "MH12AB1234", reason="no driver given")
    done = svc.approve(pa.action_id, "ops_neha")
    assert done.status == "FAILED" and not portal.calls


def test_callback_errors_do_not_break_decisions(tmp_path):
    db = Database(str(tmp_path / "c.db"))

    def bad(e, pa):
        raise RuntimeError("ui exploded")

    svc = ApprovalService(db, FakePortal(), APPROVERS, on_event=bad)
    pa = hold(svc)
    assert svc.approve(pa.action_id, "ops_neha").status == "EXECUTED"


# ---------------------------------------------------------------- compliance audit fixes (S5, S10, S11)
def _incident(db, iid="inc1", sender_id="IN.RAVI0001", phone="919800000011"):
    """Store the held request's incident and message the way ConversationService does (sender id + raw_json phone)."""
    db.execute("INSERT INTO incidents(incident_id, chat_id, sender_id, status) VALUES (?,?,?,?)",
               (iid, "g@g.us", sender_id, "HELD"))
    db.execute("INSERT INTO messages(wamid, incident_id, chat_id, sender_id, raw_json) VALUES (?,?,?,?,?)",
               (f"wamid.{iid}", iid, "g@g.us", sender_id, json.dumps({"sender_id": sender_id, "sender_phone": phone})))


@pytest.mark.parametrize("sender_id,phone", [("IN.NEHA0001", None), ("IN.OTHER", "919800000001"),
                                             ("ops_neha", None), ("IN.OTHER", "+91 98000 00001")])
def test_self_approval_is_refused_and_audited(env, sender_id, phone):
    """S5: the approver raised the request herself (matched by BSUID, phone or id): maker = checker is refused."""
    svc, portal, db, _ = env
    _incident(db, sender_id=sender_id, phone=phone)
    pa = hold(svc)
    with pytest.raises(SelfApprovalRefused) as ei:
        svc.approve(pa.action_id, "ops_neha")
    assert isinstance(ei.value, NotApprover)  # existing NotApprover handlers (UI 403) still refuse
    assert svc.get(pa.action_id).status == "PENDING" and not portal.calls
    assert "approval.denied_self_approval" in audit_events(db)


def test_self_reject_is_allowed(env):
    svc, portal, db, _ = env
    _incident(db, sender_id="IN.NEHA0001", phone="919800000001")
    pa = hold(svc)
    assert svc.reject(pa.action_id, "ops_neha", reason="raised by mistake").status == "REJECTED" and not portal.calls


def test_other_persons_request_is_approvable(env):
    svc, portal, db, _ = env
    _incident(db)
    pa = hold(svc)
    assert svc.approve(pa.action_id, "IN.NEHA0001").status == "EXECUTED" and len(portal.calls) == 1


def _age(db, action_id, hours):
    old = (datetime.now(UTC) - timedelta(hours=hours)).isoformat()
    db.execute("UPDATE pending_actions SET created_at=? WHERE action_id=?", (old, action_id))


def test_stale_hold_expires_instead_of_executing(env):
    """S5: a 30-day-old hold used to execute. Past the TTL (72 h default) it is EXPIRED, audited, and nothing is written."""
    svc, portal, db, events = env
    pa = hold(svc)
    _age(db, pa.action_id, 30 * 24)
    with pytest.raises(HoldExpired) as ei:
        svc.approve(pa.action_id, "ops_neha")
    assert isinstance(ei.value, ApprovalError) and ei.value.action.status == "EXPIRED"
    assert svc.get(pa.action_id).status == "EXPIRED" and not portal.calls
    assert "action.expired" in audit_events(db) and ("expired", pa.action_id) in events
    with pytest.raises(AlreadyDecided):  # and it stays dead
        svc.approve(pa.action_id, "ops_neha")
    assert not portal.calls


def test_hold_within_ttl_still_executes(env):
    svc, portal, db, _ = env
    pa = hold(svc)
    _age(db, pa.action_id, 71)
    assert svc.approve(pa.action_id, "ops_neha").status == "EXECUTED"


def test_ttl_is_a_constructor_setting(tmp_path):
    db = Database(str(tmp_path / "ttl.db"))
    svc = ApprovalService(db, FakePortal(), APPROVERS, hold_ttl_hours=1)
    pa = hold(svc)
    _age(db, pa.action_id, 2)
    with pytest.raises(HoldExpired):
        svc.approve(pa.action_id, "ops_neha")


def test_pending_list_drops_expired_holds(env):
    svc, _portal, db, _ = env
    old, fresh = hold(svc, incident="old"), hold(svc, incident="new")
    _age(db, old.action_id, 100)
    assert [p.action_id for p in svc.list("PENDING")] == [fresh.action_id]
    assert svc.get(old.action_id).status == "EXPIRED" and "action.expired" in audit_events(db)


def test_invoice_hold_binds_the_portal_amount_not_the_claim(env):
    """S10: the planner said Rs 1,850, the portal invoice is Rs 8,200. The held amount (what the approver sees) is the
    portal's; the claim is kept and explained."""
    svc, portal, *_ = env
    pa = hold(svc, "approve_maintenance_invoice", "MH12AB1234", amount=1850)
    assert pa.amount_inr == 8200 and pa.args["wo_id"] == "WO-42" and pa.args["claimed_amount_inr"] == 1850
    assert "8,200" in pa.explanation and "1,850" in pa.explanation
    done = svc.approve(pa.action_id, "ops_neha")
    assert done.status == "EXECUTED" and portal.calls == [("approve_work_order", "WO-42", pa.idempotency_key)]


def test_invoice_amount_changed_after_hold_is_not_written(env):
    svc, portal, *_ = env
    pa = hold(svc, "approve_maintenance_invoice", "WO-7", amount=8200)
    assert pa.amount_inr == 8200 and "claimed_amount_inr" not in pa.args
    portal.wos[1]["invoice_amount"] = 82000  # the garage re-issued the invoice after the hold
    done = svc.approve(pa.action_id, "ops_neha")
    assert done.status == "FAILED" and done.execution_result["error"] == "amount changed since the hold"
    assert not portal.calls


def test_invoice_without_portal_amount_at_hold_fails_closed_on_mismatch(env):
    svc, portal, *_ = env
    portal.wos[0]["invoice_amount"] = None  # no invoice yet when held: the claim is held
    pa = hold(svc, "approve_maintenance_invoice", "MH12AB1234", amount=1850)
    assert pa.amount_inr == 1850 and pa.args["amount_source"] == "claimed"
    portal.wos[0]["invoice_amount"] = 18500
    assert svc.approve(pa.action_id, "ops_neha").status == "FAILED" and not portal.calls


def test_approver_note_and_reason_are_masked(env):
    """S11: approver free text went into audit_log and execution_result unmasked."""
    svc, _portal, db, _ = env
    a, b = hold(svc, incident="a"), hold(svc, incident="b")
    svc.approve(a.action_id, "ops_neha", note="ok, driver phone 9876543210, PAN ABCDE1234F")
    r = svc.reject(b.action_id, "ops_neha", reason="call him on 9876543210 first")
    blob = json.dumps([dict(x) for x in db.query("SELECT payload_json FROM audit_log")]) + json.dumps(r.execution_result)
    assert "9876543210" not in blob and "ABCDE1234F" not in blob
    assert "first" in r.execution_result["reason"]


# ---------------------------------------------------------------- review fixes: who raised the hold, which ids name it
@pytest.mark.parametrize("identities,expected", [
    (("IN.RAVI0001",), True), ((None, "919800000011"), True), (("IN.X", "+91 98000 00011"), True),
    (("IN.X", "9800000011"), True), (("IN.NEHA0001", "919800000001"), False), (("IN.SUNI0002",), False),
    ((None, None), False), (("0001",), False),
])
def test_raised_by_matches_the_requester_by_bsuid_or_phone_only(env, identities, expected):
    """The chat path asks this before letting a non-approver's free text through to triage. A BSUID's digits are not a
    phone number: IN.NEHA0001 and IN.RAVI0001 share '0001' but are different people."""
    svc, _portal, db, _ = env
    _incident(db)  # sent by IN.RAVI0001 / 919800000011
    hold(svc)
    assert svc.raised_by("inc1", *identities) is expected


def test_invoice_hold_records_the_work_orders_vehicle(env):
    """'approve MH12AB1234' quoting the hold notice of WO-42 names this hold: the WO's vehicle is kept in args."""
    svc, *_ = env
    pa = hold(svc, "approve_maintenance_invoice", "WO-42", amount=8200)
    assert pa.args["wo_id"] == "WO-42" and pa.args["vehicle_reg"] == "MH12AB1234"
