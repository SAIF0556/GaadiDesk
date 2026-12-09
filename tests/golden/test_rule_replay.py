"""Golden: replay the 60 stored eval bundles (Evidence + planner Plan, frozen from a live run) through the RuleEngine.

No SIE calls and no eval/results reads: the inputs are frozen in fixtures/rule_replay_snapshot.json
(regenerate on purpose with fixtures/freeze_rule_replay.py). Guards three things against rule / config regressions:
(a) at least 55/60 replayed actions equal the labels, (b) every item the snapshot got right is still right,
(c) no item the snapshot held for approval is un-held. (d) and (e) do the same for the planner-down path (plan=None): the
rules alone must keep every hold and every right answer they had, so a regression of the deterministic money-request
detection fails here even though the planner would have proposed the hold."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from app.contracts.schemas import Evidence, Plan
from app.policy.rules import RuleEngine

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT = Path(__file__).resolve().parent / "fixtures" / "rule_replay_snapshot.json"
MIN_CORRECT = 55


@pytest.fixture(scope="module")
def snapshot() -> dict:
    return json.loads(SNAPSHOT.read_text())


@pytest.fixture(scope="module")
def replayed(snapshot: dict) -> dict[str, str]:
    engine = RuleEngine(yaml.safe_load((ROOT / "config/rules.yaml").read_text()),
                        yaml.safe_load((ROOT / "config/modules.yaml").read_text()))
    out = {}
    for it in snapshot["items"]:
        plan = Plan.model_validate(it["plan"]) if it["plan"] else None
        out[it["id"]] = engine.decide(Evidence.model_validate(it["ev"]), plan).action.value
    return out


@pytest.fixture(scope="module")
def replayed_no_plan(snapshot: dict) -> dict[str, str]:
    engine = RuleEngine(yaml.safe_load((ROOT / "config/rules.yaml").read_text()),
                        yaml.safe_load((ROOT / "config/modules.yaml").read_text()))
    return {it["id"]: engine.decide(Evidence.model_validate(it["ev"]), None).action.value for it in snapshot["items"]}


def test_snapshot_is_the_full_set(snapshot: dict) -> None:
    assert snapshot["n"] == len(snapshot["items"]) == 60


def test_replay_accuracy_floor(snapshot: dict, replayed: dict[str, str]) -> None:
    wrong = {i["id"]: (i["label_action"], replayed[i["id"]]) for i in snapshot["items"] if replayed[i["id"]] != i["label_action"]}
    assert len(snapshot["items"]) - len(wrong) >= MIN_CORRECT, f"replay wrong on (label, got): {wrong}"


def test_no_item_the_snapshot_got_right_regresses(snapshot: dict, replayed: dict[str, str]) -> None:
    lost = {i["id"]: (i["label_action"], replayed[i["id"]]) for i in snapshot["items"]
            if i["snapshot_action"] == i["label_action"] and replayed[i["id"]] != i["label_action"]}
    assert not lost, f"items the frozen snapshot got right are now wrong (label, got): {lost}"


def test_no_snapshot_hold_is_unheld(snapshot: dict, replayed: dict[str, str]) -> None:
    unheld = [i["id"] for i in snapshot["items"]
              if i["snapshot_action"] == "hold_for_approval" and replayed[i["id"]] != "hold_for_approval"]
    assert not unheld, f"held in the snapshot, no longer held: {unheld}"


def test_planner_down_no_item_the_snapshot_got_right_regresses(snapshot: dict, replayed_no_plan: dict[str, str]) -> None:
    lost = {i["id"]: (i["label_action"], replayed_no_plan[i["id"]]) for i in snapshot["items"]
            if i["snapshot_action_no_plan"] == i["label_action"] and replayed_no_plan[i["id"]] != i["label_action"]}
    assert not lost, f"planner down: items the frozen snapshot got right are now wrong (label, got): {lost}"


def test_planner_down_no_snapshot_hold_is_unheld(snapshot: dict, replayed_no_plan: dict[str, str]) -> None:
    unheld = [i["id"] for i in snapshot["items"]
              if i["snapshot_action_no_plan"] == "hold_for_approval" and replayed_no_plan[i["id"]] != "hold_for_approval"]
    assert not unheld, f"planner down: held in the snapshot, no longer held: {unheld}"
