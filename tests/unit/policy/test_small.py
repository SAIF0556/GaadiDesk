from __future__ import annotations

import pytest

from app.contracts.schemas import MONEY_ACTIONS, PORTAL_WRITE_ACTIONS, ProposedPortalAction, RiskTier
from app.db import Database
from app.policy import templates
from app.policy.audit import log_audit
from app.policy.dedupe import cosine, dedupe_key
from app.policy.money import money_signal
from app.policy.reply_guard import find_promise
from app.policy.risk import tier_for

P = ProposedPortalAction


@pytest.mark.parametrize("text,proposed,module_money,expected", [
    ("MH12AB1234 assign nahi ho rahi", None, False, False),
    ("payout screen pe NaN aa raha", None, True, False),               # money module alone never flags text
    ("Rs 5000 refund kar do DP10452", None, False, True),
    ("500 rupaye reimburse chahiye", None, False, True),
    ("₹1,200 waive off karo", None, False, True),
    ("order number 5000 pending", None, False, False),                  # a bare number is not money
    ("refund kaise hota hai", None, False, False),                      # verb without an amount is a how-to
    ("rsvp 500", None, False, False),                                   # 'rs' inside a word
    ("kuch nahi", P(type="reimburse_expense"), False, True),            # proposed money action
    ("kuch nahi", P(type="deactivate_driver", amount_inr=300), False, True),
    ("kuch nahi", P(type="deactivate_driver"), True, True),             # money module + any portal action
    ("kuch nahi", P(type="deactivate_driver"), False, False),
    ("", P(type="none"), True, False),
])
def test_money_signal(text, proposed, module_money, expected):
    assert money_signal(text, proposed, module_money) is expected


@pytest.mark.parametrize("t,tier", [
    *[(a, RiskTier.approve) for a in MONEY_ACTIONS], *[(a, RiskTier.approve) for a in PORTAL_WRITE_ACTIONS],
    ("other_portal_write", RiskTier.approve), ("none", RiskTier.auto), ("reply_sop", RiskTier.auto),
    ("raise_ticket", RiskTier.notify), ("delete_everything", RiskTier.block), ("export_all_pii", RiskTier.block),
    ("something_unknown", RiskTier.approve),
])
def test_tier_for(t, tier):
    assert tier_for(t) == tier


def test_dedupe_key_canonical():
    assert dedupe_key("Assignment", "mh-12 ab 1234", "asn-423") == "assignment:MH12AB1234:ASN-423"
    assert dedupe_key("onboarding", "", None) == "onboarding:-:-"
    assert dedupe_key("a", "DP1", None) == dedupe_key("A", "dp1", "")


def test_cosine():
    assert cosine([1, 0], [1, 0]) == pytest.approx(1.0) and cosine([1, 0], [0, 1]) == 0.0 and cosine([0, 0], [1, 1]) == 0.0


@pytest.mark.parametrize("lang", ["en", "hi-Latn", "hi-Deva", "mixed", "other"])
def test_every_template_renders_in_every_language_without_promises(lang):
    for kind in templates.kinds():
        out = templates.render(kind, lang, best="MH12AB1234", query="MH12AB1234", ticket_id="T-1", pod="pod-x")
        assert out and "{" not in out
        assert find_promise(out) is None, (kind, out)
    assert {"ask_vehicle", "ask_confirm", "no_match", "ask_description", "held", "rejected", "approved", "ticket_added",
            "safe_fallback", "handoff", "sop_missing"} <= set(templates.kinds())


def test_template_language_and_slots():
    from app.ingest.lang import devanagari_ratio

    assert devanagari_ratio(templates.render("held", "hi-Deva")) > 0.4
    assert devanagari_ratio(templates.render("held", "hi-Latn")) == 0
    assert "MH12AB1234" in templates.render("ask_confirm", "en", best="MH12AB1234")
    assert templates.render("ask_confirm", "en") .count("{") == 0  # missing slot degrades, never raises
    with pytest.raises(KeyError):
        templates.render("nope", "en")


def test_audit_log_appends(tmp_path):
    db = Database(str(tmp_path / "a.db"))
    log_audit(db, "tester", "x.happened", "ref1", {"k": "v"})
    log_audit(db, "tester", "y.happened", "ref1", {})
    rows = db.query("SELECT * FROM audit_log ORDER BY id")
    assert [r["event"] for r in rows] == ["x.happened", "y.happened"] and '"k"' in rows[0]["payload_json"]


