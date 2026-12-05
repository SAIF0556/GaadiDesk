from __future__ import annotations

import itertools

from app.policy.rules import RuleEngine
from eval.calibrate_thresholds import MONEY, choose, cross_validate, folds, is_spike, module_ok, score
from tests.unit.policy.conftest import classification, make_ev


def item(n, module, label, top, margin):
    return {"id": f"e{n:02d}", "n": n, "label_module": label, "module": module, "probs": {module: top}, "margin": margin}


def test_module_ok_matches_rule_engine(rules_cfg, modules_cfg):
    for top, margin, t_top, t_margin in itertools.product((0.2, 0.44, 0.45, 0.6), (0.0, 0.09, 0.10, 0.5), (0.3, 0.45), (0.05, 0.10)):
        cfg = {**rules_cfg, "thresholds": {**rules_cfg["thresholds"], "module_top": t_top, "module_margin": t_margin}}
        c = classification("bug", module="assignment", mp=top, mmargin=margin)
        _, ok = RuleEngine(cfg, modules_cfg)._module(make_ev(classification=c))
        assert ok == module_ok(c.module_probs, c.module, c.module_margin, t_top, t_margin)


def test_score_counts_correct_wrong_and_asked():
    items = [item(1, "assignment", "assignment", 0.7, 0.5),   # right, confident
             item(2, "payouts", "maintenance", 0.6, 0.4),     # wrong, confident, money
             item(3, "assignment", None, 0.6, 0.4),           # no label module: a confident route is wrong
             item(4, "onboarding", "onboarding", 0.3, 0.02)]  # not confident -> asked
    s = score(items, 0.45, 0.10, wrong_cost=3)
    assert (s["correct"], s["wrong"], s["asked"], s["wrong_money"], s["utility"]) == (1, 2, 1, 1, -5)
    assert "payouts" in MONEY


def test_choose_prefers_plateau_point_nearest_current_and_respects_money_guard():
    # right modules sit at 0.6, wrong ones at 0.25: every threshold in 0.30..0.55 ties, so the current value is kept
    items = [item(i, "assignment", "assignment", 0.6, 0.4) for i in range(1, 7)] + \
            [item(i, "onboarding", "assignment", 0.25, 0.05) for i in range(7, 13)]
    assert choose(items, (0.45, 0.10)) == (0.45, 0.10)
    # a wrong money route at 0.5 makes any threshold that admits it ineligible, even if it scores higher elsewhere
    money = items + [item(13, "payouts", "maintenance", 0.5, 0.4)]
    t, m = choose(money, (0.55, 0.10))
    assert score(money, t, m)["wrong_money"] == 0


def test_is_spike_flags_isolated_optimum():
    # one wrong route at 0.49 and one right route at 0.495: 0.50 looks best but 0.45 and 0.55 are clearly worse
    items = [item(1, "assignment", "onboarding", 0.49, 0.4), item(2, "assignment", "onboarding", 0.47, 0.4),
             item(3, "assignment", "onboarding", 0.46, 0.4), item(4, "assignment", "assignment", 0.495, 0.4),
             item(5, "assignment", "assignment", 0.6, 0.4)]
    assert score(items, 0.50, 0.10)["utility"] > score(items, 0.45, 0.10)["utility"] + 1
    assert is_spike(items, (0.50, 0.10))
    flat = [item(i, "assignment", "assignment", 0.7, 0.5) for i in range(1, 5)]
    assert not is_spike(flat, (0.45, 0.10))


def test_cross_validate_uses_disjoint_parity_folds():
    items = [item(i, "assignment", "assignment" if i % 3 else "onboarding", 0.3 + 0.03 * i, 0.3) for i in range(1, 21)]
    f = folds(items)
    assert not {i["id"] for i in f["odd"]} & {i["id"] for i in f["even"]} and len(f["odd"]) == len(f["even"]) == 10
    rows = cross_validate(items, (0.45, 0.10))
    assert [r["hold"] for r in rows] == ["even", "odd"]
    assert all(r["current"]["n"] == 10 for r in rows)
