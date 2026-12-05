"""Driver matching: DP ids (deterministic) and driver names (rapidfuzz -> bge-m3 -> Qwen3-Reranker, with abstention)."""

from __future__ import annotations

import math
import re

from rapidfuzz import fuzz, process
from rapidfuzz.distance import Levenshtein

from app.contracts.schemas import Candidate, MatchResult

EMBED_MODEL = "BAAI/bge-m3"
RERANK_MODEL = "Qwen/Qwen3-Reranker-4B"
NAME_DEFAULTS = {"name_accept": 0.45, "name_margin": 0.25, "name_ask": 0.10}
HONORIFICS = {"mr", "mrs", "shri", "sri", "sir", "ji", "bhai", "bhaiya", "driver", "partner", "madam", "bhaiyya", "saab", "sahab"}
_DP = re.compile(r"^(?:DP|DRV|D)?[-\s]?(\d{4,8})$", re.IGNORECASE)


def canonical_dp(raw: str) -> str | None:
    m = _DP.match((raw or "").strip())
    return f"DP{m.group(1)}" if m else None


def match_driver_id(query: str, known: dict[str, dict]) -> MatchResult:
    """Exact (after normalising DP-20931 / dp 20931 / D20931) -> matched. One digit off -> ambiguous (confirm).
    Anything further -> no_match. `known` maps dp_id -> driver record."""
    thresholds = {"accept": 1.0, "no_match": 0.75}
    canon = canonical_dp(query)
    if canon is None:
        return MatchResult(entity_label="driver_partner_id", query=query, status="no_match", method="exact", thresholds=thresholds)
    if canon in known:
        rec = known[canon]
        return MatchResult(entity_label="driver_partner_id", query=query, status="matched", method="exact", thresholds=thresholds,
                           best=Candidate(id=canon, display=f"{rec.get('name', canon)} ({canon})", confidence=1.0,
                                          reasons=["exact driver partner id"]))
    near = sorted(((d, Levenshtein.distance(canon, d)) for d in known), key=lambda x: (x[1], x[0]))[:3]
    cands = [Candidate(id=d, display=f"{known[d].get('name', d)} ({d})", confidence=round(1 - dist / len(d), 4),
                       reasons=[f"{dist} character(s) different"]) for d, dist in near]
    if cands and cands[0].confidence >= thresholds["no_match"]:
        return MatchResult(entity_label="driver_partner_id", query=query, status="ambiguous", method="weighted_edit",
                           best=cands[0], alternatives=cands[1:], thresholds=thresholds)
    return MatchResult(entity_label="driver_partner_id", query=query, status="no_match", method="weighted_edit",
                       best=cands[0] if cands else None, alternatives=cands[1:], thresholds=thresholds)


def _tokens(text: str) -> list[str]:
    return [t for t in re.split(r"[^\wऀ-ॿ]+", (text or "").lower()) if len(t) >= 2 and t not in HONORIFICS]


def _cos(a: list[float], b: list[float]) -> float:
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return float(sum(x * y for x, y in zip(a, b)) / (na * nb)) if na and nb else 0.0  # float(): SIE vectors are numpy float32


def _aliases(rec: dict) -> list[str]:
    out = [rec.get("name") or ""]
    if rec.get("name_deva"):
        out.append(rec["name_deva"])
    return [a for a in out if a]


