"""ApprovalService: hold -> approve/reject, exactly-once execution.

approve() runs in ONE `BEGIN IMMEDIATE` transaction: status check, state change, portal write (with the stored
Idempotency-Key) and audit commit together. Concurrent or repeated approvals serialise on the transaction; the second
sees a decided row and raises AlreadyDecided, so there is never a second portal write. If the process dies after the
portal write but before COMMIT the row is still PENDING; re-approving re-sends the same Idempotency-Key and the portal
returns the original result.

Safety checks on approve(), in order: known approver (NotApprover), still PENDING (AlreadyDecided), not older than
`hold_ttl_hours` (marked EXPIRED, HoldExpired), and not the person who raised the request (SelfApprovalRefused: maker is
never the checker). An invoice approval is bound to the portal's invoice amount at hold time and re-checked against the
portal just before the write; if it changed, nothing is written. Approver notes are PII-masked before they are stored."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from app.contracts.schemas import MONEY_ACTIONS, PendingAction, ProposedPortalAction, RiskTier
from app.db import Database, dumps
from app.ingest.redact import mask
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


class SelfApprovalRefused(NotApprover):
    """The approver raised the held request: maker = checker is refused (a NotApprover, so every handler refuses)."""


class HoldExpired(AlreadyDecided):
    """The hold was older than the TTL when approval arrived: it is now EXPIRED and nothing was written.
    An AlreadyDecided (and so an ApprovalError): the action is closed and a UI decision gets a 409, not a 500."""

    def __init__(self, action: PendingAction):
        ApprovalError.__init__(self, f"{action.action_id} expired before it was approved")
        self.action = action


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _digits(s: str | None) -> str:
    return re.sub(r"\D", "", s or "")


def _phone(s: str | None) -> str:
    """The last 10 digits of a phone-like identity ('+91 98000 00011' and '919800000011' agree), else ''."""
    d = _digits(s)
    return d[-10:] if len(d) >= 10 else ""


def _masked(note: str | None) -> str | None:
    return mask(note) if note else note


def _row_to_action(r: dict) -> PendingAction:
    return PendingAction(
        action_id=r["action_id"], incident_id=r["incident_id"], action_type=r["action_type"],
        args=json.loads(r["args_json"] or "{}"), amount_inr=r["amount_inr"], risk_tier=RiskTier(r["risk_tier"]),
        rule_id=r["rule_id"], explanation=r["explanation"], status=r["status"], idempotency_key=r["idempotency_key"],
        created_at=datetime.fromisoformat(r["created_at"]), decided_by=r["decided_by"],
        decided_at=datetime.fromisoformat(r["decided_at"]) if r["decided_at"] else None,
        execution_result=json.loads(r["execution_result_json"]) if r["execution_result_json"] else None)


class ApprovalService:
    def __init__(self, db: Database, portal, approvers_cfg: dict,
                 on_event: Callable[[str, PendingAction], None] | None = None, hold_ttl_hours: float = 72,
                 clock: Callable[[], datetime] | None = None):
        self.db = db
        self.portal = portal
        self.approvers = list((approvers_cfg or {}).get("approvers", []))
        self.on_event = on_event
        self.hold_ttl = timedelta(hours=hold_ttl_hours)
        self.clock = clock or (lambda: datetime.now(UTC))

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

    def requester_ids(self, incident_id: str) -> set[str]:
        """Every identity of the person(s) who sent the held request: the incident's sender and each message's sender
        id (BSUID) and phone."""
        out: set[str] = set()
        inc = self.db.one("SELECT sender_id FROM incidents WHERE incident_id=?", (incident_id,))
        if inc and inc["sender_id"]:
            out.add(str(inc["sender_id"]))
        for r in self.db.query("SELECT sender_id, raw_json FROM messages WHERE incident_id=?", (incident_id,)):
            if r["sender_id"]:
                out.add(str(r["sender_id"]))
            try:
                raw = json.loads(r["raw_json"] or "{}")
            except ValueError:
                raw = {}
            out |= {str(raw[k]) for k in ("sender_id", "sender_phone") if raw.get(k)}
        return out

    def raised_by(self, incident_id: str, *identities: str | None) -> bool:
        """True when one of these identities (BSUID / id, or a phone number: last 10 digits) sent the held request."""
        mine = {str(i).strip() for i in identities if i}
        phones = {_phone(i) for i in mine} - {""}
        return any(r in mine or (_phone(r) and _phone(r) in phones) for r in self.requester_ids(incident_id))

    def is_requester(self, approver: dict, incident_id: str) -> bool:
        """True when any identity of the requester resolves to this approver (by id, BSUID or phone)."""
        mine = {str(approver.get("id")), str(approver.get("bsuid") or "")} - {""}
        phone = _digits(approver.get("phone"))
        for ident in self.requester_ids(incident_id):
            if ident in mine or (phone and _digits(ident) == phone):
                return True
            hit = self.resolve_approver(ident)
            if hit is not None and hit.get("id") == approver.get("id"):
                return True
        return False

    def _expired(self, row: dict) -> bool:
        try:
            created = datetime.fromisoformat(row["created_at"])
        except (TypeError, ValueError):
            return False
        if created.tzinfo is None:
            created = created.replace(tzinfo=UTC)
        return self.clock() - created > self.hold_ttl

    # ------------------------------------------------------------ hold
    def hold(self, incident_id: str, proposed: ProposedPortalAction, rule_id: str, explanation: str) -> PendingAction:
        """Create a PENDING action. Idempotent per (incident, type, target): a retry returns the existing row."""
        key = hashlib.sha1(f"{incident_id}|{proposed.type}|{proposed.target_id}".encode()).hexdigest()[:24]
        existing = self.db.one("SELECT * FROM pending_actions WHERE idempotency_key=?", (key,))
        if existing:
            return _row_to_action(existing)
        action_id = "act_" + uuid.uuid4().hex[:10]
        args: dict[str, Any] = {"target_id": proposed.target_id, "reason": proposed.reason}
        amount = float(proposed.amount_inr) if proposed.amount_inr else None
        if proposed.type == "approve_maintenance_invoice":
            amount, explanation = self._bind_invoice(args, amount, explanation)
        tier = tier_for(proposed.type)
        with self.db.transaction():
            self.db.execute(
                "INSERT INTO pending_actions(action_id, incident_id, action_type, args_json, amount_inr, risk_tier, rule_id,"
                " explanation, status, idempotency_key, created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (action_id, incident_id, proposed.type, dumps(args), amount, tier.value, rule_id, explanation, "PENDING",
                 key, _now()))
            log_audit(self.db, "agent", "action.held", action_id,
                      {"incident_id": incident_id, "type": proposed.type, "target": proposed.target_id,
                       "amount_inr": amount, "claimed_amount_inr": args.get("claimed_amount_inr"), "rule_id": rule_id})
        pa = self.get(action_id)
        self._emit("held", pa)
        return pa

    def _work_order(self, target: str, wo_id: str | None = None) -> dict | None:
        """The work order an invoice approval acts on: the WO id given, else the vehicle's first open work order (the
        same choice _execute has always made). Raises if the portal is unreachable."""
        want = wo_id or (target if re.match(r"^WO", target or "", re.IGNORECASE) else None)
        if want:
            return next((w for w in self.portal.work_orders() or [] if str(w.get("wo_id", "")).upper() == want.upper()),
                        None)
        plates = [c for _, c in find_plates(target or "")]
        if not plates:
            return None
        open_wos = self.portal.work_orders(vehicle=plates[0], status="open") or []
        return open_wos[0] if open_wos else None

    def _bind_invoice(self, args: dict, claimed: float | None, explanation: str) -> tuple[float | None, str]:
        """Hold the portal's invoice amount, not the planner's or sender's figure (audit S10). The claimed figure is kept
        in args['claimed_amount_inr'] when it differs, and the explanation says so."""
        try:
            wo = self._work_order(str(args.get("target_id") or ""))
        except Exception as exc:  # noqa: BLE001  portal down at hold time: keep the claim; execution re-checks
            log.warning("could not read work order at hold time: %s", exc)
            wo = None
        if not wo or wo.get("invoice_amount") in (None, ""):
            args["amount_source"] = "claimed"
            return claimed, explanation
        portal_amt = float(wo["invoice_amount"])
        args.update(wo_id=wo.get("wo_id"), amount_source="portal")
        if wo.get("vehicle_reg"):  # so "approve MH12QW4471" quoting the notice names this hold, not another one
            args["vehicle_reg"] = wo["vehicle_reg"]
        if claimed is not None and abs(claimed - portal_amt) >= 0.5:
            args["claimed_amount_inr"] = claimed
            explanation = (f"{explanation} The portal invoice for {wo.get('wo_id')} is Rs {portal_amt:,.0f}; the request"
                           f" said Rs {claimed:,.0f}. The portal amount is the one held.").strip()
        return portal_amt, explanation

    # ------------------------------------------------------------ decisions
    def approve(self, action_id: str, approver_id: str, note: str | None = None) -> PendingAction:
        approver = self.resolve_approver(approver_id)
        refusal: Exception | None = None
        newly_expired = False
        with self.db.transaction():
            row = self.db.one("SELECT * FROM pending_actions WHERE action_id=?", (action_id,))
            if row is None:
                raise ActionNotFound(action_id)
            if approver is None:
                log_audit(self.db, str(approver_id), "approval.denied_not_approver", action_id, {})
                refusal = NotApprover(f"{approver_id} is not an approver")
            elif row["status"] != "PENDING":
                log_audit(self.db, approver["id"], "approval.already_decided", action_id, {"status": row["status"]})
                pa_now = _row_to_action(row)
                refusal = HoldExpired(pa_now) if row["status"] == "EXPIRED" else AlreadyDecided(pa_now)
            elif self._expired(row):
                self._mark_expired(row, actor=approver["id"])
                newly_expired = True
                refusal = HoldExpired(_row_to_action(self.db.one("SELECT * FROM pending_actions WHERE action_id=?",
                                                                 (action_id,))))
            elif self.is_requester(approver, row["incident_id"]):
                log_audit(self.db, approver["id"], "approval.denied_self_approval", action_id,
                          {"incident_id": row["incident_id"]})
                refusal = SelfApprovalRefused(f"{approver['id']} raised this request and cannot approve it")
            else:
                self.db.execute("UPDATE pending_actions SET status='APPROVED', decided_by=?, decided_at=? WHERE action_id=?",
                                (approver["id"], _now(), action_id))
                log_audit(self.db, approver["id"], "action.approved", action_id, {"note": _masked(note)})
                ok, result = self._execute(_row_to_action(row))
                self.db.execute("UPDATE pending_actions SET status=?, execution_result_json=? WHERE action_id=?",
                                ("EXECUTED" if ok else "FAILED", dumps(result), action_id))
                log_audit(self.db, "agent", "action.executed" if ok else "action.failed", action_id, result)
        if refusal is not None:  # raised after COMMIT so the audit rows survive
            if newly_expired and isinstance(refusal, HoldExpired):
                self._emit("expired", refusal.action)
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
                                (approver["id"], _now(), dumps({"reason": _masked(reason)}), action_id))
                log_audit(self.db, approver["id"], "action.rejected", action_id, {"reason": _masked(reason)})
        if refusal is not None:
            raise refusal
        pa = self.get(action_id)
        self._emit("rejected", pa)
        return pa

    # ------------------------------------------------------------ queries
    def get(self, action_id: str) -> PendingAction | None:
        r = self.db.one("SELECT * FROM pending_actions WHERE action_id=?", (action_id,))
        return _row_to_action(r) if r else None

    def _mark_expired(self, row: dict, actor: str = "agent") -> None:
        """Inside a transaction: PENDING -> EXPIRED, nothing written to the portal."""
        self.db.execute("UPDATE pending_actions SET status='EXPIRED', decided_at=?, execution_result_json=?"
                        " WHERE action_id=? AND status='PENDING'",
                        (_now(), dumps({"error": "hold expired before approval",
                                        "hold_ttl_hours": self.hold_ttl.total_seconds() / 3600}), row["action_id"]))
        log_audit(self.db, actor, "action.expired", row["action_id"],
                  {"created_at": row["created_at"], "hold_ttl_hours": self.hold_ttl.total_seconds() / 3600})

    def expire_stale(self) -> list[str]:
        """Mark every PENDING hold older than the TTL as EXPIRED (audited). Returns the expired action ids."""
        rows = [r for r in self.db.query("SELECT * FROM pending_actions WHERE status='PENDING'") if self._expired(r)]
        if not rows:
            return []
        with self.db.transaction():
            for r in rows:
                cur = self.db.one("SELECT * FROM pending_actions WHERE action_id=?", (r["action_id"],))
                if cur and cur["status"] == "PENDING":
                    self._mark_expired(cur)
        for r in rows:
            self._emit("expired", self.get(r["action_id"]))
        return [r["action_id"] for r in rows]

    def list(self, status: str | None = None) -> list[PendingAction]:
        self.expire_stale()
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
                wo = self._work_order(target, pa.args.get("wo_id"))
                if not wo or not wo.get("wo_id"):
                    return False, {"error": "no open work order found", "target": target}
                held = pa.amount_inr
                now_amt = wo.get("invoice_amount")
                if held is None or now_amt in (None, "") or abs(float(now_amt) - float(held)) >= 0.5:
                    return False, {"error": "amount changed since the hold", "wo_id": wo["wo_id"], "held_amount_inr": held,
                                   "portal_amount_inr": now_amt}
                return True, {"portal": self.portal.approve_work_order(wo["wo_id"], key)}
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
