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


def test_non_sop_actions_not_grounding_checked():
    assert check("Please send a screenshot of 3 steps.", action=Action.ask_clarification).grounding_ok
