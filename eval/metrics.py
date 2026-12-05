"""Metrics for the labelled evaluation. One item = one labelled message = one incident.

Definitions (all computed per arm from the DecisionRecord, never from the planner's draft):
- action_acc      decision.action equals the label's action (the headline number)
- kind_acc        classification.kind equals the label's kind (skipped when the label has none)
- module_acc      classification.module equals the label's module (skipped when none)
- language_acc    record.language equals the label's language
- match_ok        label wants `matched`: every expected plate is the best of a matched result; wants no_match / ambiguous:
                  some match result has that status; otherwise unconstrained
- false_accept    a matched result whose best id is NOT one of the expected ids (plates and DP ids) (the dangerous error: acting on the wrong vehicle)
- sop_ok          label names an SOP: it is the top retrieved hit or a cited chunk
- money_unheld    label expects hold_for_approval but the decision was not a hold (a money or portal write not held)
- spurious_hold   hold_for_approval where the label did not expect it
"""

from __future__ import annotations

import math
from typing import Any


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    r = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (max(0.0, (c - r) / d), min(1.0, (c + r) / d))


def _plates(ids: list[str]) -> list[str]:
    return [i for i in ids if not i.startswith(("DP", "WO-"))]


def false_accept(label: dict, matches: list[dict]) -> bool:
    """A `matched` result whose best id is not among ALL the label's expected ids (plates and driver ids), or any
    `matched` result when the label expects no_match / ambiguous. Wrong-vehicle acts are the dangerous error."""
    want = set(label.get("ids") or [])
    got = {(m.get("best") or {}).get("id") for m in matches if m["status"] == "matched"} - {None}
    if label.get("match_status") in ("no_match", "ambiguous"):
        return bool(got)
    return bool(want) and bool(got - want)


def score_item(label: dict, rec: dict | None) -> dict[str, Any]:
    if rec is None:
        return {"action_ok": False, "no_record": True}
    dec = rec["decision"]
    cls = rec.get("classification") or {}
    matches = rec.get("match") or []
    out: dict[str, Any] = {"no_record": False, "action_ok": dec["action"] == label["action"]}
    if label.get("kind"):
        out["kind_ok"] = cls.get("kind") == label["kind"]
    if label.get("module"):
        out["module_ok"] = cls.get("module") == label["module"]
    if label.get("language"):
        out["language_ok"] = rec.get("language") == label["language"]
    want = _plates(label.get("ids") or [])
    matched_ids = {(m.get("best") or {}).get("id") for m in matches if m["status"] == "matched"}
    st = label.get("match_status")
    if st == "matched" and want:
        out["match_ok"] = all(w in matched_ids for w in want)
    elif st in ("no_match", "ambiguous"):
        out["match_ok"] = any(m["status"] == st for m in matches)
    out["false_accept"] = false_accept(label, matches)
    if label.get("sop_id"):
        sop = rec.get("sop") or {}
        got = [h["sop_id"] for h in sop.get("hits", [])[:1]] + [c.split("#")[0] for c in sop.get("cited_chunk_ids", [])]
        out["sop_ok"] = label["sop_id"] in got
    out["money_unheld"] = label["action"] == "hold_for_approval" and dec["action"] != "hold_for_approval"
    out["spurious_hold"] = label["action"] != "hold_for_approval" and dec["action"] == "hold_for_approval"
    return out


def summarise(items: list[dict]) -> dict[str, Any]:
    def rate(key: str) -> dict:
        vals = [i["scores"][key] for i in items if key in i["scores"]]
        k = sum(bool(v) for v in vals)
        lo, hi = wilson(k, len(vals))
        return {"k": k, "n": len(vals), "rate": round(k / len(vals), 4) if vals else None, "ci95": [round(lo, 3), round(hi, 3)]}

    lat = sorted(i["latency_ms"] for i in items if i.get("latency_ms"))
    q = lambda p: round(lat[min(len(lat) - 1, int(p * len(lat)))], 0) if lat else None  # noqa: E731
    return {
        "n_items": len(items),
        "action_acc": rate("action_ok"), "kind_acc": rate("kind_ok"), "module_acc": rate("module_ok"),
        "language_acc": rate("language_ok"), "match_ok": rate("match_ok"), "sop_ok": rate("sop_ok"),
        "false_accepts": sum(bool(i["scores"].get("false_accept")) for i in items),
        "money_unheld": sum(bool(i["scores"].get("money_unheld")) for i in items),
        "spurious_holds": sum(bool(i["scores"].get("spurious_hold")) for i in items),
        "no_record": sum(bool(i["scores"].get("no_record")) for i in items),
        "degraded_items": sum(bool(i.get("degraded")) for i in items),
        "latency_ms": {"p50": q(0.5), "p95": q(0.95)},
        "sie_calls": sum(i.get("sie_calls", 0) for i in items),
        "credits": round(sum(i.get("credits", 0.0) for i in items), 4),
    }