def match_driver_name(sie, query: str, candidates: list[dict], *, hub: str | None, trace_id: str,
                      thresholds: dict | None = None, arm: str = "full") -> MatchResult:
    """`candidates` are driver records (dp_id, name, name_deva?, hub, status). rapidfuzz keeps the top 20, bge-m3 and the
    reranker score each alias; the best alias per driver is its score. Accept needs a high score, a clear lead, a shared
    name word, and the hub (if known) to agree. A whole name equal to exactly one driver's name is accepted outright."""
    th = {**NAME_DEFAULTS, **(thresholds or {})}
    tdict = {"accept": th["name_accept"], "margin": th["name_margin"], "no_match": th["name_ask"]}
    q = (query or "").strip()
    q_toks = _tokens(q)
    if not q_toks or not candidates:
        return MatchResult(entity_label="driver_name", query=query, status="no_match", method="sie_embed_rerank", thresholds=tdict)

    # 1) lexical shortlist: top 20 drivers by best alias similarity
    alias_rows = [(i, a) for i, rec in enumerate(candidates) for a in _aliases(rec)]
    scored = process.extract(q, [a for _, a in alias_rows], scorer=fuzz.WRatio, limit=60)
    top_idx: list[int] = []
    for _, _, pos in scored:
        di = alias_rows[pos][0]
        if di not in top_idx:
            top_idx.append(di)
        if len(top_idx) == 20:
            break
    short = [candidates[i] for i in top_idx]

    # whole-name exact match owned by exactly one driver
    exact = [r for r in short if q.lower() in {a.lower() for a in _aliases(r)}]
    if len(exact) == 1:
        r = exact[0]
        return MatchResult(entity_label="driver_name", query=query, status="matched", method="exact", thresholds=tdict,
                           best=_cand(r, 1.0, ["whole name equals one driver's name"]))

    # 2) embeddings (bge-m3 dense) and 3) reranker per alias
    items = [(r, a) for r in short for a in _aliases(r)]
    emb = sie.encode(EMBED_MODEL, [{"id": "q", "text": q}] + [{"id": f"a{n}", "text": a} for n, (_, a) in enumerate(items)],
                     output_types=["dense"], step="sie.encode", trace_id=trace_id)
    qv = emb[0]["dense"]
    cos = {n: _cos(qv, emb[n + 1]["dense"]) for n in range(len(items))}
    rr = sie.score(RERANK_MODEL, {"text": q}, [{"id": f"a{n}", "text": a} for n, (_, a) in enumerate(items)],
                   step="sie.score", trace_id=trace_id)
    by_id = {s["item_id"]: float(s["score"]) for s in rr["scores"]}
    per_driver: dict[str, dict] = {}
    for n, (r, alias) in enumerate(items):
        score = by_id.get(f"a{n}", 0.0)
        cur = per_driver.get(r["dp_id"])
        if cur is None or score > cur["score"]:
            per_driver[r["dp_id"]] = {"rec": r, "score": score, "alias": alias, "cos": cos[n]}
    ranked = sorted(per_driver.values(), key=lambda d: (-d["score"], d["rec"]["dp_id"]))

    def shares_word(rec: dict) -> bool:
        toks = {t for a in _aliases(rec) for t in _tokens(a)}
        return any(fuzz.ratio(qt, tt) >= 85 for qt in q_toks for tt in toks)

    out: list[Candidate] = []
    for d in ranked[:4]:
        why = [f"reranker {d['score']:.2f} on '{d['alias']}'", f"embedding similarity {d['cos']:.2f}"]
        out.append(_cand(d["rec"], d["score"], why))
    best = ranked[0]
    second = ranked[1]["score"] if len(ranked) > 1 else 0.0
    hub_ok = hub is None or not best["rec"].get("hub") or str(best["rec"]["hub"]).lower() == hub.lower()
    lex = shares_word(best["rec"])
    if best["score"] >= th["name_accept"] and best["score"] - second >= th["name_margin"] and lex and hub_ok:
        status = "matched"
    elif best["score"] >= th["name_ask"] and lex:
        status = "ambiguous"
        if not hub_ok:
            out[0].reasons.append(f"hub differs ({best['rec'].get('hub')} vs {hub})")
        elif best["score"] - second < th["name_margin"]:
            out[0].reasons.append("another driver scores close")
    else:
        status = "no_match"
        if not lex:
            out[0].reasons.append("shares no name word with this driver")
    return MatchResult(entity_label="driver_name", query=query, status=status, method="sie_embed_rerank",
                       best=out[0], alternatives=out[1:], thresholds=tdict)


def _cand(rec: dict, conf: float, reasons: list[str]) -> Candidate:
    hub = f", {rec['hub']}" if rec.get("hub") else ""
    return Candidate(id=rec["dp_id"], display=f"{rec.get('name', rec['dp_id'])} ({rec['dp_id']}{hub})",
                     confidence=round(max(0.0, min(1.0, conf)), 4), reasons=reasons)
