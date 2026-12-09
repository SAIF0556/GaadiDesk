"""Aggregate eval/results/<run>/<arm>.json into report.md (ablation table, misses) and metrics.json (the README numbers).

    uv run python eval/report.py [--run latest] [--dir <run dir, default eval/results/<run>>]

Never type the numbers into the README by hand: copy them from metrics.json / report.md.
For the `full` arm it also writes action accuracy per input format (from the scenario file) and per label language, the
cost per message and per model (from the run's sie_ledger), latency p50/p95, and the config fingerprint that
eval/run_eval.py records; metrics.json keys: by_format, by_language, cost, latency, config. Works with only full.json
(e.g. --run holdout, whose report says it is the held-out set instead of calling its numbers development numbers)."""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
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


def load(run: str, d: Path | None = None) -> dict[str, dict]:
    d = d or ROOT / "eval" / "results" / run
    return {a: rescored(json.loads((d / f"{a}.json").read_text())) for a in ARM_ORDER if (d / f"{a}.json").exists()}


def is_holdout(run: str | None, scenario: str | None) -> bool:
    """A run on the held-out set (make holdout: --run holdout, samples/eval_holdout.json), which was kept out of rule and
    prompt tuning: its report must not call its numbers development numbers."""
    return "holdout" in (run or "") or "holdout" in (scenario or "")


def paired(full: dict, other: dict, key: str) -> tuple[int, int]:
    """(items the full arm gets right and this arm gets wrong, the reverse): the honest way to read a 60-item ablation."""
    a = {i["id"]: i["scores"].get(key) for i in full["items"]}
    b = {i["id"]: i["scores"].get(key) for i in other["items"]}
    both = [k for k in a if a[k] is not None and b.get(k) is not None]
    return (sum(bool(a[k]) and not b[k] for k in both), sum(not a[k] and bool(b[k]) for k in both))


FINGERPRINT_FILES = ("config/rules.yaml", "config/modules.yaml", "config/sie_models.yaml", "app/agent/prompts.py")
FORMAT_OF_TYPE = {"text": "text", "image": "image", "audio": "voice", "voice": "voice"}


def config_fingerprint(arm: str, root: Path = ROOT) -> dict:
    """sha1 of each file that shapes a decision (missing file -> null) plus one combined sha1 over all of them and the arm.
    eval/run_eval.py stores it as the results' top-level "config" so two runs can be told apart."""
    files = {}
    for rel in FINGERPRINT_FILES:
        p = root / rel
        files[rel] = hashlib.sha1(p.read_bytes()).hexdigest() if p.exists() else None
    combined = hashlib.sha1(json.dumps({"arm": arm, "files": files}, sort_keys=True).encode()).hexdigest()
    return {"arm": arm, "files": files, "sha1": combined}


def message_formats(spec: dict) -> list[str]:
    """Formats of one scenario message: text / image / pdf / voice. A captioned image or PDF is also text; an item with
    several formats counts in each."""
    t = spec.get("type") or "text"
    if t == "document":
        f = (spec.get("file") or "").lower()
        primary = "pdf" if f.endswith(".pdf") or not f else "document"
    else:
        primary = FORMAT_OF_TYPE.get(t, t)
    out = [primary]
    if primary != "text" and (spec.get("caption") or spec.get("text")):
        out.append("text")
    return out


def scenario_formats(r: dict, root: Path = ROOT) -> dict[str, list[str]]:
    """{item id: formats} from the scenario JSON the run used (results["scenario"]); empty if the file is gone."""
    p = root / (r.get("scenario") or "")
    if not r.get("scenario") or not p.is_file():
        return {}
    return {m["id"]: message_formats(m) for m in json.loads(p.read_text()).get("messages", [])}


def _rate(k: int, n: int) -> dict:
    from eval.metrics import wilson  # noqa: PLC0415
    lo, hi = wilson(k, n)
    return {"k": k, "n": n, "rate": round(k / n, 4) if n else None, "ci95": [round(lo, 3), round(hi, 3)]}


