from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from app.contracts.schemas import (
    Candidate,
    Classification,
    Evidence,
    ExtractedEntity,
    Kind,
    MatchResult,
    Plan,
    ProposedPortalAction,
    SOPAnswer,
    SOPHit,
)
from app.policy.rules import RuleEngine

CFG = Path(__file__).resolve().parents[3] / "config"


@pytest.fixture(scope="session")
def rules_cfg():
    return yaml.safe_load((CFG / "rules.yaml").read_text())


@pytest.fixture(scope="session")
def modules_cfg():
    return yaml.safe_load((CFG / "modules.yaml").read_text())


@pytest.fixture(scope="session")
def engine(rules_cfg, modules_cfg):
    return RuleEngine(rules_cfg, modules_cfg)


def classification(kind="bug", p=0.80, margin=0.55, module="assignment", mp=0.70, mmargin=0.50, instructs=0.02):
    others = {k: round((1 - p) / 3, 4) for k in ("bug", "flow_confusion", "unclear", "other") if k != kind}
    return Classification(kind=Kind(kind), kind_probs={kind: p, **others}, kind_margin=margin, module=module,
                          module_probs={module: mp, "other": round(1 - mp, 4)}, module_margin=mmargin, instructs_bot=instructs)


def vehicle_entity(raw="MH12AB1234"):
    return ExtractedEntity(label="vehicle_reg", raw=raw, normalised=raw, score=0.95, source="regex", origin_format="text")


def driver_entity(raw="DP10452"):
    return ExtractedEntity(label="driver_partner_id", raw=raw, normalised=raw, score=0.95, source="regex", origin_format="text")


def match(label="vehicle_reg", status="matched", best="MH12AB1234", conf=0.97, alt=None, alt_conf=0.0, query=None):
    b = Candidate(id=best, display=best, confidence=conf) if best else None
    alts = [Candidate(id=alt, display=alt, confidence=alt_conf)] if alt else []
    return MatchResult(entity_label=label, query=query or best or "?", status=status, best=b, alternatives=alts,
                       method="exact", thresholds={"plate_no_match": 0.75})


def sop_answer(answerable=True, score=0.95):
    h = SOPHit(chunk_id="SOP-ASN-02#2", sop_id="SOP-ASN-02", title="Move vehicle", section="2", dense=0.6, sparse=0.1,
               rerank=score, rank=0, text="Open the vehicle, tap Reassign. Limit is 5 MB.")
    return SOPAnswer(answerable=answerable, hits=[h], cited_chunk_ids=[h.chunk_id])


def make_ev(**kw) -> Evidence:
    kw.setdefault("incident_id", "inc1")
    kw.setdefault("masked_text", "vehicle problem")
    return Evidence(**kw)


def make_plan(action="raise_ticket", proposed=None, **kw) -> Plan:
    return Plan(action=action, reply_text="ok", proposed_portal_action=proposed or ProposedPortalAction(), **kw)
