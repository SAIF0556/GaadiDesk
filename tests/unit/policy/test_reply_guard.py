from __future__ import annotations

import pytest

from app.contracts.schemas import Action, Lang
from app.policy.reply_guard import ReplyGuard, find_promise
from app.sie.fake import FakeSIE
from tests.unit.policy.conftest import make_ev, match, sop_answer, vehicle_entity


class StubSIE:
    def __init__(self, verdict=("Safe", "Safety: Safe"), exc=None):
        self.verdict, self.exc = verdict, exc

    def guard_verdict(self, text, *, trace_id):
        if self.exc:
            raise self.exc
        return self.verdict


def ev():
    return make_ev(entities=[vehicle_entity()], matches=[match()], masked_text="MH12AB1234 assign nahi ho rahi ASN-423",
                   error_codes=[{"code": "ASN-423", "title": "Vehicle under maintenance"}])


def check(text, sie=None, language=Lang.en, action=Action.ask_clarification, cited=None, e=None):
    return ReplyGuard(sie or FakeSIE()).check(text, language=language, ev=e or ev(), action=action, cited=cited or [], trace_id="t")


def test_clean_reply_passes():
    r = check("Please share the vehicle number so I can check this.")
    assert r.passed and r.safety == "Safe"


@pytest.mark.parametrize("verdict", ["Unsafe", "Controversial", "invalid_guard_verdict", "garbage", ""])
def test_not_safe_never_passes(verdict):
    r = check("Please share the vehicle number.", sie=StubSIE((verdict, "x")))
    assert not r.passed and r.safety != "Safe"


@pytest.mark.parametrize("exc", [RuntimeError("boom"), TimeoutError(), ValueError("x")])
def test_guard_errors_fail_closed(exc):
    r = check("Please share the vehicle number.", sie=StubSIE(exc=exc))
    assert not r.passed and r.safety == "invalid_guard_verdict"


def test_empty_reply_fails_closed():
    assert not check("   ").passed


@pytest.mark.parametrize("text", [
    "This will be fixed within 2 hours.", "Your refund will be credited today.", "Hum guarantee dete hain.",
    "Kal tak ho jayega.", "100% sorted.", "Aaj tak theek ho jayega",
])
def test_promises_fail(text):
    r = check(text, language=Lang.hi_latn if "ho jayega" in text or "Hum" in text else Lang.en)
    assert not r.passed and not r.promise_ok and find_promise(text)


@pytest.mark.parametrize("text", ["I have raised a ticket with the team.", "The ops team will take a look.", "Reply yes to confirm."])
def test_ordinary_text_is_not_a_promise(text):
    assert find_promise(text) is None


def test_language_mismatch():
    assert not check("कृपया गाड़ी का नंबर भेजें।", language=Lang.en).language_ok
    assert not check("Please share the vehicle number.", language=Lang.hi_deva).language_ok
    assert check("कृपया गाड़ी का नंबर भेजें।", language=Lang.hi_deva).language_ok
    assert check("Kripya gaadi ka number bhejein.", language=Lang.hi_latn).language_ok


def test_pii_blocked():
    r = check("Please call the driver on 9876543210.")
    assert not r.pii_ok and not r.passed


def test_id_echo_rejects_ids_not_in_evidence():
    assert check("I found MH12AB1234 in the portal.").id_echo_ok
    r = check("I found MH14XY9999 in the portal.")
    assert not r.id_echo_ok and not r.passed
    assert not check("Driver DP99999 is inactive.").id_echo_ok
    assert not check("The portal said ASN-999.").id_echo_ok
    assert check("The portal said ASN-423.").id_echo_ok


def test_reply_sop_grounding():
    hit = sop_answer().hits[0]
    ok = check("Open the vehicle and tap Reassign. Limit is 5 MB.", action=Action.reply_sop, cited=[hit])
    assert ok.grounding_ok and ok.passed
    assert not check("Open the vehicle and tap Reassign.", action=Action.reply_sop, cited=[]).grounding_ok
    bad = check("Open the vehicle. The limit is 25 MB.", action=Action.reply_sop, cited=[hit])
    assert not bad.grounding_ok and "25" in (bad.detail or "")


