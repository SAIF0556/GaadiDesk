import sys
import types

import pytest

from app.sie.client import SIEFatal, SIEUnavailable, TracedSIE


class _Err(Exception):
    def __init__(self, msg, status=None, headers=None):
        super().__init__(msg)
        self.status_code = status
        self.response = types.SimpleNamespace(status_code=status, headers=headers or {})


def _client(monkeypatch, script):
    """script: list of results/exceptions returned by successive extract() calls."""
    calls = []

    class FakeSDK:
        def __init__(self, **kw):
            pass

        def extract(self, model, items, **kw):
            calls.append(kw)
            r = script.pop(0)
            if isinstance(r, Exception):
                raise r
            return r

        def chat_completions(self, model, messages, **kw):
            r = script.pop(0)
            if isinstance(r, Exception):
                raise r
            return r

    monkeypatch.setitem(sys.modules, "sie_sdk", types.SimpleNamespace(SIEClient=FakeSDK))
    monkeypatch.setattr("app.sie.client.time.sleep", lambda s: sleeps.append(s))
    sleeps.clear()
    recs = []
    return TracedSIE(sink=recs.append, api_key="k", base_url="http://x", max_attempts=3), recs, calls


sleeps: list[float] = []


def test_retry_on_429_honours_retry_after(monkeypatch):
    ok = {"request": {"id": "r1", "credits_debited": 2.0, "served_by": "gpu"}, "entities": []}
    s, recs, calls = _client(monkeypatch, [_Err("rate", 429, {"Retry-After": "7"}), ok])
    out = s.extract("m", [{"text": "x"}], step="t", trace_id="i")
    assert out is ok and sleeps == [7.0]
    assert recs[0].attempts == 2 and recs[0].credits == 2.0 and recs[0].request_id == "r1" and recs[0].status == "ok"
    assert calls[0]["provision_timeout_s"] == 240
    assert s.snapshot()["m"]["calls"] == 1


def test_fatal_on_401(monkeypatch):
    s, recs, _ = _client(monkeypatch, [_Err("Unauthorized", 401)])
    with pytest.raises(SIEFatal):
        s.extract("m", [{"text": "x"}], step="t", trace_id="i")
    assert recs[0].status == "fatal" and not sleeps


def test_unavailable_after_retries(monkeypatch):
    s, recs, _ = _client(monkeypatch, [_Err("boom", 503)] * 3)
    with pytest.raises(SIEUnavailable):
        s.extract("m", [{"text": "x"}], step="t", trace_id="i")
    assert recs[0].attempts == 3 and recs[0].status == "error"


def test_conserved_billing_settlement_is_empty(monkeypatch):
    s, recs, _ = _client(monkeypatch, [_Err("gliner2: conserved billing settlement", 500)])
    assert s.extract("m", [{"text": "x"}], step="t", trace_id="i", empty_ok_on_500=True) is None
    assert recs[0].status == "empty"


def test_conserved_billing_settlement_without_flag_retries(monkeypatch):
    s, _, _ = _client(monkeypatch, [_Err("conserved billing settlement", 500)] * 3)
    with pytest.raises(SIEUnavailable):
        s.extract("m", [{"text": "x"}], step="t", trace_id="i")


def test_guard_verdicts(monkeypatch):
    safe = {"choices": [{"message": {"content": "Safety: Safe\nCategories: None"}}]}
    s, _, _ = _client(monkeypatch, [safe])
    assert s.guard_verdict("hello", trace_id="i")[0] == "Safe"
    s, _, _ = _client(monkeypatch, [{"choices": [{"message": {"content": "Safety: Controversial"}}]}])
    assert s.guard_verdict("x", trace_id="i")[0] == "Controversial"
    s, _, _ = _client(monkeypatch, [{"choices": [{"message": {"content": "gibberish"}}]}])
    assert s.guard_verdict("x", trace_id="i")[0] == "invalid_guard_verdict"
    s, _, _ = _client(monkeypatch, [{"choices": []}])
    assert s.guard_verdict("x", trace_id="i")[0] == "invalid_guard_verdict"
    s, _, _ = _client(monkeypatch, [_Err("down", 503)] * 3)
    assert s.guard_verdict("x", trace_id="i")[0] == "invalid_guard_verdict"
