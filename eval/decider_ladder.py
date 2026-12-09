"""Decider ladder: the same labelled items, five ways of choosing the action. Offline: no SIE calls.

    uv run python eval/decider_ladder.py --run latest [--results eval/results/<run>/full.json] \
        [--baseline eval/results/<run>/baseline_llm.json] [--dir <run dir, default eval/results/<run>>]

Writes <run dir>/decider_ladder.md and decider_ladder.json, one row per decider (a held-out run, e.g. --run holdout with
only full.json and later baseline_llm.json, is labelled as such instead of as development numbers):
1. LLM decides alone              baseline_llm.json (eval/baseline_llm.py): one Qwen3.8 call per message; no matcher, no
                                  portal rules, no rule table, no guard. Skipped with a note when the file is absent.
2. planner's own choice           the action of the planner's Plan stored in the results file (same SIE evidence, no rules)
3. rules alone (no planner)       RuleEngine replay with plan=None
4. rules + planner (replay)       RuleEngine replay with the stored Plan
5. full live system (with guard)  the action the live run recorded (items[*].got.action)

"replay" = the rule engine (app/policy/rules.py with config/rules.yaml and config/modules.yaml as they are now) re-run on
the Evidence stored in the results file (items[*].evidence.ev, captured just before the rules ran). No new SIE calls. A
replay uses today's code and config, so it can differ from what the live run decided if either changed since the run.

Shared definitions (the "LLM decides alone" baseline uses the same; `score_action` is the one implementation):
- correct           the decider's action equals the label's action
- went_ahead_wrong  the decider chose raise_ticket, reply_sop or ignore and the label wanted a different action
- holds_missed      label hold_for_approval, the decider did not hold (eval.metrics: money_unheld)
- spurious_holds    the decider held, the label did not (eval.metrics: spurious_hold)
A missing decision (no stored plan, no record, unparseable output) is not correct and never counts as going ahead."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402

from app.contracts.schemas import Evidence, Plan  # noqa: E402
from app.ingest.redact import mask  # noqa: E402
from app.policy.rules import RuleEngine  # noqa: E402
from eval.metrics import score_item, wilson  # noqa: E402
from eval.report import is_holdout  # noqa: E402

GO_AHEAD = ("raise_ticket", "reply_sop", "ignore")
ROWS: tuple[tuple[str, str, str], ...] = (
    ("llm_alone", "LLM decides alone",
     "baseline_llm.json: one Qwen3.8 call per message decides; no matcher, portal rules, rule table or guard"),
    ("planner", "planner's own choice (same SIE evidence, no rules)",
     "the action in the planner's Plan stored with each item, before the rules ran"),
    ("rules_alone", "rules alone (no planner)", "RuleEngine replay on the stored Evidence with plan=None"),
    ("rules_planner", "rules + planner (replay)", "RuleEngine replay on the stored Evidence with the stored Plan"),
    ("full_live", "full live system (with guard)", "the action the live run recorded (got.action), after the reply guard"),
)
DEFINITIONS = {
    "correct": "the decider's action equals the label's action",
    "went_ahead_wrong": "the decider chose raise_ticket, reply_sop or ignore and the label wanted a different action",
    "holds_missed": "label hold_for_approval, the decider did not hold (eval.metrics money_unheld)",
    "spurious_holds": "the decider held, the label did not (eval.metrics spurious_hold)",
    "missing": "no decision (no stored plan, no record, unparseable output): not correct, never counted as going ahead",
}


def score_action(label: dict, action: str | None) -> dict[str, bool]:
    """The four shared measures for one item; correct / hold missed / spurious hold come from eval.metrics.score_item."""
    s = score_item(label, {"decision": {"action": action}})
    return {"correct": bool(s["action_ok"]),
            "went_ahead_wrong": action in GO_AHEAD and action != label["action"],
            "hold_missed": bool(s["money_unheld"]),
            "spurious_hold": bool(s["spurious_hold"])}


def default_engine() -> RuleEngine:
    rules_cfg = yaml.safe_load((ROOT / "config" / "rules.yaml").read_text())
    modules_cfg = yaml.safe_load((ROOT / "config" / "modules.yaml").read_text())
    return RuleEngine(rules_cfg, modules_cfg)


def labelled(results: dict) -> list[dict]:
    return [i for i in results.get("items", []) if (i.get("label") or {}).get("action")]


def replay_action(engine: RuleEngine, item: dict, *, with_plan: bool) -> str | None:
    """The rule engine's action on the item's stored Evidence (and Plan); None when the item has no stored evidence."""
    stored = item.get("evidence") or {}
    if not stored.get("ev"):
        return None
    plan = Plan.model_validate(stored["plan"]) if with_plan and stored.get("plan") else None
    return engine.decide(Evidence.model_validate(stored["ev"]), plan).action.value


def decider_actions(results: dict, baseline: dict | None, engine: RuleEngine) -> dict[str, dict[str, str | None]]:
    """{row key: {item id: action or None}}. The LLM row holds only the items the baseline file covers."""
    items = labelled(results)
    out: dict[str, dict[str, str | None]] = {}
    if baseline is not None:
        b = {i["id"]: (i.get("got") or {}).get("action") for i in baseline.get("items", [])}
        out["llm_alone"] = {i["id"]: b[i["id"]] for i in items if i["id"] in b}
    out["planner"] = {i["id"]: ((i.get("evidence") or {}).get("plan") or {}).get("action") for i in items}
    out["rules_alone"] = {i["id"]: replay_action(engine, i, with_plan=False) for i in items}
    out["rules_planner"] = {i["id"]: replay_action(engine, i, with_plan=True) for i in items}
    out["full_live"] = {i["id"]: (i.get("got") or {}).get("action") for i in items}
    return out


def summarise_row(key: str, title: str, source: str, labels: dict[str, dict], actions: dict[str, str | None]) -> dict:
    ids = [i for i in labels if i in actions]
    per = {i: score_action(labels[i], actions[i]) for i in ids}
    k, n = sum(p["correct"] for p in per.values()), len(ids)
    lo, hi = wilson(k, n)

    def pick(m: str) -> list[str]:
        return [i for i in ids if per[i][m]]

    return {
        "key": key, "decider": title, "source": source, "n": n, "correct": k,
        "correct_pct": round(100 * k / n, 1) if n else None, "ci95": [round(lo, 3), round(hi, 3)],
        "went_ahead_wrong": len(pick("went_ahead_wrong")), "went_ahead_wrong_ids": pick("went_ahead_wrong"),
        "went_ahead_wrong_detail": [{"id": i, "label": labels[i]["action"], "chose": actions[i]} for i in pick("went_ahead_wrong")],
        "holds_missed": len(pick("hold_missed")), "holds_missed_ids": pick("hold_missed"),
        "spurious_holds": len(pick("spurious_hold")), "spurious_hold_ids": pick("spurious_hold"),
        "wrong_ids": [i for i in ids if not per[i]["correct"]],
        "missing": [i for i in ids if actions[i] is None],
        "actions": {i: actions[i] for i in ids},
    }


def build_ladder(results: dict, baseline: dict | None, engine: RuleEngine, *, run: str = "", results_path: str = "",
                 baseline_path: str = "") -> dict[str, Any]:
    items = labelled(results)
    labels = {i["id"]: i["label"] for i in items}
    acts = decider_actions(results, baseline, engine)
    rows, notes = [], []
    for key, title, source in ROWS:
        if key not in acts:
            notes.append(f"Row '{title}' skipped: no baseline file at {baseline_path or 'eval/results/<run>/baseline_llm.json'} "
                         "(run eval/baseline_llm.py first).")
            continue
        row = summarise_row(key, title, source, labels, acts[key])
        rows.append(row)
        if row["n"] < len(items):
            notes.append(f"Row '{title}' covers {row['n']} of {len(items)} items (the others are not in its file).")
        if row["missing"]:
            notes.append(f"Row '{title}': no decision for {', '.join(row['missing'])} (counted as not correct).")
    no_ev = [i["id"] for i in items if not (i.get("evidence") or {}).get("ev")]
    if no_ev:
        notes.append(f"No stored evidence (cannot replay) for: {', '.join(no_ev)}.")
    # where the rules + planner replay and the live run disagree, with the live rule that made the difference
    live = {i["id"]: i.get("got") or {} for i in items}
    diffs = [{"id": i, "label": labels[i]["action"], "replay": acts["rules_planner"][i], "live": live[i].get("action"),
              "live_rule": live[i].get("rule_id"), "live_explanation": mask((live[i].get("explanation") or "")[:200])}
             for i in labels if acts["rules_planner"][i] != live[i].get("action")]
    return {"run": run, "results_file": results_path, "baseline_file": baseline_path if baseline is not None else None,
            "results_run_name": results.get("run"), "arm": results.get("arm"), "scenario": results.get("scenario"),
            "finished_at": results.get("finished_at"), "config": results.get("config"), "n_items": len(items),
            "generated_at": datetime.now().isoformat(timespec="seconds"), "definitions": DEFINITIONS,
            "rows": rows, "notes": notes, "replay_vs_live": diffs}


def _pct(row: dict) -> str:
    if not row["n"]:
        return "n/a"
    lo, hi = row["ci95"]
    return f"{row['correct_pct']:.1f}% (CI {lo * 100:.0f}-{hi * 100:.0f})"


def render_md(lad: dict) -> str:
    when = f", finished {lad['finished_at']}" if lad.get("finished_at") else ""
    caveat = ("Held-out set: these items were kept out of rule and prompt tuning."
              if is_holdout(lad.get("run"), lad.get("scenario")) else
              "These are development numbers: rules and prompts were tuned on this set.")
    out = [f"# Decider ladder (run `{lad['run']}`)", "",
           f"Results file `{lad['results_file']}` (run name `{lad.get('results_run_name')}`, arm `{lad.get('arm')}`{when}, "
           f"scenario `{lad.get('scenario')}`, {lad['n_items']} labelled messages). Every row decides the action for the "
           "same items. **replay** means the rule engine re-run offline on the SIE evidence stored in that file (no new SIE "
           f"calls), with today's `app/policy/rules.py` and `config/rules.yaml`. {caveat}", "",
           "| # | Decider | Correct | % (Wilson 95% CI) | Went ahead wrong | Holds missed | Spurious holds |",
           "|---|---|---|---|---|---|---|"]
    for n, row in enumerate(lad["rows"], 1):
        out.append(f"| {n} | {row['decider']} | {row['correct']}/{row['n']} | {_pct(row)} | {row['went_ahead_wrong']} | "
                   f"{row['holds_missed']} | {row['spurious_holds']} |")
    out += ["", "Definitions:", ""] + [f"- **{k}**: {v}" for k, v in lad["definitions"].items()]
    out += ["", "Where each row's action comes from:", ""] + [f"- {r['decider']}: {r['source']}" for r in lad["rows"]]
    if lad["notes"]:
        out += ["", "Notes:", ""] + [f"- {x}" for x in lad["notes"]]
    out += ["", "## Went ahead wrongly, per decider", ""]
    for row in lad["rows"]:
        det = ", ".join(f"{d['id']} (label {d['label']}, chose {d['chose']})" for d in row["went_ahead_wrong_detail"])
        out.append(f"- **{row['decider']}** ({row['went_ahead_wrong']}): {det or 'none'}")
    out += ["", "## Holds missed and spurious holds, per decider", ""]
    for row in lad["rows"]:
        out.append(f"- **{row['decider']}**: holds missed {', '.join(row['holds_missed_ids']) or 'none'}; "
                   f"spurious holds {', '.join(row['spurious_hold_ids']) or 'none'}")
    out += ["", "## Where the rules + planner replay and the live run differ", ""]
    if lad["replay_vs_live"]:
        out += ["The live run also had the reply guard (a draft that fails it is re-decided: R12/R13, and a failed "
                "reply_sop or question goes to ops as a ticket) and the code and config of its own day.", "",
                "| Item | Label | Replay | Live | Live rule | Live explanation |", "|---|---|---|---|---|---|"]
        for d in lad["replay_vs_live"]:
            out.append(f"| {d['id']} | {d['label']} | {d['replay']} | {d['live']} | {d['live_rule']} | "
                       f"{d['live_explanation'].replace('|', '/')} |")
    else:
        out.append("None: the replay chose the live action on every item.")
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--run", default="latest")
    ap.add_argument("--results", help="results JSON (default eval/results/<run>/full.json)")
    ap.add_argument("--baseline", help="LLM-alone baseline JSON (default eval/results/<run>/baseline_llm.json)")
    ap.add_argument("--dir", help="run directory: default home of the results and baseline files and where the ladder "
                                  "is written (default eval/results/<run>)")
    a = ap.parse_args(argv)
    run_dir = Path(a.dir) if a.dir else ROOT / "eval" / "results" / a.run
    res_path = Path(a.results) if a.results else run_dir / "full.json"
    base_path = Path(a.baseline) if a.baseline else run_dir / "baseline_llm.json"
    if not res_path.exists():
        raise SystemExit(f"no results file at {res_path}")
    results = json.loads(res_path.read_text())
    baseline = json.loads(base_path.read_text()) if base_path.exists() else None

    def rel(p: Path) -> str:
        p = p.resolve()
        return str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p)

    lad = build_ladder(results, baseline, default_engine(), run=a.run, results_path=rel(res_path), baseline_path=rel(base_path))
    run_dir.mkdir(parents=True, exist_ok=True)
    md = render_md(lad)
    (run_dir / "decider_ladder.md").write_text(md)
    (run_dir / "decider_ladder.json").write_text(json.dumps(lad, ensure_ascii=False, indent=2))
    print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