def accuracy_by(items: list[dict], groups_of) -> dict[str, dict]:
    """Action accuracy (scores.action_ok) per group; groups_of(item) -> list of group names (an item may be in several)."""
    tally: dict[str, list[int]] = {}
    for i in items:
        if not (i.get("label") or {}).get("action"):
            continue
        for g in groups_of(i) or ["unknown"]:
            t = tally.setdefault(g, [0, 0])
            t[0] += bool((i.get("scores") or {}).get("action_ok"))
            t[1] += 1
    return {g: _rate(k, n) for g, (k, n) in sorted(tally.items())}


def by_format(r: dict, root: Path = ROOT) -> dict[str, dict]:
    fmts = scenario_formats(r, root)
    if not fmts:  # scenario file gone: no format information at all
        return {}
    return accuracy_by(r["items"], lambda i: fmts.get(i["id"], []))


def by_language(r: dict) -> dict[str, dict]:
    return accuracy_by(r["items"], lambda i: [(i.get("label") or {}).get("language") or "unknown"])


def cost_summary(r: dict) -> dict:
    """Credits per message (from items[*].credits) and calls / credits per model with share of the total (from the
    results' sie_ledger). The ledger counts every SIE call the run made; items count the calls on each incident's record."""
    per_msg = [float(i.get("credits") or 0) for i in r["items"] if i.get("got") is not None]
    calls_msg = [int(i.get("sie_calls") or 0) for i in r["items"] if i.get("got") is not None]
    ledger = r.get("sie_ledger") or {}
    tot_cr = sum(float(v.get("credits") or 0) for v in ledger.values())
    tot_calls = sum(int(v.get("calls") or 0) for v in ledger.values())
    models = {m: {"calls": int(v.get("calls") or 0), "credits": round(float(v.get("credits") or 0), 2),
                  "credit_share": round(float(v.get("credits") or 0) / tot_cr, 4) if tot_cr else None,
                  "call_share": round(int(v.get("calls") or 0) / tot_calls, 4) if tot_calls else None}
              for m, v in sorted(ledger.items(), key=lambda kv: -float(kv[1].get("credits") or 0))}
    return {
        "messages": len(per_msg),
        "credits_per_message": {"mean": round(statistics.mean(per_msg), 2) if per_msg else None,
                                "median": round(statistics.median(per_msg), 2) if per_msg else None,
                                "max": round(max(per_msg), 2) if per_msg else None},
        "calls_per_message": {"mean": round(statistics.mean(calls_msg), 2) if calls_msg else None,
                              "median": statistics.median(calls_msg) if calls_msg else None,
                              "max": max(calls_msg) if calls_msg else None},
        "items_total": {"credits": round(sum(per_msg), 2), "calls": sum(calls_msg)},
        "ledger_total": {"credits": round(tot_cr, 2), "calls": tot_calls} if ledger else None,
        "per_model": models,
    }


def latency_summary(r: dict) -> dict:
    """p50 / p95 as eval.metrics.summarise computes them (stored in the summary), plus mean and max, in ms."""
    lat = [float(i["latency_ms"]) for i in r["items"] if i.get("latency_ms")]
    stored = (r.get("summary") or {}).get("latency_ms") or {}
    if lat and not stored.get("p50"):
        s = sorted(lat)
        stored = {q: round(s[min(len(s) - 1, int(p * len(s)))], 0) for q, p in (("p50", 0.5), ("p95", 0.95))}
    return {"n": len(lat), "p50": stored.get("p50"), "p95": stored.get("p95"),
            "mean": round(statistics.mean(lat), 0) if lat else None, "max": round(max(lat), 0) if lat else None}


def _rate_cell(d: dict) -> str:
    lo, hi = d["ci95"]
    return f"{d['k']}/{d['n']} | {d['rate'] * 100:.1f}% | {lo * 100:.0f}-{hi * 100:.0f}" if d["n"] else "0/0 | n/a | n/a"


def _share(x: float | None) -> str:
    return "n/a" if x is None else f"{x * 100:.1f}%"


