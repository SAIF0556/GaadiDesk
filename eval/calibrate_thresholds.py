"""Offline 2-fold cross-validation of the module thresholds (`module_top`, `module_margin`). No SIE calls.

    uv run python eval/calibrate_thresholds.py [eval/results/latest/full.json] [--wrong-cost 3]

Each saved item carries Decide's module probabilities. The module decision is replayed exactly as
`RuleEngine._module` makes it (confident route only when top >= module_top AND margin >= module_margin), and scored
against the label module:

    correct = routed to the labelled module        wrong = routed to another module, or routed when the label has none
    asked   = not confident (falls to the `other` pod / a clarifying question), neither good nor bad on its own

Utility = correct - wrong_cost * wrong (a wrong confident route is worse than a question). Money guard: a candidate is
rejected if it has more wrong routes touching a money module (routed or labelled payouts/maintenance) than the current
config. Selection rule (anti-overfit): on the tuning fold take every grid point within one item of the best utility (the
plateau), then pick the plateau point closest to the current config (fewest grid steps), ties to the higher thresholds.
A pick is only adopted if it is not a spike: on all items, utility at the pick must be within one item of the utility one grid
step either side (same margin). Folds: odd-numbered items vs even-numbered items; tune on one, report on the other, and
vice versa."""

from __future__ import annotations

import argparse
import itertools
import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

MONEY = {"payouts", "maintenance"}  # maintenance covers service invoices; payouts is `money_module` in modules.yaml
TOPS = [round(0.20 + 0.05 * i, 2) for i in range(9)]       # 0.20 .. 0.60
MARGINS = [round(0.05 * i, 2) for i in range(5)]           # 0.00 .. 0.20
PLATEAU = 1                                                # items of utility within which grid points count as tied


def module_ok(module_probs: dict[str, float], module: str, margin: float, top_thr: float, margin_thr: float) -> bool:
    """Same condition as RuleEngine._module."""
    return float((module_probs or {}).get(module, 0.0)) >= top_thr and margin >= margin_thr


def load_items(path: Path) -> list[dict]:
    """[{id, n, label_module, module, probs, margin}] for items that have a stored classification."""
    d = json.loads(path.read_text())
    out = []
    for it in d["items"]:
        c = ((it.get("evidence") or {}).get("ev") or {}).get("classification")
        if not c:
            continue
        out.append({"id": it["id"], "n": int("".join(ch for ch in it["id"] if ch.isdigit())),
                    "label_module": (it.get("label") or {}).get("module"), "module": c["module"],
                    "probs": c.get("module_probs") or {}, "margin": float(c.get("module_margin", 0.0))})
    return out


def score(items: list[dict], top_thr: float, margin_thr: float, wrong_cost: float = 3.0) -> dict:
    correct = wrong = asked = wrong_money = 0
    for it in items:
        if not module_ok(it["probs"], it["module"], it["margin"], top_thr, margin_thr):
            asked += 1
            continue
        if it["module"] == it["label_module"]:
            correct += 1
        else:
            wrong += 1
            wrong_money += it["module"] in MONEY or it["label_module"] in MONEY
    return {"correct": correct, "wrong": wrong, "asked": asked, "wrong_money": wrong_money, "n": len(items),
            "utility": correct - wrong_cost * wrong}


def choose(items: list[dict], current: tuple[float, float], wrong_cost: float = 3.0) -> tuple[float, float]:
    """Plateau pick on `items` (see module docstring). Falls back to `current` if nothing passes the money guard."""
    base = score(items, *current, wrong_cost)
    grid = [(t, m) for t, m in itertools.product(TOPS, MARGINS)
            if score(items, t, m, wrong_cost)["wrong_money"] <= base["wrong_money"]]
    if not grid:
        return current
    best = max(score(items, t, m, wrong_cost)["utility"] for t, m in grid)
    plateau = [(t, m) for t, m in grid if score(items, t, m, wrong_cost)["utility"] >= best - PLATEAU]

    def dist(p: tuple[float, float]) -> float:
        return abs(p[0] - current[0]) / 0.05 + abs(p[1] - current[1]) / 0.05

    return min(plateau, key=lambda p: (dist(p), -p[0], -p[1]))


def is_spike(items: list[dict], pick: tuple[float, float], wrong_cost: float = 3.0) -> bool:
    """True when the pick beats a neighbouring module_top (one 0.05 step either side) by more than the plateau width."""
    u = score(items, *pick, wrong_cost)["utility"]
    for dt in (-0.05, 0.05):
        t = round(pick[0] + dt, 2)
        if t in TOPS and u - score(items, t, pick[1], wrong_cost)["utility"] > PLATEAU:
            return True
    return False


