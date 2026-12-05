"""Plate matcher (spec 10.1, deterministic, no SIE). exact -> rapidfuzz + last-4 blocking -> slot-aware weighted
edit distance -> suffix mode -> decision in COST units (never rounded confidences)."""

from __future__ import annotations

import re
from collections.abc import Iterable

from rapidfuzz import fuzz, process

from app.contracts.schemas import Candidate, MatchResult, VehicleRec
from app.matching.plate_regex import SEP, canonicalise
from app.matching.weighted_lev import EPS, weighted_distance

DEFAULTS = {"plate_accept": 0.90, "plate_no_match": 0.75, "margin_cost": 1.0}
SUFFIX_RE = re.compile(r"\s*\d{3,4}\s*")
SUFFIX_SINGLE_CONF = 0.80  # a suffix hit is always confirmed with the sender
SUFFIX_MULTI_CONF = 0.55


class PlateMatcher:
    def __init__(self, catalogue: list[VehicleRec], thresholds: dict | None = None):
        self.thresholds = {**DEFAULTS, **{k: v for k, v in (thresholds or {}).items() if k in DEFAULTS}}
        self.by_canon: dict[str, VehicleRec] = {v.reg_canonical: v for v in catalogue}
        self.canons: list[str] = list(self.by_canon)
        self.by_last4: dict[str, list[str]] = {}
        self.by_prefix: dict[str, list[str]] = {}  # same state + RTO + series: the part people get right, the number wrong
        for c in self.canons:
            self.by_last4.setdefault(c[-4:], []).append(c)
            self.by_prefix.setdefault(c[:6], []).append(c)

    # ------------------------------------------------------------------ helpers
    def _cand(self, canon: str, conf: float, reasons: list[str]) -> Candidate:
        v = self.by_canon[canon]
        return Candidate(id=canon, display=v.reg_display, confidence=round(max(0.0, min(1.0, conf)), 4), reasons=reasons)

    def _result(self, query: str, status: str, method: str, best: Candidate | None, alts: Iterable[Candidate]) -> MatchResult:
        t = self.thresholds
        return MatchResult(entity_label="vehicle_reg", query=query, status=status, best=best, alternatives=list(alts)[:3],
                           method=method, thresholds={"accept": t["plate_accept"], "margin_cost": t["margin_cost"],
                                                      "no_match": t["plate_no_match"]})

    @staticmethod
    def _cap_voice(result: MatchResult, origin_format: str) -> MatchResult:
        """Voice-sourced IDs are always confirmed: capped at ambiguous unless exact."""
        if origin_format == "asr" and result.status == "matched" and result.method != "exact":
            result.status = "ambiguous"
            if result.best:
                result.best.reasons.append("heard in a voice note, so confirm with the sender")
        return result

    # ------------------------------------------------------------------ main
    def match(self, query: str, *, origin_format: str = "text", arm: str = "full",
              context_plates: Iterable[str] = ()) -> MatchResult:
        """`context_plates` (optional) are plates already present in this conversation thread; a suffix query that fits
        exactly one of them is accepted as that vehicle."""
        raw = query
        if SUFFIX_RE.fullmatch(raw or ""):
            return self._cap_voice(self._suffix(raw, raw.strip(), context_plates), origin_format)
        q = canonicalise(raw or "")
        slot_aware = arm != "no_ocr_fix"
        if len(q) < 5:
            return self._result(raw, "no_match", "weighted_edit", None, [])

        if q in self.by_canon:
            others = self._nearest(q, slot_aware, exclude=q, limit=2)
            return self._result(raw, "matched", "exact", self._cand(q, 1.0, ["exact canonical match"]),
                                [self._cand(c, cf, r) for c, _, cf, r in others])

        ranked = self._nearest(q, slot_aware, limit=4)
        if not ranked:
            return self._result(raw, "no_match", "weighted_edit", None, [])
        best_c, best_cost, best_conf, best_reasons = ranked[0]
        runner_cost = ranked[1][1] if len(ranked) > 1 else None
        t = self.thresholds
        if best_conf < t["plate_no_match"] - EPS:
            status = "no_match"
        elif best_conf >= t["plate_accept"] - EPS and (runner_cost is None or runner_cost - best_cost >= t["margin_cost"] - EPS):
            status = "matched"
        else:
            status = "ambiguous"
        best = self._cand(best_c, best_conf, best_reasons)
        if status == "ambiguous" and runner_cost is not None and runner_cost - best_cost < t["margin_cost"] - EPS:
            best.reasons.append("runner-up is within one full edit")
        result = self._result(raw, status, "weighted_edit", best, [self._cand(c, cf, r) for c, _, cf, r in ranked[1:]])
        return self._cap_voice(result, origin_format)

    def _nearest(self, q: str, slot_aware: bool, *, exclude: str | None = None, limit: int = 4) -> list[tuple[str, float, float, list[str]]]:
        """Candidates -> [(canon, cost, conf, reasons)] sorted by cost, then canonical."""
        pool = [c for c, score, _ in process.extract(q, self.canons, scorer=fuzz.ratio, limit=10, score_cutoff=70)]
        if q[-4:].isdigit():
            pool += self.by_last4.get(q[-4:], [])
        if len(q) >= 6:
            pool += self.by_prefix.get(q[:6], [])
        seen: dict[str, tuple[float, float, list[str]]] = {}
        for c in pool:
            if c == exclude or c in seen:
                continue
            cost, reasons = weighted_distance(q, c, slot_aware=slot_aware)
            seen[c] = (cost, 1.0 - cost / len(c), reasons)
        ranked = sorted(((c, *v) for c, v in seen.items()), key=lambda r: (r[1], r[0]))
        return ranked[:limit]

    def _suffix(self, raw: str, digits: str, context_plates: Iterable[str]) -> MatchResult:
        hits = sorted(c for c in self.canons if c.endswith(digits))
        if not hits:
            return self._result(raw, "no_match", "suffix", None, [])
        ctx = {canonicalise(p) for p in context_plates}
        in_thread = [h for h in hits if h in ctx]
        if len(in_thread) == 1:
            return self._result(raw, "matched", "suffix",
                                self._cand(in_thread[0], 0.95, [f"ends in {digits} and is the vehicle already in this thread"]),
                                [self._cand(h, SUFFIX_MULTI_CONF, [f"also ends in {digits}"]) for h in hits if h != in_thread[0]])
        if len(hits) == 1:
            return self._result(raw, "ambiguous", "suffix",
                                self._cand(hits[0], SUFFIX_SINGLE_CONF, [f"only fleet vehicle ending in {digits}; confirm with the sender"]), [])
        cands = [self._cand(h, SUFFIX_MULTI_CONF, [f"ends in {digits}"]) for h in hits]
        return self._result(raw, "ambiguous", "suffix", cands[0], cands[1:])


def separators_removed(text: str) -> str:
    return SEP.sub("", text).upper()
