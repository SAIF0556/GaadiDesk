from __future__ import annotations

import pytest

from app.contracts.schemas import Action, ProposedPortalAction, RiskTier
from tests.unit.policy.conftest import classification, driver_entity, make_ev, make_plan, match, sop_answer, vehicle_entity


def dec(engine, ev, plan=None):
    return engine.decide(ev, plan)


def bug_ev(**kw):
    base = {"classification": classification("bug"), "entities": [vehicle_entity()], "matches": [match()]}
    base.update(kw)
    return make_ev(**base)


# ---------------------------------------------------------------- table: (id, evidence builder, plan builder, rule, action, tier)
def _money_plan(t="reimburse_expense", target="DP10452", amount=1200):
    return make_plan("hold_for_approval", ProposedPortalAction(type=t, target_id=target, amount_inr=amount, reason="x"))


CASES = [
    ("R00 duplicate", lambda: make_ev(degraded=["duplicate_delivery"]), lambda: None, "R00_DUPLICATE", Action.ignore, RiskTier.auto),
    ("R10 money hold",
     lambda: make_ev(classification=classification("other", module="payouts"), entities=[driver_entity()],
                     matches=[match("driver_partner_id", best="DP10452")]),
     _money_plan, "R10_MONEY_HOLD", Action.hold_for_approval, RiskTier.approve),
    ("R10 approve invoice on matched vehicle",
     lambda: bug_ev(classification=classification("other", module="maintenance")),
     lambda: _money_plan("approve_maintenance_invoice", "MH12AB1234", 8200), "R10_MONEY_HOLD", Action.hold_for_approval, RiskTier.approve),
    ("R11 portal write hold", lambda: bug_ev(),
     lambda: make_plan("hold_for_approval", ProposedPortalAction(type="deactivate_vehicle", target_id="MH12AB1234")),
     "R11_PORTAL_WRITE_HOLD", Action.hold_for_approval, RiskTier.approve),
    ("R11 deactivate driver", lambda: make_ev(classification=classification("other", module="driver_creation"),
                                              entities=[driver_entity()], matches=[match("driver_partner_id", best="DP10452")]),
     lambda: make_plan("hold_for_approval", ProposedPortalAction(type="deactivate_driver", target_id="DP10452")),
     "R11_PORTAL_WRITE_HOLD", Action.hold_for_approval, RiskTier.approve),
    ("R01 no entity", lambda: make_ev(classification=classification("bug")), lambda: None, "R01_NO_ENTITY",
     Action.ask_clarification, RiskTier.auto),
    ("R01 unclear with module but nothing to look up", lambda: make_ev(classification=classification("unclear", p=0.7)),
     lambda: None, "R01_NO_ENTITY", Action.ask_clarification, RiskTier.auto),
    ("R02 no match", lambda: bug_ev(matches=[match(status="no_match", best="MH12AB1243", conf=0.61, query="MH12AB1234")]),
     lambda: None, "R02_NO_MATCH", Action.ask_clarification, RiskTier.auto),
    ("R03 ambiguous", lambda: bug_ev(matches=[match(status="ambiguous", best="MH12AB1234", conf=0.88, alt="MH12AB1284", alt_conf=0.86)]),
     lambda: None, "R03_AMBIGUOUS", Action.ask_clarification, RiskTier.auto),
    ("R04 unclear kind", lambda: bug_ev(classification=classification("unclear", p=0.6)), lambda: None, "R04_UNCLEAR",
     Action.ask_clarification, RiskTier.auto),
    ("R04 low margin", lambda: bug_ev(classification=classification("bug", p=0.45, margin=0.05)), lambda: None, "R04_UNCLEAR",
     Action.ask_clarification, RiskTier.auto),
    ("R04 other with entity", lambda: make_ev(classification=classification("other"), entities=[vehicle_entity()],
                                              matches=[match()]), lambda: None, "R04_UNCLEAR", Action.ask_clarification, RiskTier.auto),
    ("R09 dedupe exact",
     lambda: bug_ev(open_tickets=[{"ticket_id": "T-77", "exact": True, "reporters": ["a", "b"]}]), lambda: None, "R09_DEDUPE",
     Action.raise_ticket, RiskTier.auto),
    ("R09 dedupe cosine", lambda: bug_ev(open_tickets=[{"ticket_id": "T-78", "cosine": 0.91, "reporters": 1}]), lambda: None,
     "R09_DEDUPE", Action.raise_ticket, RiskTier.auto),
    ("R15 incident", lambda: bug_ev(distinct_reporters_15m=3), lambda: None, "R15_INCIDENT", Action.raise_ticket, RiskTier.notify),
    ("R08 bug ticket", lambda: bug_ev(), lambda: None, "R08_BUG_TICKET", Action.raise_ticket, RiskTier.notify),
    ("R08 cosine below dedupe threshold", lambda: bug_ev(open_tickets=[{"ticket_id": "T-1", "cosine": 0.70}]), lambda: None,
     "R08_BUG_TICKET", Action.raise_ticket, RiskTier.notify),
    ("R06 sop answer", lambda: make_ev(classification=classification("flow_confusion"), sop=sop_answer(True, 0.93)),
     lambda: None, "R06_SOP_ANSWER", Action.reply_sop, RiskTier.auto),
    ("R07 handoff no sop", lambda: make_ev(classification=classification("flow_confusion"), sop=sop_answer(False, 0.21)),
     lambda: None, "R07_HANDOFF", Action.raise_ticket, RiskTier.notify),
    ("R07 handoff sop missing", lambda: make_ev(classification=classification("flow_confusion")), lambda: None, "R07_HANDOFF",
     Action.raise_ticket, RiskTier.notify),
    ("R16 chit chat", lambda: make_ev(classification=classification("other", p=0.9)), lambda: None, "R16_NO_ACTION", Action.ignore,
     RiskTier.auto),
]


