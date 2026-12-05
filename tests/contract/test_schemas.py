from datetime import datetime, timezone

from app.contracts import schemas as s
from app.contracts.tools import PLANNER_TOOLS, to_chat_tools
from app.matching.plate_regex import canonicalise, find_plates, parse_plate


def test_decision_record_roundtrip():
    dec = s.Decision(rule_id="R08_BUG_TICKET", explanation="x", action=s.Action.raise_ticket, risk_tier=s.RiskTier.notify)
    rec = s.DecisionRecord(incident_id="I-1", trace_id="I-1", chat_id="c", message_ids=["w1"], sender={"id_masked": "IN.***4417"},
                           received_at=datetime.now(timezone.utc), inputs=[], language=s.Lang.hi_latn, extraction=[], match=[],
                           portal={}, decision=dec)
    assert s.DecisionRecord.model_validate_json(rec.model_dump_json()) == rec


def test_plan_matches_submit_plan_schema():
    props = next(t for t in PLANNER_TOOLS if t["name"] == "submit_plan")["input_schema"]["properties"]
    assert set(props) == set(s.Plan.model_fields)


def test_strict_tools_have_closed_schemas():
    for t in PLANNER_TOOLS:
        sch = t["input_schema"]
        assert sch["additionalProperties"] is False and set(sch["required"]) == set(sch["properties"])
    assert len(to_chat_tools()) == len(PLANNER_TOOLS)


def test_plates():
    assert canonicalise("mh 01 ew 6115") == "MH01EW6115"
    assert canonicalise("DL3CAB1234") == "DL03CAB1234"
    assert canonicalise("22 bh 1234 aa") == "22BH1234AA"
    assert parse_plate("MH04GH88I2") is None  # OCR slip is not a valid plate
    assert [c for _, c in find_plates("MH01EW6115 assign nahi ho rahi, DL1CAB2234 bhi")] == ["MH01EW6115", "DL01CAB2234"]
