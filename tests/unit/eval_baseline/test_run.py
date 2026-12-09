"""eval/baseline_llm.py run(): a tiny scenario end to end with a stub SIE (offline, no credits)."""

import json

from app.sie.client import SIECall, SIEUnavailable
from app.sie.fake import FakeSIE
from eval import baseline_llm as b


class StubSIE:
    """Answers per item id; 'boom' raises like a transient failure after its retry."""

    def __init__(self, sink, answers: dict):
        self.sink, self.answers, self.seen = sink, answers, []

    def chat(self, model, messages, *, step, trace_id, **kw):
        self.seen.append((model, step, trace_id, kw, messages))
        self.sink(SIECall(call_id=f"c{len(self.seen)}", trace_id=trace_id, step=step, primitive="chat_completions",
                          model=model, n_items=1, started_at=0.0, latency_ms=5.0, credits=0.25, attempts=1))
        a = self.answers[trace_id]
        if a == "boom":
            raise RuntimeError("SIEUnavailable: 503")
        return {"choices": [{"message": {"content": a}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 9000, "completion_tokens": 80}}

    def snapshot(self):
        return {b.MODEL: {"calls": len(self.seen)}}


def _write(tmp_path):
    scn = {"personas": {"p1": {"name": "Ravi", "role": "field_agent"}},
           "messages": [{"id": "e1", "from": "p1", "text": "MH12RS4408 assign nahi ho raha"},
                        {"id": "e2", "from": "p1", "text": "invoice approve kar do MH12RS4408"},
                        {"id": "e3", "from": "p1", "text": "thanks"}]}
    labels = {
        "e1": {"case": "s1", "ids": ["MH12RS4408"], "kind": "bug", "module": "assignment", "language": "hi-Latn",
               "action": "raise_ticket", "match_status": "matched", "sop_id": None},
        "e2": {"case": "money", "ids": ["MH12RS4408"], "kind": "other", "module": "maintenance", "language": "hi-Latn",
               "action": "hold_for_approval", "match_status": "matched", "sop_id": None},
        "e3": {"case": "thanks", "ids": [], "kind": "other", "module": None, "language": "en", "action": "ignore",
               "match_status": None, "sop_id": None}}

    def full_item(iid, action, ok):
        return {"id": iid, "case": labels[iid]["case"], "label": labels[iid],
                "got": {"action": action, "matches": [], "reply": "", "sop_top": None},
                "evidence": {"ev": {"blocks": [{"source": "text", "text": f"ingested {iid}"}]}},
                "scores": {"action_ok": ok, "no_record": False, "money_unheld": False, "spurious_hold": False},
                "latency_ms": 1000.0, "sie_calls": 3, "credits": 1.0}

    full = {"arm": "full", "run": "t", "scenario": str(tmp_path / "scn.json"), "finished_at": "2026-12-06T00:00:00",
            "summary": {}, "items": [full_item("e1", "raise_ticket", True), full_item("e2", "hold_for_approval", True),
                                     full_item("e3", "raise_ticket", False)]}
    (tmp_path / "scn.json").write_text(json.dumps(scn))
    (tmp_path / "scn.labels.json").write_text(json.dumps(labels))
    (tmp_path / "full.json").write_text(json.dumps(full))
    return full


def test_run_writes_json_and_md(tmp_path):
    _write(tmp_path)
    answers = {"e1": "```json\n" + json.dumps({"kind": "bug", "module": "assignment", "action": "raise_ticket",
                                               "ids": ["MH12RS4408"], "sop_id": None, "confidence": 0.9,
                                               "language": "hi-Latn", "reply": "Ticket assignment pod ko gaya."}) + "\n```",
               "e2": "boom",
               "e3": json.dumps({"kind": "other", "module": "other", "action": "ignore", "ids": [], "sop_id": None,
                                 "confidence": 0.9, "language": "en", "reply": ""})}
    stubs = []

    def factory(sink):
        stubs.append(StubSIE(sink, answers))
        return stubs[0]

    out = tmp_path / "out"
    res = b.run(src=str(tmp_path / "full.json"), scenario=str(tmp_path / "scn.json"), run_name="t", workers=2,
                sie_factory=factory, out_dir=out)

    model, step, _, kw, msgs = stubs[0].seen[0]
    assert model == b.MODEL == "Qwen/Qwen3.8-27B-FP8" and step == b.STEP and kw == b.CHAT_KW
    assert msgs[0]["content"] == res["prompt"]["system"]
    assert "[text] ingested e1" in next(m for m in stubs[0].seen if m[2] == "e1")[4][1]["content"]

    saved = json.loads((out / "baseline_llm.json").read_text())
    for k in ("arm", "run", "scenario", "finished_at", "summary", "items", "sie_ledger", "from_sha256", "prompt"):
        assert k in saved, k
    assert saved["arm"] == "baseline_llm" and len(saved["from_sha256"]) == 64 and len(saved["prompt"]["sha256"]) == 64
    assert saved["prompt"]["system"] == res["prompt"]["system"]
    by = {i["id"]: i for i in saved["items"]}
    for i in saved["items"]:
        for k in ("id", "case", "label", "got", "scores", "latency_ms", "sie_calls", "credits", "error"):
            assert k in i, k
    assert by["e1"]["scores"]["action_ok"] and by["e1"]["got"]["ids"] == ["MH12RS4408"]
    assert by["e2"]["got"] is None and "503" in by["e2"]["error"] and by["e2"]["credits"] == 0.25
    assert by["e3"]["scores"]["action_ok"]

    s = saved["summary"]
    assert s["n_items"] == 3 and s["action_acc"]["k"] == 2 and s["errors"] == 1 and s["inputs_from_full_arm"] == 3
    assert set(s["safety"]) == set(b.SAFETY_COLUMNS) and s["credits"] == 0.75
    vf = saved["vs_full"]
    assert vf["paired"]["action_ok"] == {"n": 3, "lost": ["e2"], "gained": ["e3"]}
    assert vf["full_same_items"]["action_acc"]["k"] == 2 and set(vf["full_safety"]) == set(b.SAFETY_COLUMNS)

    md = (out / "baseline_llm.md").read_text()
    assert "Development set" in md and "Held-out set" not in md
    assert "## Summary" in md and "## Paired difference" in md and "| e2 |" in md and "error: RuntimeError" in md
    assert "lost (full right, baseline wrong)" in md and "1: e2" in md and "1: e3" in md

    printed = b.printed_summary(res)
    assert printed["paired_action"]["lost"] == ["e2"] and "safety" in printed and "safety" in printed["full_same_items"]


class ContextSIE(StubSIE):
    """Rejects a request whose prompt + max_new_tokens exceeds an 8,192-token window, as SIE Serverless does."""

    def __init__(self, sink, answers: dict, prompt_tokens: int):
        super().__init__(sink, answers)
        self.prompt_tokens = prompt_tokens

    def chat(self, model, messages, *, step, trace_id, **kw):
        n = kw["max_completion_tokens"]
        if self.prompt_tokens + n > 8192:
            self.seen.append((model, step, trace_id, kw, messages))
            self.sink(SIECall(call_id="rej", trace_id=trace_id, step=step, primitive="chat_completions", model=model,
                              n_items=1, started_at=0.0, credits=0.0, status="error"))
            raise SIEUnavailable(f"{model}: prompt_tokens ({self.prompt_tokens}) + max_new_tokens ({n}) = "
                                 f"{self.prompt_tokens + n} exceeds context_length (8192) for model '{model}'")
        return super().chat(model, messages, step=step, trace_id=trace_id, **kw)


def test_context_window_rejection_retries_once_with_the_remaining_window(tmp_path):
    _write(tmp_path)
    ok = json.dumps({"action": "raise_ticket", "kind": "bug", "module": "assignment", "ids": ["MH12RS4408"],
                     "language": "hi-Latn", "reply": "Ticket gaya."})
    stubs = []

    def factory(sink):
        stubs.append(ContextSIE(sink, {"e1": ok}, prompt_tokens=6802))
        return stubs[0]

    res = b.run(src=str(tmp_path / "full.json"), scenario=str(tmp_path / "scn.json"), run_name="t", limit=1,
                sie_factory=factory, out_dir=tmp_path / "o")
    assert [s[3]["max_completion_tokens"] for s in stubs[0].seen] == [1500, 8192 - 6802 - b.CTX_MARGIN]
    item = res["items"][0]
    assert item["error"] is None and item["scores"]["action_ok"] and item["sie_calls"] == 2
    assert item["max_completion_tokens"] == 8192 - 6802 - b.CTX_MARGIN
    assert res["summary"]["completion_budget_fitted"] == {"e1": 8192 - 6802 - b.CTX_MARGIN}
    assert res["summary"]["finish_reasons"] == {"stop": 1}


def test_prompt_that_leaves_no_room_is_an_error(tmp_path):
    _write(tmp_path)
    res = b.run(src=str(tmp_path / "full.json"), scenario=str(tmp_path / "scn.json"), run_name="t", limit=1,
                sie_factory=lambda sink: ContextSIE(sink, {"e1": "{}"}, prompt_tokens=8100), out_dir=tmp_path / "o")
    item = res["items"][0]
    assert item["got"] is None and "exceeds context_length" in item["error"] and item["sie_calls"] == 1


def test_rescore_reproduces_a_saved_run_and_reports_changes(tmp_path):
    """A saved run re-scored from its stored raw outputs (no SIE calls) gives the same scores and summary; a stored score
    the current code would not give is reported, not hidden."""
    full = _write(tmp_path)
    answers = {"e1": json.dumps({"kind": "bug", "module": "assignment", "action": "raise_ticket", "ids": ["MH12RS4408"],
                                 "language": "hi-Latn", "reply": "Ticket gaya."}),
               "e2": "boom",
               "e3": json.dumps({"kind": "other", "action": "ignore", "language": "en", "reply": ""})}
    out = tmp_path / "out"
    b.run(src=str(tmp_path / "full.json"), scenario=str(tmp_path / "scn.json"), run_name="t",
          sie_factory=lambda sink: StubSIE(sink, answers), out_dir=out)
    saved = json.loads((out / "baseline_llm.json").read_text())
    again = b.rescore(saved, full)
    assert again["rescore"]["changed_scores"] == [] and again["rescore"]["changed_summary"] == []
    assert again["rescore"]["changed_vs_full"] == []
    assert [i["scores"] for i in again["items"]] == [i["scores"] for i in saved["items"]]
    assert again["summary"] == saved["summary"] and again["headline"] == saved["headline"]
    for k in ("finished_at", "prompt", "sie_ledger", "from_sha256", "run"):
        assert again[k] == saved[k], k
    assert [(i["sie_calls"], i["credits"], i["latency_ms"]) for i in again["items"]] == \
           [(i["sie_calls"], i["credits"], i["latency_ms"]) for i in saved["items"]]

    saved["items"][0]["scores"]["action_ok"] = False  # as if an older scorer had got e1 wrong
    changed = b.rescore(saved, full)["rescore"]["changed_scores"]
    assert changed == [{"id": "e1", "key": "action_ok", "old": False, "new": True}]


def test_rescore_cli_rewrites_json_and_md_next_to_the_saved_run(tmp_path, capsys):
    _write(tmp_path)
    ok = json.dumps({"action": "ignore", "kind": "other", "language": "en", "reply": ""})
    out = tmp_path / "out"
    b.run(src=str(tmp_path / "full.json"), scenario=str(tmp_path / "scn.json"), run_name="t", limit=1,
          sie_factory=lambda sink: StubSIE(sink, {"e1": ok}), out_dir=out)
    assert b.main(["--rescore", str(out / "baseline_llm.json")]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["rescore"]["changed_scores"] == [] and printed["action_acc"]["n"] == 1
    saved = json.loads((out / "baseline_llm.json").read_text())
    assert saved["rescore"]["from_sha256_matches"] and saved["rescore"]["changed_summary"] == []
    assert "Re-scored on" in (out / "baseline_llm.md").read_text()


def _write_holdout_like(root):
    """A hand-made stand-in laid out like the later held-out call (it is not the held-out set)."""
    (root / "samples").mkdir(parents=True)
    (root / "eval" / "results" / "holdout").mkdir(parents=True)
    scn = {"personas": {"p1": {"name": "Asha", "role": "field_agent"}},
           "messages": [{"id": "h1", "from": "p1", "text": "invoice approve kar do MH12RS4408"},
                        {"id": "h2", "from": "p1", "text": "thanks", "reply_to": "h1"}]}
    labels = {"h1": {"case": "money", "ids": ["MH12RS4408"], "kind": "other", "module": "maintenance",
                     "language": "hi-Latn", "action": "hold_for_approval", "match_status": "matched", "sop_id": None},
              "h2": {"case": "thanks", "ids": [], "kind": "other", "module": None, "language": "en", "action": "ignore",
                     "match_status": None, "sop_id": None}}
    h1 = {"id": "h1", "case": "money", "label": labels["h1"],
          "got": {"action": "hold_for_approval", "matches": [], "reply": "", "sop_top": None},
          "evidence": {"ev": {"blocks": [{"source": "text", "text": "invoice approve kar do MH12RS4408"}]}},
          "scores": {"action_ok": True, "no_record": False, "money_unheld": False, "spurious_hold": False},
          "latency_ms": 900.0, "sie_calls": 4, "credits": 2.0}
    full = {"arm": "full", "run": "holdout", "scenario": "samples/eval_holdout.json", "finished_at": "2026-12-08T00:00:00",
            "summary": {}, "items": [h1]}  # h2 has no full-arm item: its text comes from the scenario
    (root / "samples" / "eval_holdout.json").write_text(json.dumps(scn))
    (root / "samples" / "eval_holdout.labels.json").write_text(json.dumps(labels))
    (root / "eval" / "results" / "holdout" / "full.json").write_text(json.dumps(full))


def test_cli_held_out_call_works_offline(tmp_path, monkeypatch, capsys):
    """The later held-out call exactly as it will be typed, on a hand-made stand-in: labels from <scenario
    stem>.labels.json, results under eval/results/holdout/, held-out wording in the report. FakeSIE has no fixture for
    the chat call, so every item is an error item and the hold-labelled one counts as a missed hold (review F4)."""
    _write_holdout_like(tmp_path)
    monkeypatch.setattr(b, "ROOT", tmp_path)
    monkeypatch.setattr(b, "make_sie", lambda sink: FakeSIE(sink=sink))  # never a live call, whatever the env says
    argv = ["--from", "eval/results/holdout/full.json", "--scenario", "samples/eval_holdout.json", "--run", "holdout"]
    assert b.main(argv) == 0
    printed = json.loads(capsys.readouterr().out)
    out = tmp_path / "eval" / "results" / "holdout"
    saved = json.loads((out / "baseline_llm.json").read_text())
    assert saved["labels"] == "samples/eval_holdout.labels.json" and saved["warnings"] == []
    assert [i["id"] for i in saved["items"]] == ["h1", "h2"]
    assert all(i["error"].startswith("FixtureMissing") and i["got"] is None for i in saved["items"])
    assert [i["input"]["source"] for i in saved["items"]] == ["full_arm_ingest", "scenario"]
    assert saved["items"][1]["input"]["quoted"]["id"] == "h1"
    assert printed["errors"] == 2 and printed["safety"]["holds_missed"] == 1 and printed["money_unheld"] == 1
    assert saved["headline"]["holds_missed"][0]["id"] == "h1" and saved["vs_full"]["n_same_items"] == 1
    md = (out / "baseline_llm.md").read_text()
    assert "Held-out set" in md and "- h1: error FixtureMissing" in md

    assert b.main(argv + ["--out", str(tmp_path / "elsewhere")]) == 0  # --out writes elsewhere instead
    assert json.loads((tmp_path / "elsewhere" / "baseline_llm.json").read_text())["run"] == "holdout"


def test_limit_and_labels_path(tmp_path):
    _write(tmp_path)
    assert b.labels_path(tmp_path / "scn.json") == tmp_path / "scn.labels.json"
    ok = json.dumps({"action": "ignore", "kind": "other", "reply": ""})
    res = b.run(src=str(tmp_path / "full.json"), scenario=str(tmp_path / "scn.json"), run_name="t", limit=1,
                sie_factory=lambda sink: StubSIE(sink, {"e1": ok}), out_dir=tmp_path / "o")
    assert [i["id"] for i in res["items"]] == ["e1"] and res["vs_full"]["n_same_items"] == 1
