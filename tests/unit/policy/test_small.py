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