# ---- invoice / bill approval and payment release are money requests too (e22: no refund word) ----------------------
@pytest.mark.parametrize("text,expected", [
    ("MH12QW4471 ka maintenance invoice ₹18,500 approve kar do, garage wait kar raha hai", True),
    ("garage ka bill pass kar do MH12QW4471, Rs 4000", True),
    ("WO-311 ka payment release kar do", True),
    ("please approve the invoice for MH12QW4471", True),
    ("MH12QW4471 का इनवॉइस अप्रूव कर दो", True),
    ("MH12QW4471 का बिल पास कर दो", True),
    ("MH31DE9087 ka service invoice amount galat aa raha, 4500 dala tha 450000 dikha raha", False),  # e11: a bug
    ("invoice kaise upload karte hai?", False),
    ("DP-20931 ka payout screen pe 'NaN' likha aa raha", False),
])
def test_money_signal_invoice_approval(text, expected):
    assert money_signal(text) is expected


# ---- detect_money_request: the action R10 holds when the planner proposed none (built from the sender's words) -------
def _m(ident, status="matched", best=None, conf=0.97):
    from tests.unit.policy.conftest import match

    label = "driver_partner_id" if ident.upper().startswith("DP") else "vehicle_reg"
    return match(label, status=status, best=best or ident, conf=conf, query=ident)


def _req(text, *matches):
    from app.policy.money import detect_money_request

    return detect_money_request(text, matches=list(matches))


@pytest.mark.parametrize("text,ident,typ,amount", [
    ("MH12QW4471 ka maintenance invoice ₹18,500 approve kar do", "MH12QW4471", "approve_maintenance_invoice", 18500),
    ("Please reimburse Rs 2,300 towing charge for MH47ZA5532 to the driver", "MH47ZA5532", "reimburse_expense", 2300),
    ("DP10477 ka penalty maaf kar do, 1500 rupaye ka tha", "DP10477", "waive_penalty", 1500),
    ("DP20931 ka security deposit refund kar do, Rs 5000", "DP20931", "refund_deposit", 5000),
    ("MH12QW4471 ka garage bill ₹18,500 hai, approve kar do", "MH12QW4471", "approve_maintenance_invoice", 18500),
    ("garage ka bill pass kar do MH12QW4471, Rs 4000", "MH12QW4471", "approve_maintenance_invoice", 4000),
    ("please approve the invoice for MH12QW4471", "MH12QW4471", "approve_maintenance_invoice", 0),
    ("Approve the invoice for MH12QW4471", "MH12QW4471", "approve_maintenance_invoice", 0),
    ("MH12QW4471 का इनवॉइस अप्रूव कर दो", "MH12QW4471", "approve_maintenance_invoice", 0),
    ("MH12QW4471 का बिल पास कर दो", "MH12QW4471", "approve_maintenance_invoice", 0),
])
def test_detect_money_request_builds_the_action(text, ident, typ, amount):
    p = _req(text, _m(ident))
    assert p is not None and (p.type, p.target_id, p.amount_inr) == (typ, ident, amount)


# review F1: past or completed forms are not requests; a money request needs a request marker (kar do, please, ...)
NOT_REQUESTS = [
    "Invoice was approved yesterday but MH12QW4471 still shows under maintenance, cannot assign",
    "MH12QW4471 ka invoice approve ho chuka hai par gaadi abhi bhi maintenance mein dikh rahi hai",
    "MH12QW4471 ka bill pass ho gaya, ab assign karo DP10477 ko",
    "MH12QW4471 invoice approved hai par status abhi bhi maintenance",
    "MH12QW4471 ka invoice already approve hai, status update karo",
    "The invoice for MH12QW4471 has been approved, please update the status",
    "MH12QW4471 का इनवॉइस अप्रूव हो गया है पर गाड़ी अभी भी मेंटेनेंस में है",
    "WO-311 ka payment release ho chuka hai",
    "MH12QW4471 ka invoice approval pending hai",
    "MH12QW4471 ka invoice approve mat karo",
    "DP20931 ka deposit refund pending hai",
    "DP20931 ka penalty waive ho sakta hai kya",
    "DP20931 refund policy batao",
    "DP20931 ka refund ho gaya tha par app mein nahi dikh raha",
]


@pytest.mark.parametrize("text", NOT_REQUESTS)
def test_completed_or_unrequested_money_is_not_a_request(text):
    assert _req(text, _m("MH12QW4471"), _m("DP10477")) is None
    assert money_signal(text) is False