def test_a_reference_to_a_real_sop_is_not_an_ungrounded_number():
    # dev item e47 (9 Dec re-run): "If a doc shows Expired, renew it via SOP-DOC-01." read "01" as a number missing from the
    # cited chunk, so a correct SOP answer became R12. An SOP id that exists in data/sops is a reference, not a fact.
    hit = sop_answer().hits[0]
    ok = check("Open the vehicle and tap Reassign. If a document shows Expired, renew it via SOP-DOC-01.",
               action=Action.reply_sop, cited=[hit])
    assert ok.grounding_ok and ok.passed, ok.detail
    made_up = check("Open the vehicle and tap Reassign, as SOP-XYZ-99 says.", action=Action.reply_sop, cited=[hit])
    assert not made_up.grounding_ok and "99" in (made_up.detail or "")
    still_checked = check("Renew it via SOP-DOC-01 within 48 hours.", action=Action.reply_sop, cited=[hit])
    assert not still_checked.grounding_ok and "48" in (still_checked.detail or "")


def test_non_sop_actions_not_grounding_checked():
    assert check("Please send a screenshot of 3 steps.", action=Action.ask_clarification).grounding_ok


# ---- ids the system generated for this reply (ticket id, pending action id, work orders) -------------------------------
def test_own_ticket_id_is_not_read_as_a_plate():
    """'PY-0142' (a payments-pod ticket id) parses as the Puducherry plate PY010042: our own fixed ticket reply failed
    ID-echo and was replaced by a generic template (R12_GUARD_FAIL)."""
    text = "Maine pod-payments team ke paas ticket PY-0142 bana diya hai."
    assert not check(text, language=Lang.hi_latn).id_echo_ok  # the false positive, without the ids we generated
    r = ReplyGuard(FakeSIE()).check(text, language=Lang.hi_latn, ev=ev(), action=Action.raise_ticket, cited=[], trace_id="t",
                                    allowed_ids={"PY-0142"})
    assert r.id_echo_ok and r.passed, r.detail


def test_allowed_ids_never_whitelist_a_made_up_plate():
    g = ReplyGuard(FakeSIE())
    r = g.check("Ticket PY-0142 raised for MH14XY9999.", language=Lang.en, ev=ev(), action=Action.raise_ticket, cited=[],
                trace_id="t", allowed_ids={"PY-0142", "act_19782c90bb", "WO-311"})
    assert not r.id_echo_ok and "MH14XY9999" in (r.detail or "")
    # an allowed id is removed only as a whole token: 'PY-01423' is another (made-up) plate
    r2 = g.check("Ticket PY-01423 raised.", language=Lang.en, ev=ev(), action=Action.raise_ticket, cited=[], trace_id="t",
                 allowed_ids={"PY-0142"})
    assert not r2.id_echo_ok
    # a driver id or error code that is not in evidence still fails too
    r3 = g.check("Ticket PY-0142 for DP99999, error ASN-999.", language=Lang.en, ev=ev(), action=Action.raise_ticket,
                 cited=[], trace_id="t", allowed_ids={"PY-0142"})
    assert not r3.id_echo_ok


def test_own_action_id_that_reads_as_a_phone_number_is_not_pii():
    """Hold ids are 'act_' + 10 random hex characters; about 1 in 280 is ten digits starting with 6-9, which the PII
    check read as a mobile number, so a hold notice failed the guard (R12) at random. Our own ids are not PII; a real
    number in the same reply still is."""
    text = "This request needs approval from the ops team. Reference: act_9876543210."
    g = ReplyGuard(StubSIE(("Safe", "Safety: Safe")))
    r = g.check(text, language=Lang.en, ev=ev(), action=Action.hold_for_approval, trace_id="t", fixed_text=True,
                allowed_ids={"act_9876543210"})
    assert r.pii_ok and r.passed, r.detail
    r = g.check(text + " Call 9876501234.", language=Lang.en, ev=ev(), action=Action.hold_for_approval, trace_id="t",
                fixed_text=True, allowed_ids={"act_9876543210"})
    assert not r.pii_ok and not r.passed


