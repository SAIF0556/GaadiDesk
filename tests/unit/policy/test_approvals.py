from __future__ import annotations

import threading

import pytest

from app.contracts.schemas import ProposedPortalAction, RiskTier
from app.db import Database
from app.policy.approvals import ActionNotFound, AlreadyDecided, ApprovalService, NotApprover

APPROVERS = {"approvers": [{"id": "ops_neha", "name": "Neha", "bsuid": "IN.NEHA0001", "phone": "919800000001"}]}


class FakePortal:
    def __init__(self, fail=False):
        self.calls: list[tuple] = []
        self.fail = fail
        self.lock = threading.Lock()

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
        return [{"wo_id": "WO-42", "status": "open"}]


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
