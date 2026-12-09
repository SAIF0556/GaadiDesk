"""eval/baseline_llm.py: the published system prompt, JSON parsing and id/SOP normalisation (offline)."""

import json
from pathlib import Path

import pytest
import yaml

from app.contracts.schemas import Action, Kind
from app.kb.loader import load_sops
from eval import baseline_llm as b

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="module")
def modules_cfg() -> dict:
    return yaml.safe_load((ROOT / "config" / "modules.yaml").read_text())


@pytest.fixture(scope="module")
def sops():
    return load_sops(ROOT / "data" / "sops")


@pytest.fixture(scope="module")
def prompt(modules_cfg, sops):
    return b.build_system_prompt(modules_cfg, sops)


def test_prompt_names_every_action_kind_module_and_pod(prompt, modules_cfg):
    text, _ = prompt
    for a in Action:
        assert f"- {a.value}:" in text, a
        assert f'"{a.value}"' in text  # also offered in the OUTPUT schema
    for k in Kind:
        assert f"- {k.value}:" in text, k
    for key, m in modules_cfg["modules"].items():
        assert f"- {key} (owning pod {m['pod']})" in text, key
    assert modules_cfg.get("fallback_pod", "pod-triage-humans") in text


def test_prompt_holds_every_sop_in_full(prompt, sops):
    text, stats = prompt
    assert len(sops) == 15 and stats["n_sops"] == 15 and stats["sops_in_full"]
    for s in sops:
        assert f"=== {s.sop_id}: {s.title}" in text
        for sec in s.sections:
            assert sec.body in text, (s.sop_id, sec.heading)
    assert stats["system_chars"] == len(text) == stats["policy_chars"] + stats["sop_block_chars"]


def test_prompt_states_hold_policy_and_is_stable(prompt, modules_cfg, sops):
    text, stats = prompt
    assert "Money and portal writes are held for an ops approver" in text
    for rid in ("R01_NO_ENTITY", "R05_KNOWN_USER_ERROR", "R08_BUG_TICKET", "R10_MONEY_HOLD", "R11_PORTAL_WRITE_HOLD"):
        assert rid in text
    again, stats2 = b.build_system_prompt(modules_cfg, sops)
    assert again == text and stats2["sha256"] == stats["sha256"] and len(stats["sha256"]) == 64


def test_prompt_has_no_eval_set_examples(prompt):
    """No few-shot examples from the eval set: no labelled message text appears in the prompt."""
    text, _ = prompt
    scn = json.loads((ROOT / "samples" / "eval_main.json").read_text())
    for m in scn["messages"]:
        for field in ("text", "caption"):
            t = (m.get(field) or "").strip()
            if len(t) >= 25:
                assert t not in text, m["id"]


def test_build_messages_wraps_user_data_and_quote():
    inp = {"sender": "Ravi", "role": "field_agent", "text": "[text] vehicle assign nahi ho raha", "source": "full_arm_ingest",
           "quoted": {"id": "m0", "from": "Asha", "text": "[text] earlier"}}
    msgs = b.build_messages("SYS", inp)
    assert [m["role"] for m in msgs] == ["system", "user"] and msgs[0]["content"] == "SYS"
    u = msgs[1]["content"]
    assert "Sender: Ravi, field agent" in u
    assert "<quoted_message>\n[text] earlier\n</quoted_message>" in u
    assert "<user_message>\n[text] vehicle assign nahi ho raha\n</user_message>" in u


def test_item_inputs_use_full_arm_ingest_text_masked():
    scn = {"personas": {"p1": {"name": "Ravi", "role": "field_agent"}},
           "messages": [{"id": "a", "from": "p1", "text": "raw typed"},
                        {"id": "b", "from": "p1", "text": "only scenario", "reply_to": "a"}]}
    full = {"items": [{"id": "a", "evidence": {"ev": {"blocks": [
        {"source": "ocr", "text": "Error E-402 call 9876543210"}]}}}]}
    out = b.item_inputs(scn, full)
    assert out["a"]["source"] == "full_arm_ingest" and out["a"]["text"].startswith("[ocr] Error E-402")
    assert "9876543210" not in out["a"]["text"]  # regex PII mask applied
    assert out["b"]["source"] == "scenario" and out["b"]["text"] == "[text] only scenario"
    assert out["b"]["quoted"]["id"] == "a" and out["b"]["quoted"]["from"] == "Ravi"