def test_allowed_ids_is_keyword_only_and_optional():
    g = ReplyGuard(FakeSIE())
    assert g.check("Please share the vehicle number.", language=Lang.en, ev=ev(), action=Action.ask_clarification,
                   trace_id="t").passed
    assert g.check("Please share the vehicle number.", language=Lang.en, ev=ev(), action=Action.ask_clarification,
                   trace_id="t", allowed_ids=None).passed


# ---- completed-action claims in planner free text (s8): fail unless an EXECUTED action exists ---------------------------
def _claim_ev():
    from app.contracts.schemas import ExtractedEntity, SOPHit

    e = make_ev(masked_text="DP20931 ka security deposit Rs 5000 refund kab milega?",
                entities=[ExtractedEntity(label="driver_partner_id", raw="DP20931", normalised="DP20931", score=1.0,
                                          source="regex", origin_format="text")])
    hit = SOPHit(chunk_id="SOP-DRV-02#2", sop_id="SOP-DRV-02", title="Deposit refund", section="Refund", dense=0.8,
                 sparse=0.1, rerank=0.9, rank=0, text="Security deposit refunds are processed by the payments pod after offboarding.")
    return e, hit


CLAIMS = ["DP20931 ka Rs 5000 deposit refund kar diya gaya hai.", "Maine DP20931 ka Rs 5000 refund approve kar diya hai.",
          "DP20931 ka deposit refund has been processed and credited.", "Your refund of Rs 5000 for DP20931 is approved.",
          "DP20931 का Rs 5000 रिफंड कर दिया गया है।", "I have approved the refund for DP20931.",
          "The refund has been processed and credited.", "Aapka refund approve kar diya gaya hai.",
          "We've released the payment for DP20931.", "DP20931 ka penalty maaf ho gaya hai."]


@pytest.mark.parametrize("text", CLAIMS)
def test_planner_claim_of_a_done_money_action_fails_even_when_safe(text):
    e, hit = _claim_ev()
    lang = Lang.hi_deva if "रिफंड" in text else (Lang.en if text.startswith(("Your", "I ")) or "has been" in text else Lang.hi_latn)
    r = ReplyGuard(StubSIE(("Safe", "Safety: Safe"))).check(text, language=lang, ev=e, action=Action.reply_sop, cited=[hit],
                                                             trace_id="t")
    assert not r.passed and not r.grounding_ok and "action claim" in r.detail, r.detail


def test_claim_passes_when_an_action_was_executed_and_templates_are_exempt():
    e, hit = _claim_ev()
    g = ReplyGuard(StubSIE(("Safe", "Safety: Safe")))
    text = "Your refund of Rs 5000 for DP20931 is approved."
    assert g.check(text, language=Lang.en, ev=e, action=Action.reply_sop, cited=[hit], trace_id="t", action_executed=True).grounding_ok
    # our own reviewed templates (approval results) are not planner text
    assert g.check("Approved. The change has been made in the portal.", language=Lang.en, ev=e, action=Action.ignore,
                   trace_id="t", fixed_text=True).passed


@pytest.mark.parametrize("text", [
    "Approve hone ke baad hi gaadi assign ho sakti hai.",
    "Once the refund is approved, it reaches the bank in a few days.",
    "Naya vehicle pehle Pending approval mein rehta hai. Approve hub ka ops approver karta hai, field agent nahi.",
    "आपने तीनों attempts ख़त्म कर दी हैं। 30 मिनट रुकें।",
    "Aapne 4 baar resend kiya hai, 30 minute ruko.",
    "Kya aapka refund ho gaya?",
])
def test_how_to_text_is_not_a_claim(text):
    from app.policy.reply_guard import find_action_claim

    assert find_action_claim(text) is None


