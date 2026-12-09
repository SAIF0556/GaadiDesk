"""Freeze the inputs of tests/golden/test_rule_replay.py from a saved eval run (offline, no SIE calls).

    uv run python tests/golden/fixtures/freeze_rule_replay.py [eval/results/latest/full.json]

Writes tests/golden/fixtures/rule_replay_snapshot.json: per labelled item its id, label action, the stored Evidence and
Plan (as they were just before the rules ran), and the action the rule engine chose on them when the snapshot was frozen
(`snapshot_action`), and with the planner down (`snapshot_action_no_plan`, plan=None). Re-freeze only on purpose (a new live run with new evidence), never to make a failing test pass."""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402

from app.contracts.schemas import Evidence, Plan  # noqa: E402
from app.policy.rules import RuleEngine  # noqa: E402

OUT = Path(__file__).resolve().parent / "rule_replay_snapshot.json"


def main(argv: list[str]) -> int:
    src = Path(argv[0]) if argv else ROOT / "eval" / "results" / "latest" / "full.json"
    res = json.loads(src.read_text())
    engine = RuleEngine(yaml.safe_load((ROOT / "config/rules.yaml").read_text()),
                        yaml.safe_load((ROOT / "config/modules.yaml").read_text()))
    items = []
    for it in res["items"]:
        stored = it.get("evidence") or {}
        if not (it.get("label") or {}).get("action") or not stored.get("ev"):
            continue
        plan = Plan.model_validate(stored["plan"]) if stored.get("plan") else None
        ev = Evidence.model_validate(stored["ev"])
        d, dn = engine.decide(ev, plan), engine.decide(ev, None)  # with the stored plan, and with the planner down
        items.append({"id": it["id"], "label_action": it["label"]["action"], "ev": stored["ev"], "plan": stored.get("plan"),
                      "snapshot_action": d.action.value, "snapshot_rule": d.rule_id,
                      "snapshot_action_no_plan": dn.action.value, "snapshot_rule_no_plan": dn.rule_id})
    ok = sum(i["snapshot_action"] == i["label_action"] for i in items)
    ok_np = sum(i["snapshot_action_no_plan"] == i["label_action"] for i in items)
    OUT.write_text(json.dumps({"source_run": res.get("run"), "source_finished_at": res.get("finished_at"),
                               "frozen_at": datetime.now().isoformat(timespec="seconds"),
                               "snapshot_correct": ok, "snapshot_correct_no_plan": ok_np, "n": len(items), "items": items}, ensure_ascii=False))
    print(f"wrote {OUT.relative_to(ROOT)}: {len(items)} items, snapshot replay {ok}/{len(items)} correct")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