def breakdown_md(full: dict, root: Path = ROOT) -> tuple[list[str], dict]:
    """The per-format / per-language / cost / latency / config sections for the `full` arm, and their metrics.json keys."""
    fmt, lang, cost, lat = by_format(full, root), by_language(full), cost_summary(full), latency_summary(full)
    out = ["", "## Action accuracy by input format (`full`)", "",
           "Formats come from the scenario file: text / image / pdf / voice; a captioned image or PDF also counts as text, "
           "so an item can be in more than one row.", "", "| Format | Correct | % | Wilson 95% CI |", "|---|---|---|---|"]
    out += [f"| {g} | {_rate_cell(d)} |" for g, d in fmt.items()] or ["| (scenario file not found) | | | |"]
    out += ["", "## Action accuracy by language (`full`, label language)", "", "| Language | Correct | % | Wilson 95% CI |",
            "|---|---|---|---|"] + [f"| {g} | {_rate_cell(d)} |" for g, d in lang.items()]
    c = cost
    out += ["", "## Cost (`full`)", "",
            f"Credits per message over {c['messages']} messages: mean {c['credits_per_message']['mean']}, median "
            f"{c['credits_per_message']['median']}, max {c['credits_per_message']['max']}. SIE calls per message: mean "
            f"{c['calls_per_message']['mean']}, median {c['calls_per_message']['median']}, max {c['calls_per_message']['max']}. "
            f"Sum over items: {c['items_total']['credits']} credits, {c['items_total']['calls']} calls"
            + (f"; run ledger: {c['ledger_total']['credits']} credits, {c['ledger_total']['calls']} calls." if c["ledger_total"]
               else "; no run ledger in this results file.")]
    if c["per_model"]:
        out += ["", "| Model | Calls | Share of calls | Credits | Share of credits |", "|---|---|---|---|---|"]
        out += [f"| {m} | {v['calls']} | {_share(v['call_share'])} | {v['credits']:g} | {_share(v['credit_share'])} |"
                for m, v in c["per_model"].items()]
    out += ["", "## Latency (`full`, per message, end to end)", "",
            f"p50 {lat['p50']} ms, p95 {lat['p95']} ms, mean {lat['mean']} ms, max {lat['max']} ms over {lat['n']} messages "
            "(eval/run_eval.py runs messages in parallel, 3 workers by default, against SIE Serverless, so cold starts and "
            "queueing are included)."]
    cfg = full.get("config")
    if cfg:
        out += ["", "## Config fingerprint", "", f"Arm `{cfg.get('arm')}`, combined sha1 `{cfg.get('sha1')}`.", ""]
        out += [f"- `{f}`: `{h}`" for f, h in (cfg.get("files") or {}).items()]
    return out, {"by_format": fmt, "by_language": lang, "cost": cost, "latency": lat, "config": cfg}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", default="latest")
    ap.add_argument("--dir", help="run directory to read the arms from and write report.md / metrics.json to "
                                  "(default eval/results/<run>)")
    args = ap.parse_args(argv)
    run = args.run
    run_dir = Path(args.dir) if args.dir else ROOT / "eval" / "results" / run
    arms = load(run, run_dir)
    if "full" not in arms:
        raise SystemExit(f"no full.json under {run_dir}")
    full = arms["full"]
    S = {a: r["summary"] for a, r in arms.items()}
    if is_holdout(run, full.get("scenario")):
        caveat = "Held-out set: these items were kept out of rule and prompt tuning. CI = Wilson 95%."
    else:
        caveat = ("Rules and prompts were tuned while looking at these same 60 items, so every number here is a "
                  "**development** number, optimistic for unseen traffic. CI = Wilson 95%.")
    out = [f"# Ablation report ({run})", "",
           f"Scenario `{full['scenario']}`, {S['full']['n_items']} labelled messages, each its own incident; real SIE calls, "
           f"mock Fleet Portal and ticketing. {caveat}", "",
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
    if len(arms) == 1:  # e.g. --run holdout: no ablation arms, so no empty table
        out += ["", "## Paired difference against `full`", "", "Only the `full` arm is in this run: no ablation to compare."]
    else:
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
    extra_md, extra = breakdown_md(full, ROOT)
    out += extra_md
    d = run_dir
    (d / "report.md").write_text("\n".join(out) + "\n")
    metrics = {"run": run, "n_items": S["full"]["n_items"],
               "arms": {a: {k: S[a][k] for k in ("action_acc", "kind_acc", "match_ok", "sop_ok", "false_accepts", "money_unheld",
                                                 "spurious_holds", "latency_ms", "sie_calls")} for a in S}}
    metrics.update(extra)  # new keys (full arm): by_format, by_language, cost, latency, config
    (d / "metrics.json").write_text(json.dumps(metrics, indent=2))
    print("\n".join(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