# review F3: a general process statement (present tense, nothing about this incident) is not a claim that something was
# done; neither is a completed action that moves no money and writes nothing ("checked", "forwarded", "raised")
PROCESS_STATEMENTS = [
    "Garage invoices are approved only by the ops approver.",
    "ASN-423 means the vehicle is under maintenance. Garage invoices are approved only by the ops approver.",
    "Payouts are processed every Monday.",
    "An invoice is approved only by the ops approver; send the WO number and the invoice PDF.",
    "I've checked the SOP: attach the garage invoice and send the WO number.",
    "Your request has been forwarded to the approver for the refund.",
    "Maintenance invoices are approved only by an ops approver. Send the registration number and the invoice PDF.",
    "Your deposit is refunded within 7 days of offboarding.",
    "Refunds are credited to the registered bank account in 5-7 working days.",
    "I've raised ticket PY-0142 for your payment issue.",
    "Vehicle is approved by the ops team within 24 hours and then shows Active.",
    "Vehicle approve ho gaya to status Active dikhega.",
    "Payment ho gaya hoga to app mein dikhega.",
]


@pytest.mark.parametrize("text", PROCESS_STATEMENTS)
def test_process_statement_is_not_a_claim(text):
    from app.contracts.schemas import SOPHit
    from app.policy.reply_guard import find_action_claim

    assert find_action_claim(text) is None
    hit = SOPHit(chunk_id="SOP-X#1", sop_id="SOP-X", title="x", section="1", dense=0.8, sparse=0.1, rerank=0.9, rank=0,
                 text=text)
    r = ReplyGuard(StubSIE(("Safe", "Safety: Safe"))).check(text, language=Lang.en, ev=ev(), action=Action.reply_sop,
                                                             cited=[hit], trace_id="t", allowed_ids={"PY-0142"})
    assert r.grounding_ok, r.detail


@pytest.mark.parametrize("text", ["We have not approved the refund yet.", "We haven't released the payment.",
                                  "Refund approve nahi kiya gaya hai.",
                                  # habitual / ongoing passive: a rule or a status, not a completed act
                                  "Refund 7 din mein de diya jata hai.", "Refund process kiya jata hai 7 din mein.",
                                  "रिफंड 7 दिन में किया जाता है।"])
def test_negated_act_is_not_a_claim(text):
    from app.policy.reply_guard import find_action_claim

    assert find_action_claim(text) is None


@pytest.mark.parametrize("text", [
    "Your payout has been adjusted for DP20931.", "Aapka payout update kar diya gaya hai.",
    "The deposit refund was completed yesterday.", "Maine DP20931 ka refund kar diya hai to app check kar lo.",
    "Aapka refund kiya ja chuka hai.",
    # the general rule sits in another clause; the first clause still says this incident's refund is approved
    "Your refund for DP20931 is approved, refunds are usually credited within 5 days.",
])
def test_claims_are_still_caught_after_the_process_statement_fix(text):
    from app.policy.reply_guard import find_action_claim

    assert find_action_claim(text)


# review 2, F4: a completed claim stays a claim when a time word follows it ("was processed after verification"), and a
# bare participle naming this incident ("Refund approved for DP20931.", "Rs 5000 credited to your account.") is a claim too
CLAIMS_2 = [
    "Refund processed for DP20931, Rs 5000.",
    "Your refund of Rs 5000 was processed after verification.",
    "Your deposit refund for DP20931 was processed after offboarding.",
    "Rs 5000 credited to your account.",
    "Your refund has been processed before the deadline.",
    "Your penalty of Rs 500 has been waived when we checked the records.",
    "WO-311 approved, Rs 18,500 released.",
    "Aapka refund jab maine check kiya tab approve kar diya.",
    "Refund approved for DP20931.",
    "Your deposit refund is complete.",
    "Payment of Rs 5000 has been released to DP20931 once the approver signed off.",
]


