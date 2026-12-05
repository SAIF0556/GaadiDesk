"""Aggregate eval/results/<run>/<arm>.json into report.md (ablation table, misses) and metrics.json (the README numbers).

    uv run python eval/report.py [--run latest]

Never type the numbers into the README by hand: copy them from metrics.json / report.md."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
ARM_ORDER = ["full", "no_rerank", "no_decide", "no_ocr_fix", "no_portal_rules", "decide_on_gloss"]
ARM_NOTE = {
    "full": "everything on",
    "no_rerank": "Qwen3-Reranker-4B off: bge-m3 dense/sparse order only",
    "no_decide": "GLiNER2.5-Decide off: keyword rules classify",
    "no_ocr_fix": "plain Levenshtein instead of slot-aware OCR-confusion costs",
    "no_portal_rules": "portal-state rules (R05/R08) off: text classification alone",
    "decide_on_gloss": "Decide also sees an English gloss (Hy-MT2-1.8B), max-pooled",
}


def pct(d: dict | None) -> str:
    if not d or d.get("rate") is None:
        return "n/a"
    lo, hi = d["ci95"]
    return f"{d['rate'] * 100:.1f}% ({d['k']}/{d['n']}, CI {lo * 100:.0f}-{hi * 100:.0f})"


def rescored(r: dict) -> dict:
    """Recompute false_accept from the stored match results with the current definition (eval.metrics.false_accept), so
    results written before a metric fix report consistently."""
    from eval.metrics import false_accept  # noqa: PLC0415
    for i in r["items"]:
        got = i.get("got")
        if got is not None and i["label"]:
            ms = [{"status": m["status"], "best": {"id": m["best"]}} for m in got["matches"]]
            i["scores"]["false_accept"] = false_accept(i["label"], ms)
    r["summary"]["false_accepts"] = sum(bool(i["scores"].get("false_accept")) for i in r["items"])
    return r


def load(run: str) -> dict[str, dict]:
    d = ROOT / "eval" / "results" / run
    return {a: rescored(json.loads((d / f"{a}.json").read_text())) for a in ARM_ORDER if (d / f"{a}.json").exists()}


def paired(full: dict, other: dict, key: str) -> tuple[int, int]:
    """(items the full arm gets right and this arm gets wrong, the reverse): the honest way to read a 60-item ablation."""
    a = {i["id"]: i["scores"].get(key) for i in full["items"]}
    b = {i["id"]: i["scores"].get(key) for i in other["items"]}
    both = [k for k in a if a[k] is not None and b.get(k) is not None]
    return (sum(bool(a[k]) and not b[k] for k in both), sum(not a[k] and bool(b[k]) for k in both))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", default="latest")
    run = ap.parse_args().run
    arms = load(run)
    if "full" not in arms:
        raise SystemExit(f"no full.json under eval/results/{run}")
    full = arms["full"]
    S = {a: r["summary"] for a, r in arms.items()}
    out = [f"# Ablation report ({run})", "",
           f"Scenario `{full['scenario']}`, {S['full']['n_items']} labelled messages, each its own incident; real SIE calls, "
           "mock Fleet Portal and ticketing. Rules and prompts were tuned while looking at these same 60 items, so every number "
           "here is a **development** number, optimistic for unseen traffic. CI = Wilson 95%.", "",
           "## Arms", "",
           "| Arm | Action correct | Kind | Plate/ID match | SOP top-1 or cited | False accepts | Money unheld | p50 / p95 s | SIE calls |",
           "|---|---|---|---|---|---|---|---|---|"]
    for a in ARM_ORDER:
        if a not in S:
            continue
        s = S[a]
        out.append(f"| `{a}` | {pct(s['action_acc'])} | {pct(s['kind_acc'])} | {pct(s['match_ok'])} | {pct(s['sop_ok'])} | "
                   f"{s['false_accepts']} | {s['money_unheld']} | {(s['latency_ms']['p50'] or 0) / 1000:.1f} / "
                   f"{(s['latency_ms']['p95'] or 0) / 1000:.1f} | {s['sie_calls']} |")
    out += ["", "What each arm turns off:", ""] + [f"- `{a}`: {ARM_NOTE[a]}" for a in ARM_ORDER if a in S]
    out += ["", "## Paired difference against `full`", "",
            "Counts of items where `full` is right and the arm is wrong (lost) and the reverse (gained). With 60 items, a "
            "difference of one or two items is noise.", "",
            "| Arm | action lost / gained | match lost / gained | SOP lost / gained | kind lost / gained |", "|---|---|---|---|---|"]
    for a in ARM_ORDER[1:]:
        if a in arms:
            row = [paired(full, arms[a], k) for k in ("action_ok", "match_ok", "sop_ok", "kind_ok")]
            out.append(f"| `{a}` | " + " | ".join(f"{x} / {y}" for x, y in row) + " |")
    errs = [(a, i["id"], i["error"]) for a, r in arms.items() for i in r["items"] if i.get("error")]
    norec = {a: s["no_record"] for a, s in S.items() if s["no_record"]}
    out += ["", "## Misses in the `full` arm (action)", "", "| Item | Case | Expected | Got | Rule | Why |", "|---|---|---|---|---|---|"]
    for i in full["items"]:
        if not i["scores"].get("action_ok"):
            g = i.get("got") or {}
            out.append(f"| {i['id']} | {i.get('case') or ''} | {i['label'].get('action')} | {g.get('action')} | {g.get('rule_id')} | "
                       f"{(g.get('explanation') or '')[:110].replace('|', '/')} |")
    if errs or norec:
        out += ["", "## Errors", "", f"Items with no record per arm: {norec or 'none'}", ""] + [f"- {a} {i}: {e}" for a, i, e in errs]
    degraded = {a: s["degraded_items"] for a, s in S.items() if s["degraded_items"]}
    out += ["", f"Degraded items (an SIE fallback was used) per arm: {degraded or 'none'}."]
    out += ["", "## Cost and latency (`full`)", "",
            f"{S['full']['sie_calls']} SIE calls over {S['full']['n_items']} messages "
            f"({S['full']['sie_calls'] / S['full']['n_items']:.1f} per message); wall {S['full'].get('wall_s')} s with 3 workers."]
    d = ROOT / "eval" / "results" / run
    (d / "report.md").write_text("\n".join(out) + "\n")
    metrics = {"run": run, "n_items": S["full"]["n_items"],
               "arms": {a: {k: S[a][k] for k in ("action_acc", "kind_acc", "match_ok", "sop_ok", "false_accepts", "money_unheld",
                                                 "spurious_holds", "latency_ms", "sie_calls")} for a in S}}
    (d / "metrics.json").write_text(json.dumps(metrics, indent=2))
    print("\n".join(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
