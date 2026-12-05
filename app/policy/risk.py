"""Risk tiers per action type: auto | notify | approve | block."""

from __future__ import annotations

from app.contracts.schemas import MONEY_ACTIONS, PORTAL_WRITE_ACTIONS, RiskTier

_BASE = {
    "none": RiskTier.auto, "reply_sop": RiskTier.auto, "ask_clarification": RiskTier.auto, "ignore": RiskTier.auto,
    "raise_ticket": RiskTier.notify, "add_reporter": RiskTier.auto, "send_template": RiskTier.block,
}


def tier_for(action_type: str) -> RiskTier:
    """Money and portal writes need an approver; unknown destructive names are blocked; unknown others need approval
    (fail toward more review, never less)."""
    if action_type in MONEY_ACTIONS or action_type in PORTAL_WRITE_ACTIONS or action_type == "other_portal_write":
        return RiskTier.approve
    if action_type in _BASE:
        return _BASE[action_type]
    if action_type.startswith(("delete", "bulk", "purge", "export")):
        return RiskTier.block
    return RiskTier.approve