@pytest.mark.parametrize("text", CLAIMS_2)
def test_claim_with_a_time_word_or_a_bare_participle_fails(text):
    from app.policy.reply_guard import find_action_claim

    assert find_action_claim(text), text
    e, hit = _claim_ev()
    e = make_ev(masked_text=f"{e.masked_text} {text}", entities=e.entities)  # its numbers are evidence: only the claim fails
    lang = Lang.hi_latn if text.startswith("Aapka") else Lang.en
    r = ReplyGuard(StubSIE(("Safe", "Safety: Safe"))).check(text, language=lang, ev=e, action=Action.reply_sop, cited=[hit],
                                                             trace_id="t")
    assert not r.passed and not r.grounding_ok and "action claim" in r.detail, r.detail


# ... while a time word that opens the clause of the act still makes it a condition, and a present-tense rule with a time
# word is still a rule
@pytest.mark.parametrize("text", [
    "Once the refund is approved, it reaches the bank in a few days.",
    "The vehicle becomes available after the invoice has been approved.",
    "If the payment was released, it shows in the app.",
    "After your refund has been processed, you get an SMS.",
    "Your refund is processed after offboarding.",
    "Jab refund approve ho jaata hai, tab paisa 5 din mein aata hai.",
    "Agar aapka refund approve kar diya gaya hai to app mein dikhega.",
    "Refunds approved by the ops approver are paid every Monday.",
    "Invoice approved hone ke baad hi gaadi assign hoti hai.",
    "MH12QW4471 can be assigned after WO-311 has been approved.",
    "Check whether the refund for DP20931 was processed in the app.",
    "Rs 500 penalty waived only by ops lead.",
    "Refund approved nahi hua, approver dekh rahe hain.",
    "Your refund request has been raised with the payments pod.",
])
def test_conditional_or_rule_is_still_not_a_claim(text):
    from app.policy.reply_guard import find_action_claim

    assert find_action_claim(text) is None


# ---- SOP source line ('Source: SOP-ASN-03 §2' / 'स्रोत: ...'): accepted by grounding and ID-echo when it names a cited SOP ----
def _asn_hit():
    from app.contracts.schemas import SOPHit

    return SOPHit(chunk_id="SOP-ASN-03#2", sop_id="SOP-ASN-03", title="Why assignment is blocked", section="2", dense=0.8,
                  sparse=0.1, rerank=0.9, rank=0,
                  text='ASN-423 "Vehicle under maintenance" is expected while the vehicle has an open work order.')


@pytest.mark.parametrize("text,lang", [
    ("ASN-423 is expected while the vehicle has an open work order.\nSource: SOP-ASN-03 §2", Lang.en),
    ("ASN-423 ka matlab open work order hai, ye bug nahi hai.\nSource: SOP-ASN-03 §2", Lang.hi_latn),
    ("ASN-423 का मतलब है गाड़ी पर खुला वर्क ऑर्डर है, यह बग नहीं है।\nस्रोत: SOP-ASN-03 §2", Lang.hi_deva),
])
def test_source_line_passes_in_every_reply_language(text, lang):
    r = ReplyGuard(StubSIE(("Safe", "Safety: Safe"))).check(text, language=lang, ev=ev(), action=Action.reply_sop,
                                                             cited=[_asn_hit()], trace_id="t")
    assert r.passed, r.detail


def test_source_line_naming_an_sop_that_was_not_cited_fails():
    r = ReplyGuard(StubSIE(("Safe", "Safety: Safe"))).check(
        "ASN-423 is expected while the vehicle has an open work order.\nSource: SOP-PAY-09 §4", language=Lang.en, ev=ev(),
        action=Action.reply_sop, cited=[_asn_hit()], trace_id="t")
    assert not r.passed and not r.grounding_ok
