"""Replay the rule engine offline over a saved eval run (no SIE calls) with different thresholds.

    uv run python eval/replay_rules.py eval/results/dev2/full.json [--sweep]

Each saved item carries the Evidence and the planner's Plan as they were just before the rules ran, so changing a
threshold in config/rules.yaml can be scored in seconds. Tune on one half (e01-e30), report on the other (e31-e60) and
on all 60; the numbers are development numbers either way (the set is ours, 60 items)."""

from __future__ import annotations

import argparse
import itertools
import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.contracts.schemas import Evidence, Plan  # noqa: E402
from app.policy.rules import RuleEngine  # noqa: E402


def load(path: str):
    d = json.loads(Path(path).read_text())
    items = [i for i in d["items"] if i.get("evidence")]
    return d, items


def replay(items: list[dict], overrides: dict | None = None) -> dict:
    rules_cfg = yaml.safe_load((ROOT / "config/rules.yaml").read_text())
    modules_cfg = yaml.safe_load((ROOT / "config/modules.yaml").read_text())
    rules_cfg["thresholds"].update(overrides or {})
    engine = RuleEngine(rules_cfg, modules_cfg)
    out = {}
    for it in items:
        ev = Evidence.model_validate(it["evidence"]["ev"])
        plan = Plan.model_validate(it["evidence"]["plan"]) if it["evidence"]["plan"] else None
        d = engine.decide(ev, plan)
        out[it["id"]] = (d.action.value, d.rule_id)
    return out


def acc(items, res, ids=None):
    sel = [i for i in items if ids is None or i["id"] in ids]
    k = sum(res[i["id"]][0] == i["label"]["action"] for i in sel)
    return k, len(sel)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("run_json")
    ap.add_argument("--sweep", action="store_true")
    a = ap.parse_args()
    _, items = load(a.run_json)
    ids = [i["id"] for i in items]
    half_a, half_b = set(ids[: len(ids) // 2]), set(ids[len(ids) // 2:])
    base = replay(items)
    print("current config: all %d/%d  tune-half %d/%d  held-out half %d/%d" % (*acc(items, base), *acc(items, base, half_a), *acc(items, base, half_b)))
    if not a.sweep:
        for i in items:
            if base[i["id"]][0] != i["label"]["action"]:
                print(i["id"], i["label"]["action"], "->", base[i["id"]])
        return 0
    grid = {"kind_top": [0.25, 0.30, 0.35, 0.40, 0.5], "kind_margin": [0.0, 0.05, 0.10, 0.15],
            "module_top": [0.20, 0.25, 0.30, 0.45], "module_margin": [0.0, 0.03, 0.05, 0.10]}
    rows = []
    for combo in itertools.product(*grid.values()):
        ov = dict(zip(grid, combo))
        res = replay(items, ov)
        rows.append((acc(items, res, half_a)[0], acc(items, res, half_b)[0], acc(items, res)[0], ov))
    rows.sort(key=lambda r: (-r[0], -r[2]))
    print("best on tune half (tune, held-out, all):")
    for r in rows[:8]:
        print(r)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