@pytest.mark.parametrize("name,evb,planb,rule,action,tier", CASES, ids=[c[0] for c in CASES])
def test_rule_table(engine, name, evb, planb, rule, action, tier):
    d = dec(engine, evb(), planb())
    assert (d.rule_id, d.action, d.risk_tier) == (rule, action, tier), d.explanation
    assert d.requires_approval == (action == Action.hold_for_approval)
    assert "{" not in d.explanation  # template fully filled


# ---------------------------------------------------------------- R05
PORTAL_CASES = [
    ("ASN-423", {"available": True, "open_work_orders": [{"wo_id": "WO-9", "status": "open"}]}, "SOP-ASN-03", "WO-9"),
    ("MNT-409", {"available": True, "work_orders": [{"wo_id": "WO-3", "status": "in_progress"}]}, "SOP-MNT-01", "WO-3"),
    ("ONB-429", {"available": True, "onboarding": {"otp_attempts_24h": 4}}, "SOP-ONB-01", "4 OTP"),
    ("KYC-412", {"available": True, "documents": [{"status": "pending_review"}]}, "SOP-KYC-01", "manual review"),
    ("VEH-202", {"available": True, "vehicle": {"status": "pending_approval"}}, "SOP-VEH-03", "pending approval"),
    ("DOC-413", {"available": True, "upload": {"size_kb": 7168}}, "SOP-DOC-01", "7.0 MB"),
]


@pytest.mark.parametrize("code,portal,sop,fact", PORTAL_CASES, ids=[c[0] for c in PORTAL_CASES])
def test_r05_requires_portal_confirmation(engine, code, portal, sop, fact):
    ec = [{"code": code, "title": "t", "kind_hint": "user_error", "sop": sop, "source": "exact", "score": 1.0}]
    ev = bug_ev(error_codes=ec, portal=portal)
    d = dec(engine, ev, make_plan("raise_ticket"))
    assert d.rule_id == "R05_KNOWN_USER_ERROR" and d.action == Action.reply_sop
    assert sop in d.explanation and code in d.explanation and fact in d.explanation
    assert d.overrode_planner and d.reply_hint == "regenerate:reply_sop"
    assert ev.classification.kind.value == "flow_confusion" and ev.classification.overridden_by_rule == "R05_KNOWN_USER_ERROR"
    # same code, portal says otherwise -> normal bug path, NOT a user-error answer
    ev2 = bug_ev(error_codes=ec, portal={"available": True, "open_work_orders": [], "onboarding": {"otp_attempts_24h": 0},
                                         "documents": [], "vehicle": {"status": "active"}, "upload": {"size_kb": 100}})
    assert dec(engine, ev2, None).rule_id == "R08_BUG_TICKET"


