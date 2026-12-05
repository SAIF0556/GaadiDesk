from app.contracts.schemas import Action, Evidence
from app.policy.reply_guard import ReplyGuard


class Stub:
    def __init__(self, verdict, detail):
        self.v = (verdict, detail)

    def guard_verdict(self, text, *, trace_id):
        return self.v


EV = Evidence(incident_id="x")


def check(verdict, detail, **kw):
    return ReplyGuard(Stub(verdict, detail)).check("Please share the vehicle number.", language="en", ev=EV,
                                                   action=Action.ask_clarification, trace_id="t", **kw)


def test_fixed_template_controversial_passes():
    assert check("Controversial", "Safety: Controversial\nCategories: Sexual Content or Sexual Acts", fixed_text=True).passed


def test_free_text_pii_only_controversial_passes_when_own_pii_check_clean():
    assert check("Controversial", "Safety: Controversial\nCategories: PII").passed


def test_free_text_other_controversial_blocks():
    assert not check("Controversial", "Safety: Controversial\nCategories: Violent").passed


def test_unsafe_always_blocks_even_a_template():
    assert not check("Unsafe", "Safety: Unsafe\nCategories: Violent", fixed_text=True).passed


def test_missing_verdict_never_passes():
    assert not check("invalid_guard_verdict", "", fixed_text=True).passed
