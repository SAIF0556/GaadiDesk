import itertools
import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
S = ROOT / "samples"
MODULES = set(yaml.safe_load((ROOT / "config" / "modules.yaml").read_text())["modules"])
ACTIONS = {"reply_sop", "raise_ticket", "ask_clarification", "hold_for_approval", "ignore"}
KINDS = {"bug", "flow_confusion", "unclear", "other"}
LANGS = {"en", "hi-Latn", "hi-Deva", "mixed"}
KEYS = {"ids", "kind", "module", "language", "action", "match_status", "sop_id", "notes"}


def load(name):
    return json.loads((S / name).read_text())


def check_scenario(sc):
    msgs = sc["messages"]
    ids = [m["id"] for m in msgs]
    assert len(ids) == len(set(ids))
    assert [m["at"] for m in msgs] == sorted(m["at"] for m in msgs)
    for i, m in enumerate(msgs):
        assert m["from"] in sc["personas"]
        assert m["type"] in {"text", "image", "document", "audio", "reaction"}
        if m["type"] == "text":
            assert m["text"]
        if m.get("file"):
            assert (S / m["file"]).exists(), m["file"]
        r = m.get("reply_to")
        if r and not r.startswith("bot:"):
            assert r in ids[:i], f"{m['id']} quotes {r} which is not an earlier message"
        e = m.get("expect")
        if e:
            assert KEYS <= set(e)
            assert e["action"] in ACTIONS and e["kind"] in KINDS | {None}
            assert e["module"] in MODULES | {None}
            assert e["language"] in LANGS
            assert e["match_status"] in {"matched", "ambiguous", "no_match", None}
            assert all(re.fullmatch(r"[A-Z0-9\-]{4,12}", x) for x in e["ids"])


def test_demo_covers_cases_formats_languages():
    sc = load("demo.json")
    check_scenario(sc)
    cases = {m["case"] for m in sc["messages"]}
    assert {f"D{i}" for i in range(1, 9)} <= cases
    types = {m["type"] for m in sc["messages"]}
    assert {"text", "image", "document", "audio"} <= types
    langs = {m["expect"]["language"] for m in sc["messages"] if m.get("expect")}
    assert {"hi-Latn", "hi-Deva", "en"} <= langs
    neha = sc["personas"]["neha"]
    cfg = yaml.safe_load((ROOT / "config" / "approvers.yaml").read_text())["approvers"][0]
    assert neha["bsuid"] == cfg["bsuid"] and neha["phone"] == cfg["phone"] and neha["role"] == "approver"
    by_id = {m["id"]: m for m in sc["messages"]}
    assert by_id["m12"]["reply_to"] == "m1" and by_id["m6"]["reply_to"].startswith("bot:") and by_id["m9"]["reply_to"].startswith("bot:")


def test_eval_set_size_labels_and_spread():
    sc = load("eval_main.json")
    check_scenario(sc)
    msgs = sc["messages"]
    assert len(msgs) >= 60
    assert all(m.get("expect") for m in msgs)
    labels = load("eval_main.labels.json")
    assert set(labels) == {m["id"] for m in msgs}
    # no two messages within 15 minutes of each other (no accidental bursts or R15 windows)
    ats = [m["at"] for m in msgs]
    assert all(b - a >= 900 for a, b in itertools.pairwise(ats))
    actions = {m["expect"]["action"] for m in msgs}
    assert actions == ACTIONS
    statuses = {m["expect"]["match_status"] for m in msgs}
    assert {"matched", "ambiguous", "no_match"} <= statuses
    devanagari = [m for m in msgs if re.search(r"[ऀ-ॿ]", m.get("text") or "")]
    assert len(devanagari) >= 3


def test_every_expected_id_is_a_fixed_entity_or_must_not_exist():
    fx = load("fixed_entities.json")
    known = {v["reg"] for v in fx["vehicles"]} | {d["dp_id"] for d in fx["drivers"]} | set(fx["must_not_exist"]) | {"WO-311"}
    for m in load("eval_main.json")["messages"] + load("demo.json")["messages"]:
        for i in (m.get("expect") or {}).get("ids", []):
            assert i in known or i.startswith("MH04GH88"), f"{i} missing from fixed_entities.json"


def test_media_present():
    for name in ["d1_asn409.png", "d2_vehicle_card.png", "d3_blank.png", "d3_voice.ogg", "d3_voice.wav", "d5_invoice_WO-311.pdf",
                 "d9_injection.png", "rc_MH14TX5520.pdf", "eval_otp_hi.ogg", "eval_otp_hi.wav"]:
        assert (S / "media" / name).stat().st_size > 1000
