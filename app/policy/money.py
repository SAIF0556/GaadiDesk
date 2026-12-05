"""Deterministic money detector. Word-boundary regexes, counts only text the sender wrote or media transcribed."""

from __future__ import annotations

import re

from app.contracts.schemas import MONEY_ACTIONS, ProposedPortalAction

_AMOUNT = re.compile(
    r"(?:(?<![A-Za-z])(?:rs|inr|rupees?|rupaye|rupay|₹)\.?\s*\d[\d,]*(?:\.\d+)?)"
    r"|(?:\d[\d,]*(?:\.\d+)?\s*(?:rs|inr|rupees?|rupaye|rupay|₹)(?![A-Za-z]))", re.IGNORECASE)
_VERBS = re.compile(
    r"\b(?:refund|reimburse(?:ment)?|waive(?:\s*off)?|write\s*off|chargeback|"
    r"paise\s+(?:wapas|do|de\s*do|bhej)|paisa\s+(?:wapas|do|de\s*do|bhej)|payout\s+(?:badal|change|adjust)|"
    r"penalty\s+(?:maaf|hata|waive)|deposit\s+(?:wapas|return))\b|पैसे\s*(?:वापस|दे)|रिफंड", re.IGNORECASE)
_MONEY_TYPES = set(MONEY_ACTIONS)


def has_amount(text: str) -> bool:
    return bool(_AMOUNT.search(text or ""))


def money_signal(text: str, proposed: ProposedPortalAction | None = None, module_is_money: bool = False) -> bool:
    """True when the message or the planner's proposal would commit money.
    - a proposed money action, or a proposed amount > 0 on any action, always counts;
    - a money module (payouts) only counts when some portal action is proposed;
    - otherwise: an explicit rupee amount together with a money verb, or a money verb with a clear request."""
    if proposed is not None and proposed.type != "none" and (
            proposed.type in _MONEY_TYPES or (proposed.amount_inr or 0) > 0 or module_is_money):
        return True
    t = text or ""
    return bool(_AMOUNT.search(t) and _VERBS.search(t))
