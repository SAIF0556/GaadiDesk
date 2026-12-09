"""eval/report.py additions: per-format / per-language accuracy, cost, latency, config fingerprint (hand-made results)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from eval.report import (breakdown_md, by_format, by_language, config_fingerprint, cost_summary, latency_summary,
                         message_formats)


def _scenario(tmp: Path) -> str:
    msgs = [{"id": "t1", "type": "text", "text": "hi"},
            {"id": "i1", "type": "image", "file": "media/a.png", "caption": "dekho"},
            {"id": "i2", "type": "image", "file": "media/b.png"},
            {"id": "p1", "type": "document", "file": "media/c.pdf", "caption": "invoice"},
            {"id": "v1", "type": "audio", "file": "media/d.ogg"}]
    (tmp / "scn.json").write_text(json.dumps({"messages": msgs}))
    return "scn.json"


def _item(i: str, ok: bool, lang: str, credits: float, calls: int, lat: float | None) -> dict:
    return {"id": i, "label": {"action": "raise_ticket", "language": lang}, "got": {"action": "x"},
            "scores": {"action_ok": ok}, "credits": credits, "sie_calls": calls, "latency_ms": lat}


def _results(tmp: Path) -> dict:
    items = [_item("t1", True, "en", 100, 10, 1000), _item("i1", False, "hi-Latn", 300, 14, 3000),
             _item("i2", True, "hi-Latn", 200, 12, 2000), _item("p1", True, "hi-Deva", 500, 16, 5000),
             _item("v1", False, "hi-Deva", 400, 13, 4000)]
    return {"arm": "full", "scenario": _scenario(tmp), "items": items, "summary": {"latency_ms": {"p50": 3000, "p95": 5000}},
            "sie_ledger": {"m/a": {"calls": 60, "credits": 1200.0, "ms": 1}, "m/b": {"calls": 5, "credits": 300.0, "ms": 1}}}


def test_message_formats() -> None:
    assert message_formats({"type": "text", "text": "x"}) == ["text"]
    assert message_formats({"type": "image", "file": "a.png"}) == ["image"]
    assert message_formats({"type": "image", "file": "a.png", "caption": "c"}) == ["image", "text"]
    assert message_formats({"type": "document", "file": "a.PDF"}) == ["pdf"]
    assert message_formats({"type": "audio", "file": "a.ogg"}) == ["voice"]


def test_per_format_counts_an_item_in_each_of_its_formats(tmp_path: Path) -> None:
    f = by_format(_results(tmp_path), root=tmp_path)
    assert {g: (d["k"], d["n"]) for g, d in f.items()} == {
        "image": (1, 2), "pdf": (1, 1), "text": (2, 3), "voice": (0, 1)}
    assert f["text"]["rate"] == round(2 / 3, 4) and len(f["text"]["ci95"]) == 2


def test_per_format_without_scenario_file_is_empty(tmp_path: Path) -> None:
    r = _results(tmp_path)
    r["scenario"] = "gone.json"
    assert by_format(r, root=tmp_path) == {}


def test_per_language(tmp_path: Path) -> None:
    lang = by_language(_results(tmp_path))
    assert {g: (d["k"], d["n"]) for g, d in lang.items()} == {"en": (1, 1), "hi-Deva": (1, 2), "hi-Latn": (1, 2)}


def test_cost_summary(tmp_path: Path) -> None:
    c = cost_summary(_results(tmp_path))
    assert c["messages"] == 5
    assert c["credits_per_message"] == {"mean": 300.0, "median": 300.0, "max": 500.0}
    assert c["calls_per_message"] == {"mean": 13.0, "median": 13, "max": 16}
    assert c["items_total"] == {"credits": 1500.0, "calls": 65}
    assert c["ledger_total"] == {"credits": 1500.0, "calls": 65}
    assert list(c["per_model"]) == ["m/a", "m/b"]
    assert c["per_model"]["m/a"]["credit_share"] == 0.8 and c["per_model"]["m/b"]["call_share"] == round(5 / 65, 4)


def test_cost_summary_without_ledger(tmp_path: Path) -> None:
    r = _results(tmp_path)
    del r["sie_ledger"]
    c = cost_summary(r)
    assert c["ledger_total"] is None and c["per_model"] == {} and c["items_total"]["credits"] == 1500.0


def test_latency_uses_stored_quantiles_and_falls_back(tmp_path: Path) -> None:
    r = _results(tmp_path)
    assert latency_summary(r) == {"n": 5, "p50": 3000, "p95": 5000, "mean": 3000.0, "max": 5000.0}
    r["summary"] = {}
    lat = latency_summary(r)
    assert (lat["p50"], lat["p95"]) == (3000.0, 5000.0)


def test_config_fingerprint(tmp_path: Path) -> None:
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "rules.yaml").write_text("a: 1\n")
    fp = config_fingerprint("full", root=tmp_path)
    assert fp["arm"] == "full" and fp["files"]["config/modules.yaml"] is None
    assert fp["files"]["config/rules.yaml"] == hashlib.sha1(b"a: 1\n").hexdigest()
    assert len(fp["sha1"]) == 40
    assert config_fingerprint("no_rerank", root=tmp_path)["sha1"] != fp["sha1"]
    (tmp_path / "config" / "rules.yaml").write_text("a: 2\n")
    assert config_fingerprint("full", root=tmp_path)["sha1"] != fp["sha1"]


def test_breakdown_md_and_metrics_keys(tmp_path: Path) -> None:
    r = _results(tmp_path)
    r["config"] = config_fingerprint("full", root=tmp_path)
    md, keys = breakdown_md(r, root=tmp_path)
    assert set(keys) == {"by_format", "by_language", "cost", "latency", "config"}
    text = "\n".join(md)
    assert "| text | 2/3 | 66.7% |" in text and "| hi-Deva | 1/2 | 50.0% |" in text
    assert "| m/a | 60 | 92.3% | 1200 | 80.0% |" in text and "p50 3000 ms" in text and r["config"]["sha1"] in text
    json.dumps(keys)


def test_breakdown_md_with_a_zero_credit_ledger(tmp_path: Path) -> None:
    """A SIE_FAKE run records calls with 0 credits: shares are n/a, not a crash."""
    r = _results(tmp_path)
    r["sie_ledger"] = {"m/a": {"calls": 3, "credits": 0.0, "ms": 1}}
    md, keys = breakdown_md(r, root=tmp_path)
    assert keys["cost"]["per_model"]["m/a"]["credit_share"] is None
    assert "| m/a | 3 | 100.0% | 0 | n/a |" in "\n".join(md)


def test_main_with_only_a_full_arm_writes_old_and_new_keys(tmp_path: Path, monkeypatch) -> None:
    """--run holdout has only full.json: the report still writes every old key plus the new ones."""
    import sys

    import eval.report as report
    from eval.metrics import score_item, summarise

    r = _results(tmp_path)
    for i in r["items"]:
        i["got"] = {"action": "raise_ticket" if i["scores"]["action_ok"] else "reply_sop", "rule_id": "R08",
                    "explanation": "x", "matches": []}
        i["scores"] = score_item(i["label"], {"decision": {"action": i["got"]["action"]}})
    r.update(run="holdout", summary=summarise(r["items"]), config=config_fingerprint("full", root=tmp_path))
    d = tmp_path / "eval" / "results" / "holdout"
    d.mkdir(parents=True)
    (d / "full.json").write_text(json.dumps(r))
    monkeypatch.setattr(report, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["report.py", "--run", "holdout"])
    assert report.main() == 0
    m = json.loads((d / "metrics.json").read_text())
    assert set(m) == {"run", "n_items", "arms", "by_format", "by_language", "cost", "latency", "config"}
    assert list(m["arms"]) == ["full"] and m["arms"]["full"]["action_acc"]["k"] == 3
    assert m["by_format"]["text"]["n"] == 3 and m["config"]["sha1"] == r["config"]["sha1"]
    md = (d / "report.md").read_text()
    assert "## Arms" in md and "## Action accuracy by input format" in md and "## Config fingerprint" in md


def _holdout_run(tmp_path: Path) -> dict:
    """A hand-made single-arm run on a held-out-style scenario (the real held-out set is never read here)."""
    from eval.metrics import score_item, summarise

    r = _results(tmp_path)
    r["scenario"] = str(tmp_path / "scn.json")  # absolute: report.py joins it to the repo root
    for i in r["items"]:
        i["got"] = {"action": "raise_ticket" if i["scores"]["action_ok"] else "reply_sop", "rule_id": "R08",
                    "explanation": "x", "matches": []}
        i["scores"] = score_item(i["label"], {"decision": {"action": i["got"]["action"]}})
    r.update(run="holdout", summary=summarise(r["items"]), config=config_fingerprint("full", root=tmp_path))
    return r


def test_holdout_report_is_not_called_a_development_number(tmp_path: Path, monkeypatch) -> None:
    import sys

    import eval.report as report

    d = tmp_path / "eval" / "results" / "holdout"
    d.mkdir(parents=True)
    (d / "full.json").write_text(json.dumps(_holdout_run(tmp_path)))
    monkeypatch.setattr(report, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["report.py", "--run", "holdout"])
    assert report.main() == 0
    md = (d / "report.md").read_text()
    assert "**development** number" not in md and "these same 60 items" not in md
    assert "Held-out set" in md and "5 labelled messages" in md
    assert "Only the `full` arm" in md  # no empty paired-difference table


def test_report_dir_option_reads_and_writes_the_given_run_dir(tmp_path: Path) -> None:
    """--dir points at a run directory outside eval/results (hand-made checks never touch eval/results/holdout)."""
    import eval.report as report

    d = tmp_path / "hand_holdout"
    d.mkdir()
    (d / "full.json").write_text(json.dumps(_holdout_run(tmp_path)))
    assert report.main(["--run", "holdout", "--dir", str(d)]) == 0
    m = json.loads((d / "metrics.json").read_text())
    assert m["run"] == "holdout" and set(m) == {"run", "n_items", "arms", "by_format", "by_language", "cost", "latency",
                                                "config"}
    assert m["by_format"]["pdf"] == {"k": 1, "n": 1, "rate": 1.0, "ci95": m["by_format"]["pdf"]["ci95"]}
    assert "Held-out set" in (d / "report.md").read_text()


def test_is_holdout() -> None:
    from eval.report import is_holdout

    assert is_holdout("holdout", "samples/eval_holdout.json") and is_holdout("holdout", None)
    assert is_holdout("rerun2", "samples/eval_holdout.json")
    assert not is_holdout("latest", "samples/eval_main.json") and not is_holdout("", None)