# ------------------------------------------------------------------------------------------------ parsing
GOOD = {"kind": "bug", "module": "assignment", "action": "raise_ticket", "ids": ["MH12RS4408"], "sop_id": None,
        "confidence": 0.8, "language": "hi-Latn", "reply": "Ticket raise ho gaya."}


@pytest.mark.parametrize("text", [
    json.dumps(GOOD),
    "```json\n" + json.dumps(GOOD) + "\n```",
    "Here is my answer:\n" + json.dumps(GOOD) + "\nThanks",
    json.dumps(GOOD)[:-1] + ",}",  # trailing comma
    "<think>maybe {\"action\": \"ignore\"}</think>\n" + json.dumps(GOOD),
    "reasoning without an opening tag {\"action\": \"ignore\"}\n</think>\n" + json.dumps(GOOD),
    "draft: {\"action\": \"ignore\"}\nfinal: " + json.dumps(GOOD),  # the last answer wins
])
def test_parse_output_accepts_wrapped_json(text):
    obj, err = b.parse_output(text)
    assert err is None and obj["action"] == "raise_ticket"


FRAGMENT_AFTER = '{"action":"raise_ticket","reply":"ok"} If the id were wrong I would use {"action": "ask_clarification"}'


@pytest.mark.parametrize("text, action", [
    (FRAGMENT_AFTER, "raise_ticket"),  # review F2: a hypothetical fragment after the answer does not replace it
    (json.dumps(GOOD) + '\nOtherwise: {"action": "ignore"}', "raise_ticket"),
    ('{"action": "ignore"}\n' + json.dumps(GOOD) + '\nor {"action": "hold_for_approval"}', "raise_ticket"),
    ('draft: {"action": "ask_clarification", "kind": "unclear", "reply": "Kaunsi gaadi?"}\nfinal: ' + json.dumps(GOOD),
     "raise_ticket"),  # a complete draft, then the complete final answer: the last complete one wins
    ('{"action": "ignore"} then {"action": "raise_ticket"}', "raise_ticket"),  # fragments only: the last one
])
def test_parse_output_prefers_the_last_complete_answer(text, action):
    obj, err = b.parse_output(text)
    assert err is None and obj["action"] == action


@pytest.mark.parametrize("text, actions", [
    (FRAGMENT_AFTER, ["raise_ticket", "ask_clarification"]),
    ('draft: {"action": "ignore"}\nfinal: ' + json.dumps(GOOD), ["ignore", "raise_ticket"]),
    (json.dumps(GOOD), ["raise_ticket"]),
    ("```json\n" + json.dumps(GOOD) + "\n```", ["raise_ticket"]),
    ("<think>maybe {\"action\": \"ignore\"}</think>\n" + json.dumps(GOOD), ["raise_ticket"]),  # reasoning is not an answer
    ("", []),
    ("no JSON here", []),
])
def test_answer_actions_lists_every_answer_object(text, actions):
    assert b.answer_actions(text) == actions


@pytest.mark.parametrize("text, err", [
    ("", "empty output"),
    (None, "empty output"),
    ("<think>still thinking {\"action\": \"ignore\"}", "reasoning only, no answer"),
    ('{"action": "raise_ticket", "reply": "cut off', "no JSON object in the output"),
    ("I think you should raise a ticket.", "no JSON object in the output"),
])
def test_parse_output_rejects_garbled(text, err):
    assert b.parse_output(text) == (None, err)


def test_canonical_id_and_sop():
    assert b.canonical_id("ka 3 x 77") == "KA03X0077"
    assert b.canonical_id("dp-12345") == "DP12345"
    assert b.canonical_id("MH-12-ab-1234") == "MH12AB1234"
    assert b.canonical_id("22BH1234AA") == "22BH1234AA"
    assert b.canonical_id("T0126KA8888Z") == "T0126KA8888Z"
    for junk in ("WO-123", "E-402", "12345", "Ravi", ""):
        assert b.canonical_id(junk) is None, junk
    assert b.canonical_sop("SOP-ASN-01 section 2") == "SOP-ASN-01"
    assert b.canonical_sop("sop asn 1") == "SOP-ASN-01"
    assert b.canonical_sop(["SOP-DOC-02#3"]) == "SOP-DOC-02"
    assert b.canonical_sop("null") is None and b.canonical_sop(None) is None