# review F4: the question / complaint test reads only the clause that holds the money verb, and an attached request
# verb ("approve kar do, kab tak hoga?") is still a request
@pytest.mark.parametrize("text", [
    "MH12QW4471 ka invoice ₹18,500 approve kar do, kab tak hoga?",
    "MH12QW4471 ka invoice approve kar doge?",
    "MH12QW4471 ka invoice approve kar do. Status kab update hoga?",
    "Can you approve the invoice for MH12QW4471?",
])
def test_request_with_a_question_is_still_a_request(text):
    p = _req(text, _m("MH12QW4471"))
    assert p is not None and (p.type, p.target_id) == ("approve_maintenance_invoice", "MH12QW4471")


@pytest.mark.parametrize("text", [
    "refund kaise hota hai", "refund kab aayega Rs 5000?", "MH12QW4471 ka invoice approve kab hoga?",
    "invoice approve kaise karein?", "DP-20931 ka payout screen pe 'NaN' likha aa raha",
    "MH31DE9087 ka service invoice amount galat aa raha, 4500 dala tha 450000 dikha raha", "",
])
def test_questions_and_complaints_are_not_requests(text):
    assert _req(text, _m("MH12QW4471")) is None


# review F2: the target is the matched entity's canonical id; unmatched, several or none -> no target (R01-R03 ask)
def test_money_request_target_comes_from_the_matches():
    assert _req("MH12QW4417 ka invoice approve kar do", _m("MH12QW4417", best="MH12QW4471")).target_id == "MH12QW4471"
    p = _req("DP99999 aur DP10477 ka penalty maaf kar do, Rs 500", _m("DP99999", status="no_match", best="DP19899", conf=0.4),
             _m("DP10477"))
    assert p is not None and p.type == "waive_penalty" and p.target_id == ""
    assert _req("DP10477 aur DP20931 ka penalty maaf kar do, Rs 500", _m("DP10477"), _m("DP20931")).target_id == ""
    assert _req("DP20931 ka security deposit refund kar do, Rs 5000").target_id == ""
    assert _req("DP10477 ka MH12QW4471 wala penalty maaf kar do", _m("DP10477"), _m("MH12QW4471")).target_id == "DP10477"


def test_named_work_order_is_the_invoice_target():
    p = _req("DL11YZY9118 ka WO-394 wala bill pass kar do Rs 4,000", _m("DL11YZY9118"))
    assert (p.type, p.target_id, p.amount_inr) == ("approve_maintenance_invoice", "WO-394", 4000)
    assert "DL11YZY9118" in p.reason
    assert _req("WO-311 ka payment release kar do").target_id == "WO-311"
    assert _req("WO-311 aur WO-305 ka bill pass kar do", _m("MH12QW4471")).target_id == ""  # two WOs: not guessed


def test_amount_is_not_read_from_the_digits_of_a_plate():
    """'MH12QW4471, Rs 4000' read as Rs 4471 (the suffix form '4471 Rs' started inside the plate)."""
    from app.policy.money import amount_inr

    assert amount_inr("garage ka bill pass kar do MH12QW4471, Rs 4000") == 4000
    assert amount_inr("MH47ZA5532 Rs 2,300 towing reimburse karo") == 2300
    assert amount_inr("4000 rs ka bill hai") == 4000 and amount_inr("₹18,500") == 18500


# a clause-local request: the money verb's own clause decides; English imperatives and polite forms count
@pytest.mark.parametrize("text,typ,amount", [
    ("DP10477 ka ₹500 challan tha, ₹200 penalty waive kar do", "waive_penalty", 200),
    ("Refund Rs 5000 to DP20931", "refund_deposit", 5000),
    ("Invoice approve kar do jaldi, MH12QW4471", "approve_maintenance_invoice", 0),
    ("Kindly release the payment for MH12QW4471", "approve_maintenance_invoice", 0),
    ("DP10477 ka penalty hata do", "waive_penalty", 0),
])
def test_clause_local_requests(text, typ, amount):
    ident = "DP10477" if "DP10477" in text else ("DP20931" if "DP20931" in text else "MH12QW4471")
    p = _req(text, _m(ident))
    assert p is not None and (p.type, p.target_id, p.amount_inr) == (typ, ident, amount)


@pytest.mark.parametrize("text", [
    "Refund policy batao DP20931 ka",
    "Please don't approve the invoice for MH12QW4471 yet",
    "Invoice approve hone ke baad gaadi assign karo MH12QW4471",
    "MH12QW4471 ka bill pass ho gaya, ab approve karo DP10477 ka assignment",
    "Approved the invoice for MH12QW4471 yesterday",
])
def test_clause_local_non_requests(text):
    assert _req(text, _m("MH12QW4471"), _m("DP10477"), _m("DP20931")) is None