def test_r05_not_applied_when_portal_down(engine):
    ec = [{"code": "ASN-423", "kind_hint": "user_error", "sop": "SOP-ASN-03", "source": "exact", "score": 1.0}]
    d = dec(engine, bug_ev(error_codes=ec, portal={"available": False}), None)
    assert d.rule_id == "R08_BUG_TICKET"


def test_r04_yields_to_confirmed_r05(engine):
    ec = [{"code": "ONB-429", "kind_hint": "user_error", "sop": "SOP-ONB-01", "source": "exact", "score": 1.0}]
    ev = make_ev(classification=classification("unclear", p=0.5, module="onboarding"), entities=[driver_entity()],
                 matches=[match("driver_partner_id", best="DP10452")], error_codes=ec,
                 portal={"available": True, "onboarding": {"otp_attempts_24h": 3}})
    assert dec(engine, ev, None).rule_id == "R05_KNOWN_USER_ERROR"


# ---------------------------------------------------------------- precedence, skips and special behaviour
def test_r14_flags_but_does_not_stop_and_discards_planner_action(engine):
    ev = bug_ev(classification=classification("bug", instructs=0.93))
    plan = make_plan("hold_for_approval", ProposedPortalAction(type="deactivate_vehicle", target_id="MH12AB1234"))
    d = dec(engine, ev, plan)
    assert d.rule_id == "R08_BUG_TICKET"  # the planner's portal write was dropped, not executed
    assert "[R14:" in d.explanation and "0.93" in d.explanation
    assert engine.proposed_action(ev, plan) is None


def test_r14_lifts_auto_to_notify(engine):
    ev = make_ev(classification=classification("other", p=0.9, instructs=0.8))
    d = dec(engine, ev, None)
    assert d.rule_id == "R16_NO_ACTION" and d.risk_tier == RiskTier.notify


def test_r10_skipped_when_target_unmatched_then_asks(engine):
    ev = make_ev(classification=classification("other", module="payouts"), entities=[driver_entity()],
                 matches=[match("driver_partner_id", status="no_match", best="DP10499", conf=0.4, query="DP10452")])
    d = dec(engine, ev, _money_plan())
    assert d.rule_id == "R02_NO_MATCH" and d.action == Action.ask_clarification


def test_r10_skipped_when_target_ambiguous(engine):
    ev = make_ev(classification=classification("other", module="payouts"), entities=[driver_entity()],
                 matches=[match("driver_partner_id", status="ambiguous", best="DP10452", conf=0.8, alt="DP10453", alt_conf=0.79)])
    assert dec(engine, ev, _money_plan()).rule_id == "R03_AMBIGUOUS"


def test_money_hold_with_no_entity_asks_instead(engine):
    ev = make_ev(classification=classification("other", module="payouts"))
    d = dec(engine, ev, _money_plan(target=""))
    assert d.rule_id == "R01_NO_ENTITY" and d.clarifying_slot == "driver"


def test_hold_explanation_carries_amount_and_type(engine):
    d = dec(engine, make_ev(classification=classification("other", module="payouts"), entities=[driver_entity()],
                            matches=[match("driver_partner_id", best="DP10452")]), _money_plan(amount=1200))
    assert "Rs 1200" in d.explanation and "reimburse_expense" in d.explanation and d.reply_hint == "held"


