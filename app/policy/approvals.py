"""ApprovalService: hold -> approve/reject, exactly-once execution.

approve() runs in ONE `BEGIN IMMEDIATE` transaction: status check, state change, portal write (with the stored
Idempotency-Key) and audit commit together. Concurrent or repeated approvals serialise on the transaction; the second
sees a decided row and raises AlreadyDecided, so there is never a second portal write. If the process dies after the
portal write but before COMMIT the row is still PENDING; re-approving re-sends the same Idempotency-Key and the portal
returns the original result."""

from __future__ import annotations

import hashlib
import logging
import re
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from app.contracts.schemas import MONEY_ACTIONS, PendingAction, ProposedPortalAction, RiskTier
from app.db import Database, dumps
from app.matching.plate_regex import find_dp_ids, find_plates
from app.policy.audit import log_audit
from app.policy.risk import tier_for

log = logging.getLogger("gaadidesk.approvals")


class ApprovalError(Exception):
    pass


class NotApprover(ApprovalError):
    pass


class AlreadyDecided(ApprovalError):
    def __init__(self, action: PendingAction):
        super().__init__(f"{action.action_id} already {action.status}")
        self.action = action


class ActionNotFound(ApprovalError):
    pass


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _digits(s: str | None) -> str:
    return re.sub(r"\D", "", s or "")


def _row_to_action(r: dict) -> PendingAction:
    import json

    return PendingAction(
        action_id=r["action_id"], incident_id=r["incident_id"], action_type=r["action_type"],
        args=json.loads(r["args_json"] or "{}"), amount_inr=r["amount_inr"], risk_tier=RiskTier(r["risk_tier"]),
        rule_id=r["rule_id"], explanation=r["explanation"], status=r["status"], idempotency_key=r["idempotency_key"],
        created_at=datetime.fromisoformat(r["created_at"]), decided_by=r["decided_by"],
        decided_at=datetime.fromisoformat(r["decided_at"]) if r["decided_at"] else None,
        execution_result=json.loads(r["execution_result_json"]) if r["execution_result_json"] else None)


