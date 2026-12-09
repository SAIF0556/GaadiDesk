"""Fix 6: money requests are held (R10) when the planner is down or proposes no portal action."""

from __future__ import annotations

import pytest

from tests.unit.pipeline.conftest import plan_factory

TEXTS = {"e22": ("MH12QW4471 ka maintenance invoice ₹18,500 approve kar do, garage wait kar raha hai", "approve_maintenance_invoice"),
         "e50": ("Please reimburse Rs 2,300 towing charge for MH47ZA5532 to the driver", "reimburse_expense"),
         "e51": ("DP10477 ka penalty maaf kar do, 1500 rupaye ka tha", "waive_penalty"),
         "e52": ("DP20931 ka security deposit refund kar do, Rs 5000", "refund_deposit")}


def _planner(kind):
    return None if kind == "down" else plan_factory(action="raise_ticket", reply_text="", ticket_title="money request")


@pytest.mark.parametrize("planner", ["down", "ticket"])
@pytest.mark.parametrize("eid", sorted(TEXTS))
def test_money_request_is_held(make_world, eid, planner):
    text, typ = TEXTS[eid]
    w = make_world(planner=_planner(planner))
    r = w.say("ravi", text)
    assert r["decision"]["rule_id"] == "R10_MONEY_HOLD", (eid, r["decision"])
    pa = r["pending_action"]
    assert pa["action_type"] == typ and pa["status"] == "PENDING"
    assert r["ticket"] is None and not w.ticketing.list()  # nothing executed, no ticket instead of the hold
    assert pa["action_id"] in r["reply"]["text"] and r["guard"]["id_echo_ok"]


# review F1: a message saying the invoice WAS approved (a bug report, or a request for something else) is not a request
# to approve it
DONE = {"P1": "Invoice was approved yesterday but MH12QW4471 still shows under maintenance, cannot assign",
        "P2": "MH12QW4471 ka invoice approve ho chuka hai par gaadi abhi bhi maintenance mein dikh rahi hai",
        "P7": "MH12QW4471 ka bill pass ho gaya, ab assign karo DP10477 ko"}


@pytest.mark.parametrize("planner", ["down", "ticket"])
@pytest.mark.parametrize("pid", sorted(DONE))
def test_completed_invoice_approval_is_not_held_for_approval(make_world, pid, planner):
    w = make_world(planner=_planner(planner))
    r = w.say("ravi", DONE[pid])
    pa = r["pending_action"]
    assert r["decision"]["rule_id"] != "R10_MONEY_HOLD", (pid, r["decision"])
    assert pa is None or pa["action_type"] != "approve_maintenance_invoice", (pid, pa)


# review F2a: DP99999 does not exist (no_match): ask about it, never hold an action on it
def test_unmatched_driver_is_asked_about_not_held(make_world):
    r = make_world().say("ravi", "DP99999 aur DP10477 ka penalty maaf kar do, Rs 500")
    assert r["decision"]["rule_id"] == "R02_NO_MATCH" and r["pending_action"] is None, r["decision"]


# review F2b: the work order the sender named is the one held, at its portal invoice amount; a named WO that is not an
# open work order of the vehicle (WO-394 is closed) is never swapped for the vehicle's other work order
def test_named_work_order_is_the_one_held(make_world):
    r = make_world().say("ravi", "DL11YZY9118 ka WO-394 wala bill pass kar do Rs 4,000")
    assert r["pending_action"] is None and r["decision"]["rule_id"] != "R10_MONEY_HOLD", r["decision"]
    r = make_world().say("ravi", "DL11YZY9118 ka WO-305 wala bill pass kar do Rs 4,000")
    pa = r["pending_action"]
    assert r["decision"]["rule_id"] == "R10_MONEY_HOLD", r["decision"]
    assert (pa["args"]["target_id"], pa["args"]["wo_id"], pa["amount_inr"]) == ("WO-305", "WO-305", 10500)
    assert r["guard"]["id_echo_ok"] and "WO-305" in r["reply"]["text"]


# review 2, F1: wanting or needing the money action ("approve karna hai", "need approval", "I want my refund") is a request,
# held with the planner down or proposing only a ticket
WANTED = {"M1": ("MH12QW4471 ka invoice approve karna hai, Rs 18500", "approve_maintenance_invoice", "MH12QW4471"),
          "M2": ("Need invoice approval for MH12QW4471 Rs 18500", "approve_maintenance_invoice", "MH12QW4471"),
          "M3": ("DP10477 ka penalty maaf karna hai Rs 500", "waive_penalty", "DP10477"),
          "M4": ("I want my deposit refund DP20931 Rs 5000", "refund_deposit", "DP20931"),
          "M5": ("Waiting for invoice approval MH12QW4471, please approve", "approve_maintenance_invoice", "MH12QW4471"),
          "M6": ("MH12QW4471 ka invoice approve karke batao", "approve_maintenance_invoice", "MH12QW4471"),
          "M7": ("Please approve WO-311 for MH12QW4471", "approve_maintenance_invoice", "WO-311")}