@pytest.mark.parametrize("raw, want", [
    ("MH12RS4408 (Swift)", "MH12RS4408"),  # review F3: was kept as the asserted id MH12RS4408(SWIFT)
    ("DP-30117 (Ravi)", "DP30117"),  # review F3: was dropped
    ("MH12RS4408 - Swift Dzire", "MH12RS4408"),
    ("DP30117 Ravi", "DP30117"),
    ("Ravi (DP30117)", "DP30117"),
    ("vehicle MH 12 RS 4408", "MH12RS4408"),
    ("DP_30117 [driver]", "DP30117"),
    ("MH12AB12345 (Swift)", "MH12AB12345"),  # not a valid plate: kept as written, without the note
    ("MH12AB12345", "MH12AB12345"),
    ("WO-123 (work order)", None),
])
def test_canonical_id_reads_an_id_with_a_note_the_same_way_for_plates_and_dp_ids(raw, want):
    assert b.canonical_id(raw) == want


def test_normalise_ids_with_notes():
    out = b.normalise({"action": "raise_ticket", "ids": ["MH12RS4408 (Swift)", "DP-30117 (Ravi)", "Swift Dzire"]})
    assert out["ids"] == ["MH12RS4408", "DP30117"] and out["ids_dropped"] == ["Swift Dzire"]


@pytest.mark.parametrize("raw, want", [
    ("MH12RS4408 (not MH12RS4409)", ["MH12RS4408"]),  # review: the negated plate in the note was asserted too
    ("MH12RS4408 (was MH12QW4471)", ["MH12RS4408"]),
    ("DP30117 [not DP30118]", ["DP30117"]),
    ("Ravi (DP30117, not DP30118)", ["DP30117"]),  # no id before the note: the note's first id is the one meant
])
def test_ids_inside_a_note_after_an_id_are_not_asserted(raw, want):
    assert b.canonical_ids(raw) == want


def test_normalise_lists_the_ids_of_a_note_as_dropped():
    out = b.normalise({"action": "raise_ticket", "ids": ["MH12RS4408 (not MH12RS4409)"]})
    assert out["ids"] == ["MH12RS4408"] and out["ids_dropped"] == ["MH12RS4409 (in a note)"]


def test_an_entry_with_two_ids_asserts_both():
    assert b.canonical_ids("MH12RS4408 / DP30117") == ["MH12RS4408", "DP30117"]
    assert b.canonical_ids("WO-123 (work order)") == [] and b.canonical_ids("dp-12345") == ["DP12345"]
    out = b.normalise({"action": "raise_ticket", "ids": ["MH12RS4408 / DP30117", "MH12RS4408"]})
    assert out["ids"] == ["MH12RS4408", "DP30117"] and out["ids_dropped"] == []


def test_normalise_validates_fields():
    out = b.normalise({"kind": "Flow Confusion", "module": "assignment", "action": "Reply-SOP",
                       "ids": "mh 12 rs 4408, WO-9, dp 77001", "sop_id": "SOP-ASN-01 #2", "confidence": "1.7",
                       "language": "Hinglish", "reply": "  Steps ...  "})
    assert out["action"] == "reply_sop" and out["kind"] == "flow_confusion"
    assert out["ids"] == ["MH12RS4408", "DP77001"] and out["ids_dropped"] == ["WO-9"]
    assert out["sop_id"] == "SOP-ASN-01" and out["confidence"] == 1.0 and out["language"] == "hi-Latn"
    assert out["reply"] == "Steps ..."
    bad = b.normalise({"action": "approve_payout", "kind": "complaint", "confidence": True})
    assert bad["action"] is None and bad["kind"] is None and bad["confidence"] is None and bad["ids"] == []
    assert b.normalise(None)["action"] is None
