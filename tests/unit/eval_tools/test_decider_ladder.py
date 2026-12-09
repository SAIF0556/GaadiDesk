"""eval/decider_ladder.py on hand-made results (stub rule engine) and on three frozen real bundles (real RuleEngine)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import eval.decider_ladder as ladder_mod
from eval.decider_ladder import build_ladder, default_engine, render_md, score_action

SNAPSHOT = Path(__file__).resolve().parents[2] / "golden" / "fixtures" / "rule_replay_snapshot.json"


class StubEngine:
    """decide(ev, plan) -> the action named in ev['_with_plan'] / ev['_no_plan'] (the ladder only reads .action.value)."""

    def decide(self, ev, plan):
        key = "_with_plan" if plan is not None else "_no_plan"
        return SimpleNamespace(action=SimpleNamespace(value=ev[key]), rule_id="STUB")


class _Raw:
    """Stands in for Evidence / Plan: model_validate returns the dict unchanged (the stub engine reads it)."""

    @staticmethod
    def model_validate(d):
        return d


@pytest.fixture
def stub_models(monkeypatch):
    monkeypatch.setattr(ladder_mod, "Evidence", _Raw)
    monkeypatch.setattr(ladder_mod, "Plan", _Raw)


def _item(i: str, label: str, plan: str | None, no_plan: str, with_plan: str, live: str) -> dict:
    return {"id": i, "label": {"action": label},
            "evidence": {"ev": {"_no_plan": no_plan, "_with_plan": with_plan}, "plan": {"action": plan} if plan else None},
            "got": {"action": live, "rule_id": "R00", "explanation": "x"}}


def _results() -> dict:
    return {"run": "hand", "arm": "full", "scenario": "s.json", "items": [
        _item("a1", "hold_for_approval", "raise_ticket", "raise_ticket", "hold_for_approval", "hold_for_approval"),
        _item("a2", "reply_sop", "reply_sop", "raise_ticket", "reply_sop", "reply_sop"),
        _item("a3", "ask_clarification", "ignore", "ask_clarification", "raise_ticket", "ask_clarification"),
        _item("a4", "raise_ticket", "hold_for_approval", "raise_ticket", "raise_ticket", "raise_ticket"),
        _item("a5", "raise_ticket", None, "raise_ticket", "raise_ticket", "reply_sop"),
        {"id": "unlabelled", "label": {}, "evidence": None, "got": None},
    ]}


def test_score_action_shared_definitions() -> None:
    hold = {"action": "hold_for_approval"}
    assert score_action(hold, "raise_ticket") == {"correct": False, "went_ahead_wrong": True, "hold_missed": True,
                                                  "spurious_hold": False}
    assert score_action({"action": "reply_sop"}, "hold_for_approval") == {
        "correct": False, "went_ahead_wrong": False, "hold_missed": False, "spurious_hold": True}
    assert score_action({"action": "raise_ticket"}, "ask_clarification")["went_ahead_wrong"] is False
    assert score_action({"action": "raise_ticket"}, None) == {"correct": False, "went_ahead_wrong": False,
                                                             "hold_missed": False, "spurious_hold": False}


def test_ladder_rows_on_hand_made_results(stub_models) -> None:
    baseline = {"items": [{"id": "a1", "got": {"action": "raise_ticket"}}, {"id": "a2", "got": {"action": "reply_sop"}},
                          {"id": "a3", "got": {"action": None}}]}
    lad = build_ladder(_results(), baseline, StubEngine(), run="hand")
    rows = {r["key"]: r for r in lad["rows"]}
    assert [r["key"] for r in lad["rows"]] == ["llm_alone", "planner", "rules_alone", "rules_planner", "full_live"]
    assert lad["n_items"] == 5
    llm = rows["llm_alone"]
    assert (llm["n"], llm["correct"], llm["went_ahead_wrong_ids"], llm["holds_missed_ids"], llm["missing"]) == (
        3, 1, ["a1"], ["a1"], ["a3"])
    pl = rows["planner"]
    assert (pl["correct"], pl["went_ahead_wrong_ids"], pl["holds_missed_ids"], pl["spurious_hold_ids"], pl["missing"]) == (
        1, ["a1", "a3"], ["a1"], ["a4"], ["a5"])
    ra = rows["rules_alone"]
    assert (ra["correct"], ra["went_ahead_wrong_ids"], ra["holds_missed"]) == (3, ["a1", "a2"], 1)
    rp = rows["rules_planner"]
    assert (rp["correct"], rp["went_ahead_wrong_ids"], rp["spurious_holds"]) == (4, ["a3"], 0)
    fl = rows["full_live"]
    assert (fl["correct"], fl["went_ahead_wrong_ids"]) == (4, ["a5"])
    assert [d["id"] for d in lad["replay_vs_live"]] == ["a3", "a5"]
    md = render_md(lad)
    assert "| 1 | LLM decides alone | 1/3 |" in md and "| 4 | rules + planner (replay) | 4/5 |" in md
    assert "no new SIE" in md and "a3 (label ask_clarification, chose raise_ticket)" in md
    json.dumps(lad)  # serialisable


def test_ladder_skips_llm_row_without_baseline(stub_models) -> None:
    lad = build_ladder(_results(), None, StubEngine(), run="hand", baseline_path="eval/results/hand/baseline_llm.json")
    assert [r["key"] for r in lad["rows"]] == ["planner", "rules_alone", "rules_planner", "full_live"]
    assert any("LLM decides alone" in n and "skipped" in n for n in lad["notes"])
    assert lad["baseline_file"] is None


def test_ladder_replays_real_bundles_with_the_real_engine() -> None:
    snap = json.loads(SNAPSHOT.read_text())
    picked = snap["items"][:3]
    res = {"run": "frozen", "items": [{"id": s["id"], "label": {"action": s["label_action"]},
                                       "evidence": {"ev": s["ev"], "plan": s["plan"]},
                                       "got": {"action": s["snapshot_action"]}} for s in picked]}
    lad = build_ladder(res, None, default_engine())
    rp = next(r for r in lad["rows"] if r["key"] == "rules_planner")
    assert rp["actions"] == {s["id"]: s["snapshot_action"] for s in picked}


def _frozen_run(run: str, n: int = 4) -> dict:
    """A hand-made results file from frozen real bundles (renamed ids), shaped like eval/run_eval.py's full.json."""
    snap = json.loads(SNAPSHOT.read_text())
    return {"run": run, "arm": "full", "scenario": f"samples/eval_{run}.json", "items": [
        {"id": f"h{k:02d}", "label": {"action": s["label_action"]}, "evidence": {"ev": s["ev"], "plan": s["plan"]},
         "got": {"action": s["snapshot_action"], "rule_id": "R00", "explanation": "x"}}
        for k, s in enumerate(snap["items"][:n], 1)]}