def test_dedupe_beats_incident_and_bug(engine):
    ev = bug_ev(distinct_reporters_15m=5, open_tickets=[{"ticket_id": "T-9", "exact": True, "reporters": 4}])
    d = dec(engine, ev, None)
    assert d.rule_id == "R09_DEDUPE" and "T-9" in d.explanation and "#5" in d.explanation


def test_asks_become_handoff_after_max_asks(engine):
    d = dec(engine, make_ev(classification=classification("bug"), attempts=2), None)
    assert d.rule_id == "R07_HANDOFF" and "clarifying questions" in d.explanation and d.action == Action.raise_ticket
    assert dec(engine, make_ev(classification=classification("bug"), attempts=1), None).rule_id == "R01_NO_ENTITY"


def test_ask_clarification_slots_and_hints(engine):
    d = dec(engine, make_ev(classification=classification("bug")), None)
    assert (d.clarifying_slot, d.reply_hint) == ("vehicle", "ask_vehicle")
    d = dec(engine, make_ev(classification=classification("bug", module="driver_creation")), None)
    assert (d.clarifying_slot, d.reply_hint) == ("driver", "ask_driver")
    d = dec(engine, bug_ev(matches=[match(status="ambiguous", alt="MH12AB1284", alt_conf=0.8)]), None)
    assert (d.clarifying_slot, d.reply_hint) == ("confirm_entity", "ask_confirm")


def test_howto_with_unmatched_plate_is_not_interrupted(engine):
    ev = make_ev(classification=classification("flow_confusion"), sop=sop_answer(True, 0.9),
                 matches=[match(status="no_match", best=None, conf=0.0, query="MH99ZZ9999")])
    assert dec(engine, ev, None).rule_id == "R06_SOP_ANSWER"


def test_planner_override_tracking(engine):
    ev = make_ev(classification=classification("flow_confusion"), sop=sop_answer(True, 0.9))
    d = dec(engine, ev, make_plan("raise_ticket"))
    assert d.rule_id == "R06_SOP_ANSWER" and d.planner_action == Action.raise_ticket and d.overrode_planner
    assert d.reply_hint == "regenerate:reply_sop"
    d = dec(engine, ev, make_plan("reply_sop"))
    assert not d.overrode_planner and d.reply_hint is None
    assert dec(engine, ev, None).planner_action is None


def test_no_classification_uses_planner_hint_not_confidence(engine):
    ev = make_ev(sop=sop_answer(True, 0.9))
    d = dec(engine, ev, make_plan("reply_sop"))
    assert d.rule_id in ("R06_SOP_ANSWER", "R04_UNCLEAR")  # never crashes; no-decide arm still decides
    assert dec(engine, make_ev(), None).action == Action.ask_clarification


def test_low_module_confidence_routes_to_fallback_pod(engine):
    ev = bug_ev(classification=classification("bug", mp=0.30, mmargin=0.02, module="assignment"))
    d = dec(engine, ev, None)
    assert d.rule_id == "R08_BUG_TICKET" and "pod-triage-humans" in d.explanation


def test_r08_explanation_names_pod_and_entity(engine):
    d = dec(engine, bug_ev(), None)
    assert "pod-allocation" in d.explanation and "MH12AB1234" in d.explanation and "0.97" in d.explanation


def test_post_draft_rules(engine):
    ev = bug_ev()
    g = engine.guard_fail(ev, "language", "reply was English for a Hindi sender")
    assert g.rule_id == "R12_GUARD_FAIL" and g.risk_tier == RiskTier.block and g.reply_hint == "safe_fallback"
    prior = dec(engine, ev, make_plan("raise_ticket"))
    p = engine.promise_fail(prior, "within 2 hours")
    assert p.rule_id == "R13_PROMISE" and "within 2 hours" in p.explanation and p.action == prior.action
    assert p.risk_tier == RiskTier.block


def test_every_rule_in_yaml_is_reachable_or_exposed(engine, rules_cfg):
    seen = {c[3] for c in CASES} | {"R05_KNOWN_USER_ERROR", "R12_GUARD_FAIL", "R13_PROMISE", "R14_INJECTION"}
    assert {r["id"] for r in rules_cfg["rules"]} <= seen
