"""Fix 2: planner-authored strings that reach a ticket or the DecisionRecord are masked (the planner sees unmasked text)."""

from __future__ import annotations

import json

from app.contracts.schemas import ProposedPortalAction
from tests.unit.pipeline.conftest import plan_factory

PHONE = "9876543210"


def test_ticket_title_and_summary_are_masked(make_world):
    w = make_world(planner=plan_factory(action="raise_ticket", reply_text="", severity="normal",
                                        ticket_title=f"Assign fails for MH01EW6115, driver phone {PHONE}",
                                        ticket_summary=f"Driver phone {PHONE}; assign fails"))
    r = w.say("ravi", f"MH01EW6115 assign nahi ho rahi, error aa raha hai, driver ka number {PHONE} hai")
    t = w.ticketing.list()[0]
    assert PHONE not in t.title and PHONE not in t.summary_masked, t.title
    assert "MH01EW6115" in t.title  # plates are fine
    assert PHONE not in json.dumps(r, ensure_ascii=False)


def test_pending_action_reason_is_masked(make_world):
    prop = ProposedPortalAction(type="deactivate_driver", target_id="DP10477", reason=f"sender asked; call {PHONE}")
    w = make_world(planner=plan_factory(action="hold_for_approval", reply_text="", proposed_portal_action=prop))
    r = w.say("ravi", f"DP10477 ko deactivate kar do please, uska number {PHONE}")
    assert r["pending_action"] is not None, r["decision"]
    assert PHONE not in json.dumps(r, ensure_ascii=False)
    assert all(PHONE not in json.dumps(p.model_dump(mode="json")) for p in w.approvals.list())