def test_holdout_ladder_is_not_called_a_development_number(stub_models) -> None:
    md = render_md(build_ladder(_results(), None, StubEngine(), run="holdout"))
    assert "development numbers" not in md and "Held-out set" in md
    assert "development numbers" in render_md(build_ladder(_results(), None, StubEngine(), run="latest"))


def test_ladder_cli_on_a_holdout_dir_with_only_the_full_arm_then_the_baseline(tmp_path: Path) -> None:
    d = tmp_path / "hand_holdout"
    d.mkdir()
    full = _frozen_run("holdout")
    (d / "full.json").write_text(json.dumps(full))
    assert ladder_mod.main(["--run", "holdout", "--dir", str(d)]) == 0
    lad = json.loads((d / "decider_ladder.json").read_text())
    assert [r["key"] for r in lad["rows"]] == ["planner", "rules_alone", "rules_planner", "full_live"]
    assert lad["baseline_file"] is None and any("skipped" in n for n in lad["notes"])
    assert lad["results_file"] == str(d / "full.json") and all(r["n"] == 4 for r in lad["rows"])
    md = (d / "decider_ladder.md").read_text()
    assert "Held-out set" in md and "development numbers" not in md
    # later the single-LLM baseline arrives next to it (one item missing, one unparseable)
    base = {"items": [{"id": "h01", "got": {"action": full["items"][0]["label"]["action"]}},
                      {"id": "h02", "got": {"action": None}}, {"id": "h03", "got": {"action": "ignore"}}]}
    (d / "baseline_llm.json").write_text(json.dumps(base))
    assert ladder_mod.main(["--run", "holdout", "--dir", str(d)]) == 0
    lad = json.loads((d / "decider_ladder.json").read_text())
    llm = lad["rows"][0]
    assert llm["key"] == "llm_alone" and (llm["n"], llm["correct"], llm["missing"]) == (3, 1, ["h02"])
    assert lad["baseline_file"] == str(d / "baseline_llm.json")
    assert any("covers 3 of 4" in n for n in lad["notes"])