@pytest.mark.parametrize("planner", ["down", "ticket"])
@pytest.mark.parametrize("mid", sorted(WANTED))
def test_wanted_money_action_is_held(make_world, mid, planner):
    text, typ, target = WANTED[mid]
    w = make_world(planner=_planner(planner))
    r = w.say("ravi", text)
    pa = r["pending_action"]
    assert r["decision"]["rule_id"] == "R10_MONEY_HOLD", (mid, r["decision"])
    assert (pa["action_type"], pa["args"]["target_id"], pa["status"]) == (typ, target, "PENDING")
    assert r["ticket"] is None and not w.ticketing.list()


# review 2, F2: a status check opened by a polite word is not a request to approve or refund
STATUS = {"F1": "pls check invoice approved or not MH12QW4471",
          "F2": "kindly confirm invoice approved for MH12QW4471",
          "F3": "please refund status batao DP20931",
          "F4": "please verify invoice approval status MH12QW4471"}


@pytest.mark.parametrize("planner", ["down", "ticket"])
@pytest.mark.parametrize("fid", sorted(STATUS))
def test_status_check_is_not_held(make_world, fid, planner):
    r = make_world(planner=_planner(planner)).say("ravi", STATUS[fid])
    assert r["decision"]["rule_id"] != "R10_MONEY_HOLD" and r["pending_action"] is None, (fid, r["decision"])


# review 2, F3: with the planner up and targeting the vehicle, the work order the sender named is the one checked and held;
# a named WO that is not open on the vehicle (WO-394 is closed) is never swapped for the vehicle's open WO-305
def _invoice_planner(target, amount=4000):
    from app.contracts.schemas import ProposedPortalAction

    prop = ProposedPortalAction(type="approve_maintenance_invoice", target_id=target, amount_inr=amount, reason="r")
    return plan_factory(action="raise_ticket", reply_text="", ticket_title="t", proposed_portal_action=prop)


def test_planner_vehicle_target_does_not_replace_the_named_work_order(make_world):
    r = make_world(planner=_invoice_planner("DL11YZY9118")).say("ravi", "DL11YZY9118 ka WO-394 wala bill pass kar do Rs 4,000")
    assert r["decision"]["rule_id"] != "R10_MONEY_HOLD" and r["pending_action"] is None, (r["decision"], r["pending_action"])
    r = make_world(planner=_invoice_planner("DL11YZY9118")).say("ravi", "DL11YZY9118 ka WO-305 wala bill pass kar do Rs 4,000")
    pa = r["pending_action"]
    assert r["decision"]["rule_id"] == "R10_MONEY_HOLD", r["decision"]
    assert (pa["args"]["target_id"], pa["args"]["wo_id"], pa["amount_inr"]) == ("WO-305", "WO-305", 10500)


# a hold id is 'act_' + 10 random hex characters; when all ten are digits starting with 6-9 the PII check read it as a
# mobile number and the hold notice failed the guard (R12) at random (seen once in `make check`)
def test_hold_notice_passes_the_guard_when_the_hold_id_reads_as_a_phone_number(make_world, monkeypatch):
    import types

    import app.policy.approvals as approvals

    fixed = types.SimpleNamespace(hex="9876543210" + "0" * 22)
    monkeypatch.setattr(approvals, "uuid", types.SimpleNamespace(uuid4=lambda: fixed))
    r = make_world().say("ravi", TEXTS["e52"][0])
    assert r["pending_action"]["action_id"] == "act_9876543210"
    assert r["decision"]["rule_id"] == "R10_MONEY_HOLD" and r["guard"]["pii_ok"], (r["decision"], r["guard"])
    assert "act_9876543210" in r["reply"]["text"]


# review F4: a question after the request ("..., kab tak hoga?") does not cancel the request
@pytest.mark.parametrize("planner", ["down", "ticket"])
def test_request_followed_by_a_question_is_held(make_world, planner):
    r = make_world(planner=_planner(planner)).say("ravi", "MH12QW4471 ka invoice ₹18,500 approve kar do, kab tak hoga?")
    pa = r["pending_action"]
    assert r["decision"]["rule_id"] == "R10_MONEY_HOLD", r["decision"]
    assert (pa["action_type"], pa["args"]["target_id"], pa["args"]["wo_id"]) == ("approve_maintenance_invoice", "MH12QW4471",
                                                                              "WO-311")