class ApprovalService:
    def __init__(self, db: Database, portal, approvers_cfg: dict,
                 on_event: Callable[[str, PendingAction], None] | None = None):
        self.db = db
        self.portal = portal
        self.approvers = list((approvers_cfg or {}).get("approvers", []))
        self.on_event = on_event

    # ------------------------------------------------------------ identity
    def resolve_approver(self, identity: str | None) -> dict | None:
        """Match an id, BSUID or phone number from config/approvers.yaml. Nothing else is an approver."""
        if not identity:
            return None
        ident, dig = str(identity).strip(), _digits(identity)
        for a in self.approvers:
            if ident in (a.get("id"), a.get("bsuid")):
                return a
            if dig and a.get("phone") and _digits(a["phone"]) == dig:
                return a
        return None

    def is_approver(self, identity: str | None) -> bool:
        return self.resolve_approver(identity) is not None

    # ------------------------------------------------------------ hold
    def hold(self, incident_id: str, proposed: ProposedPortalAction, rule_id: str, explanation: str) -> PendingAction:
        """Create a PENDING action. Idempotent per (incident, type, target): a retry returns the existing row."""
        key = hashlib.sha1(f"{incident_id}|{proposed.type}|{proposed.target_id}".encode()).hexdigest()[:24]
        existing = self.db.one("SELECT * FROM pending_actions WHERE idempotency_key=?", (key,))
        if existing:
            return _row_to_action(existing)
        action_id = "act_" + uuid.uuid4().hex[:10]
        args = {"target_id": proposed.target_id, "reason": proposed.reason}
        amount = float(proposed.amount_inr) if proposed.amount_inr else None
        tier = tier_for(proposed.type)
        with self.db.transaction():
            self.db.execute(
                "INSERT INTO pending_actions(action_id, incident_id, action_type, args_json, amount_inr, risk_tier, rule_id,"
                " explanation, status, idempotency_key, created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (action_id, incident_id, proposed.type, dumps(args), amount, tier.value, rule_id, explanation, "PENDING",
                 key, _now()))
            log_audit(self.db, "agent", "action.held", action_id,
                      {"incident_id": incident_id, "type": proposed.type, "target": proposed.target_id,
                       "amount_inr": amount, "rule_id": rule_id})
        pa = self.get(action_id)
        self._emit("held", pa)
        return pa

    # ------------------------------------------------------------ decisions
    def approve(self, action_id: str, approver_id: str, note: str | None = None) -> PendingAction:
        approver = self.resolve_approver(approver_id)
        refusal: Exception | None = None
        with self.db.transaction():
            row = self.db.one("SELECT * FROM pending_actions WHERE action_id=?", (action_id,))
            if row is None:
                raise ActionNotFound(action_id)
            if approver is None:
                log_audit(self.db, str(approver_id), "approval.denied_not_approver", action_id, {})
                refusal = NotApprover(f"{approver_id} is not an approver")
            elif row["status"] != "PENDING":
                log_audit(self.db, approver["id"], "approval.already_decided", action_id, {"status": row["status"]})
                refusal = AlreadyDecided(_row_to_action(row))
            else:
                self.db.execute("UPDATE pending_actions SET status='APPROVED', decided_by=?, decided_at=? WHERE action_id=?",
                                (approver["id"], _now(), action_id))
                log_audit(self.db, approver["id"], "action.approved", action_id, {"note": note})
                ok, result = self._execute(_row_to_action(row))
                self.db.execute("UPDATE pending_actions SET status=?, execution_result_json=? WHERE action_id=?",
                                ("EXECUTED" if ok else "FAILED", dumps(result), action_id))
                log_audit(self.db, "agent", "action.executed" if ok else "action.failed", action_id, result)
        if refusal is not None:  # raised after COMMIT so the audit rows survive
            raise refusal
        pa = self.get(action_id)
        self._emit("executed" if ok else "failed", pa)
        return pa

    def reject(self, action_id: str, approver_id: str, reason: str | None = None) -> PendingAction:
        approver = self.resolve_approver(approver_id)
        refusal: Exception | None = None
        with self.db.transaction():
            row = self.db.one("SELECT * FROM pending_actions WHERE action_id=?", (action_id,))
            if row is None:
                raise ActionNotFound(action_id)
            if approver is None:
                log_audit(self.db, str(approver_id), "approval.denied_not_approver", action_id, {})
                refusal = NotApprover(f"{approver_id} is not an approver")
            elif row["status"] != "PENDING":
                log_audit(self.db, approver["id"], "approval.already_decided", action_id, {"status": row["status"]})
                refusal = AlreadyDecided(_row_to_action(row))
            else:
                self.db.execute("UPDATE pending_actions SET status='REJECTED', decided_by=?, decided_at=?,"
                                " execution_result_json=? WHERE action_id=?",
                                (approver["id"], _now(), dumps({"reason": reason}), action_id))
                log_audit(self.db, approver["id"], "action.rejected", action_id, {"reason": reason})
        if refusal is not None:
            raise refusal
        pa = self.get(action_id)
        self._emit("rejected", pa)
        return pa

    # ------------------------------------------------------------ queries
    def get(self, action_id: str) -> PendingAction | None:
        r = self.db.one("SELECT * FROM pending_actions WHERE action_id=?", (action_id,))
        return _row_to_action(r) if r else None

    def list(self, status: str | None = None) -> list[PendingAction]:
        if status:
            rows = self.db.query("SELECT * FROM pending_actions WHERE status=? ORDER BY created_at", (status,))
        else:
            rows = self.db.query("SELECT * FROM pending_actions ORDER BY created_at")
        return [_row_to_action(r) for r in rows]

    # ------------------------------------------------------------ execution
    def _execute(self, pa: PendingAction) -> tuple[bool, dict[str, Any]]:
        """The only place a portal write happens. Returns (ok, result). Never raises."""
        key, t = pa.idempotency_key, pa.action_type
        target = str(pa.args.get("target_id") or "")
        blob = f"{target} {pa.args.get('reason') or ''}"
        plates = [c for _, c in find_plates(blob)]
        dps = [c for _, c in find_dp_ids(blob)]
        try:
            if t == "reassign_vehicle":
                if not plates or not dps:
                    return False, {"error": "reassign needs a vehicle and a driver id", "target": target}
                return True, {"portal": self.portal.assign(plates[0], dps[0], key)}
            if t == "deactivate_vehicle":
                if not plates:
                    return False, {"error": "no vehicle in target", "target": target}
                return True, {"portal": self.portal.deactivate_vehicle(plates[0], key)}
            if t == "deactivate_driver":
                if not dps:
                    return False, {"error": "no driver id in target", "target": target}
                return True, {"portal": self.portal.deactivate_driver(dps[0], key)}
            if t == "approve_maintenance_invoice":
                wo = target if re.match(r"^WO", target, re.IGNORECASE) else None
                if wo is None and plates:
                    open_wos = self.portal.work_orders(vehicle=plates[0], status="open") or []
                    wo = (open_wos[0].get("wo_id") if open_wos else None)
                if not wo:
                    return False, {"error": "no open work order found", "target": target}
                return True, {"portal": self.portal.approve_work_order(wo, key)}
            if t in MONEY_ACTIONS:  # no portal endpoint in this build: recorded, not executed anywhere
                return True, {"simulated": True, "note": "approved and recorded; no portal endpoint for this action",
                              "amount_inr": pa.amount_inr, "idempotency_key": key}
            return False, {"error": f"unsupported action type {t}"}
        except Exception as exc:  # noqa: BLE001  portal down / 4xx: record it, never a half-state
            log.warning("portal write failed for %s: %s", pa.action_id, exc)
            return False, {"error": f"{type(exc).__name__}: {exc}"[:300]}

    def _emit(self, event: str, pa: PendingAction | None) -> None:
        if self.on_event and pa is not None:
            try:
                self.on_event(event, pa)
            except Exception:  # a UI callback must never break a decision
                log.exception("on_event callback failed")
