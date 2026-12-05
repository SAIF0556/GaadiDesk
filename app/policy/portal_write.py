"""Deterministic portal-write detector (config/rules.yaml: portal_write_intent).

The planner may fail to propose a portal action (it asked for a missing driver id instead) and the classifier's kind says
nothing about writes, so rule R11 must not depend on either. This module reads the sender's own words: a write verb
(deactivate / reassign, en, hi-Latn, hi-Deva), a request marker, and none of the how-to / question / failure / past-tense
markers. It only builds a ProposedPortalAction; R11 still requires the target to be a matched entity (otherwise the ask
rules R01-R03 run), and approval stays with an approver."""

from __future__ import annotations

import re
from collections.abc import Iterable

from app.contracts.schemas import ExtractedEntity, ProposedPortalAction

_L = r"(?<![\wऀ-ॿ])"  # \b is wrong next to Devanagari vowel signs, so use explicit look-arounds
_R = r"(?![\wऀ-ॿ])"


def _alt(terms: Iterable[str], bounded: bool = True) -> re.Pattern[str] | None:
    terms = [t for t in terms if t]
    if not terms:
        return None
    body = "|".join(f"(?:{t})" for t in terms)
    return re.compile(f"{_L}(?:{body}){_R}" if bounded else f"(?:{body})", re.IGNORECASE)


class PortalWriteDetector:
    def __init__(self, cfg: dict | None):
        c = cfg or {}
        v = c.get("verbs", {})
        self.enabled = bool(v)
        self._deactivate = _alt(v.get("deactivate", []))
        self._reassign = _alt(v.get("reassign", []))
        self._weak = _alt(c.get("weak_reassign_verbs", []), bounded=False)
        self._info = _alt(c.get("info_nouns", []))
        self._request = _alt(c.get("request_markers", []))
        self._exclude = _alt(c.get("exclude_markers", []))
        self._driver_n = _alt(c.get("driver_nouns", []))
        self._vehicle_n = _alt(c.get("vehicle_nouns", []))

    def detect(self, text: str, entities: list[ExtractedEntity]) -> ProposedPortalAction | None:
        text = text or ""
        if not self.enabled or not text.strip() or (self._exclude and self._exclude.search(text)):
            return None
        found: list[tuple[int, str, str]] = []  # (position, action type, target id)
        m = self._deactivate.search(text) if self._deactivate else None
        if m is not None and self._is_request(text, m.start()):
            hit = self._deactivate_target(text, m.start(), entities)
            if hit is not None:
                found.append((m.start(), *hit))
        plates = [e for e in entities if e.label == "vehicle_reg"]
        drivers = [e for e in entities if e.label in ("driver_partner_id", "driver_name")]
        r = self._reassign.search(text) if self._reassign else None
        weak = self._weak.search(text) if self._weak else None
        if r is not None and self._is_request(text, r.start()):
            found.append((r.start(), "reassign_vehicle", self._first_target(plates)))
        elif weak is not None and plates and drivers and not (self._info and self._info.search(text)):
            found.append((weak.start(), "reassign_vehicle", self._first_target(plates)))
        if not found:
            return None
        found.sort()
        _pos, typ, target = found[0]
        extra = [f"{t} {tid}".strip() for _p, t, tid in found[1:] if (t, tid) != (typ, target)]
        reason = "Detected from the sender's request text (rules.yaml portal_write_intent)"
        if extra:
            reason += f"; also asked: {', '.join(extra)}"
        return ProposedPortalAction(type=typ, target_id=target, reason=reason)  # type: ignore[arg-type]

    # ------------------------------------------------------------------ helpers
    def _is_request(self, text: str, verb_pos: int) -> bool:
        if self._request and self._request.search(text):
            return True
        return not re.search(r"[^\W_]", text[:verb_pos])  # the verb opens the message: "Deactivate DP10452"

    @staticmethod
    def _first_target(ents: list[ExtractedEntity]) -> str:
        return (ents[0].normalised or ents[0].raw) if ents else ""

    @staticmethod
    def _pos(text: str, e: ExtractedEntity) -> int:
        for s in (e.raw, e.normalised or ""):
            i = text.find(s) if s else -1
            if i >= 0:
                return i
        return -1

    def _deactivate_target(self, text: str, verb_pos: int, entities: list[ExtractedEntity]) -> tuple[str, str] | None:
        """The entity named closest before the verb (else closest after) decides whether a driver or a vehicle is deactivated."""
        cands = [(self._pos(text, e), e) for e in entities if e.label in ("vehicle_reg", "driver_partner_id")]
        cands = [(p, e) for p, e in cands if p >= 0]
        if cands:
            before = [(p, e) for p, e in cands if p < verb_pos]
            p, e = max(before, key=lambda x: x[0]) if before else min(cands, key=lambda x: x[0])
            return ("deactivate_vehicle" if e.label == "vehicle_reg" else "deactivate_driver", e.normalised or e.raw)
        # no ID in the text: a clear noun still makes it a write request; code asks for the missing ID (R01)
        drv = bool(self._driver_n and self._driver_n.search(text))
        veh = bool(self._vehicle_n and self._vehicle_n.search(text))
        if drv and not veh:
            return "deactivate_driver", ""
        if veh and not drv:
            return "deactivate_vehicle", ""
        return None