def folds(items: list[dict]) -> dict[str, list[dict]]:
    return {"odd": [i for i in items if i["n"] % 2 == 1], "even": [i for i in items if i["n"] % 2 == 0]}


def cross_validate(items: list[dict], current: tuple[float, float], wrong_cost: float = 3.0) -> list[dict]:
    f = folds(items)
    rows = []
    for tune, hold in (("odd", "even"), ("even", "odd")):
        pick = choose(f[tune], current, wrong_cost)
        rows.append({"tune": tune, "hold": hold, "pick": pick,
                     "tuned": score(f[hold], *pick, wrong_cost), "current": score(f[hold], *current, wrong_cost)})
    return rows


def _fmt(s: dict) -> str:
    return f"correct {s['correct']:2d} wrong {s['wrong']} (money {s['wrong_money']}) asked {s['asked']:2d} utility {s['utility']:+.0f}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("run_json", nargs="?", default=str(ROOT / "eval/results/latest/full.json"))
    ap.add_argument("--wrong-cost", type=float, default=3.0)
    a = ap.parse_args()
    items = load_items(Path(a.run_json))
    t = yaml.safe_load((ROOT / "config/rules.yaml").read_text())["thresholds"]
    current = (float(t["module_top"]), float(t["module_margin"]))
    print(f"{len(items)} items with stored classification; current module_top={current[0]} module_margin={current[1]}; "
          f"wrong_cost={a.wrong_cost}\n")

    lab = [i for i in items if i["label_module"]]
    ok_top = [i["probs"].get(i["module"], 0.0) for i in lab if i["module"] == i["label_module"]]
    bad_top = [i["probs"].get(i["module"], 0.0) for i in lab if i["module"] != i["label_module"]]
    q = lambda xs, p: sorted(xs)[min(len(xs) - 1, int(p * len(xs)))]  # noqa: E731
    print("top-module probability, labelled items: right module n=%d median %.2f p10 %.2f | wrong module n=%d median %.2f p90 %.2f"
          % (len(ok_top), q(ok_top, .5), q(ok_top, .1), len(bad_top), q(bad_top, .5), q(bad_top, .9)))

    print("\nAll 60 at the current config:        ", _fmt(score(items, *current, a.wrong_cost)))
    print("\nGrid on all items (utility; rows module_top, cols module_margin %s):" % MARGINS)
    for tp in TOPS:
        print("  %.2f  " % tp + "  ".join("%+4.0f" % score(items, tp, m, a.wrong_cost)["utility"] for m in MARGINS))

    print("\n2-fold cross-validation (tune on one parity, report on the other):")
    rows = cross_validate(items, current, a.wrong_cost)
    for r in rows:
        print(f"  tune {r['tune']:4s} -> picks top={r['pick'][0]:.2f} margin={r['pick'][1]:.2f}")
        print(f"    held-out {r['hold']:4s} tuned   : {_fmt(r['tuned'])}")
        print(f"    held-out {r['hold']:4s} current : {_fmt(r['current'])}")
    gain = sum(r["tuned"]["utility"] - r["current"]["utility"] for r in rows)
    extra_wrong = sum(r["tuned"]["wrong"] - r["current"]["wrong"] for r in rows)
    extra_money = sum(r["tuned"]["wrong_money"] - r["current"]["wrong_money"] for r in rows)
    same = rows[0]["pick"] == rows[1]["pick"]
    print(f"\n  held-out utility gain over current: {gain:+.0f}; extra wrong routes: {extra_wrong:+d}; "
          f"extra money-module wrong routes: {extra_money:+d}; both folds pick the same values: {same}")
    pick = rows[0]["pick"]
    spike = same and pick != current and is_spike(items, pick, a.wrong_cost)
    if same and pick != current:
        print(f"  pick {pick} is a spike on all items (beats a neighbouring module_top by more than {PLATEAU} item): {spike}")
    stable = same and pick != current and not spike and gain > 0 and extra_money <= 0 and extra_wrong <= 0
    print("  verdict:", f"CHANGE supported: module_top={pick[0]} module_margin={pick[1]}" if stable
          else "NO CHANGE: no stable, non-spike gain with fewer wrong routes; keep the current thresholds")

    print("\nRoutes that would be wrong at module_top=0.20 / margin=0.00 (what loosening buys):")
    for i in items:
        if module_ok(i["probs"], i["module"], i["margin"], 0.20, 0.0) and i["module"] != i["label_module"]:
            print("  %s routed %s (%.2f, margin %.2f) label %s" % (i["id"], i["module"], i["probs"].get(i["module"], 0), i["margin"],
                                                              i["label_module"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