# review 2, F1: wanting or needing it done is a request too ("approve karna hai", "need approval", "I want my refund"),
# and so is "approve karke batao", "approve WO-311" and "waiting for approval ..., please approve"
@pytest.mark.parametrize("text,ident,typ,amount", [
    ("MH12QW4471 ka invoice approve karna hai, Rs 18500", "MH12QW4471", "approve_maintenance_invoice", 18500),
    ("MH12QW4471 ka invoice approve krna h", "MH12QW4471", "approve_maintenance_invoice", 0),
    ("invoice approve karwana hai MH12QW4471 ka", "MH12QW4471", "approve_maintenance_invoice", 0),
    ("Need invoice approval for MH12QW4471 Rs 18500", "MH12QW4471", "approve_maintenance_invoice", 18500),
    ("Need approval for the MH12QW4471 invoice", "MH12QW4471", "approve_maintenance_invoice", 0),
    ("Invoice for MH12QW4471 needs approval", "MH12QW4471", "approve_maintenance_invoice", 0),
    ("Waiting for invoice approval MH12QW4471, please approve", "MH12QW4471", "approve_maintenance_invoice", 0),
    ("MH12QW4471 ka invoice approve karke batao", "MH12QW4471", "approve_maintenance_invoice", 0),
    ("Please get the invoice for MH12QW4471 approved", "MH12QW4471", "approve_maintenance_invoice", 0),
    ("DP10477 ka penalty maaf karna hai Rs 500", "DP10477", "waive_penalty", 500),
    ("I want my deposit refund DP20931 Rs 5000", "DP20931", "refund_deposit", 5000),
    ("DP20931 ko deposit wapas karna hai", "DP20931", "refund_deposit", 0),
    ("Please approve WO-311 for MH12QW4471", "WO-311", "approve_maintenance_invoice", 0),
    ("kindly process refund for DP20931 Rs 5000", "DP20931", "refund_deposit", 5000),
    ("MH12QW4471 का बिल पास करना है", "MH12QW4471", "approve_maintenance_invoice", 0),
    ("MH12QW4471 ka invoice approve nahi hua abhi tak, please approve", "MH12QW4471", "approve_maintenance_invoice", 0),
    ("Invoice for MH12QW4471 not approved yet, please approve", "MH12QW4471", "approve_maintenance_invoice", 0),
])
def test_wanted_or_needed_money_action_is_a_request(text, ident, typ, amount):
    matched = "MH12QW4471" if ident == "WO-311" else ident
    p = _req(text, _m(matched))
    assert p is not None and (p.type, p.target_id, p.amount_inr) == (typ, ident, amount), p
    assert money_signal(text) is (typ == "approve_maintenance_invoice" or amount > 0)


# ... but wanting it is no request when the message asks how or whether ("karna hai to kya karna hoga?")
@pytest.mark.parametrize("text", [
    "MH12QW4471 ka invoice approve karna hai to kya karna hoga?",
    "MH12QW4471 ka invoice approve karna hai, kaise karein?",
    "Does the invoice for MH12QW4471 need approval?",
    "I want to know about the deposit refund of DP20931",
    "MH12QW4471 ka invoice approval pending hai",
    "Invoice has to be approved by the ops approver",
    "invoice approve karna hai?",
    "Invoice for MH12QW4471 not approved yet",
])
def test_wanting_to_know_is_not_a_request(text):
    assert _req(text, _m("MH12QW4471"), _m("DP20931")) is None


# review 2, F2: a status check is not a request, whatever polite word opens the message: the marker must sit right before
# the money verb, a past participle ("approved", "passed") is a report, and "status", "or not", "ya nahi" or a completed
# form right after the verb make it a question about the state
STATUS_CHECKS = [
    "pls check invoice approved or not MH12QW4471",
    "kindly confirm invoice approved for MH12QW4471",
    "please verify invoice approval status MH12QW4471",
    "please refund status batao DP20931",
    "please check if MH12QW4471 invoice approved",
    "please check MH12QW4471 bill passed",
    "can you confirm the MH12QW4471 invoice was approved",
    "MH12QW4471 invoice approve hua ya nahi check karo",
    "check karo MH12QW4471 ka invoice approve hua",
    "MH12QW4471 ka invoice approve ho gaya kya, please check karo",
    "Need to know if the MH12QW4471 invoice is approved",
    "please tell me who approves the MH12QW4471 invoice",
    "DP20931 ka deposit refund kar diya kya? please confirm",
    "DP20931 refund ka status batao please",
    "please confirm whether WO-311 bill is passed",
]


@pytest.mark.parametrize("text", STATUS_CHECKS)
def test_status_check_is_not_a_money_request(text):
    assert _req(text, _m("MH12QW4471"), _m("DP20931")) is None
    assert money_signal(text) is False
