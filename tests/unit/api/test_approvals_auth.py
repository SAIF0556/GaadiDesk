"""Ops-console approvals need the ops token (X-Ops-Token, the same secret /media checks); the approver must be listed.

The app is built in-process with FakeSIE, temp state, fake portal/ticketing/WhatsApp, no worker and no network."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.contracts.schemas import ProposedPortalAction
from app.main import create_app
from app.settings import Settings

TOKEN = "test-ops-token-7f3a"


class FakePortal:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def deactivate_driver(self, dp_id, idempotency_key):
        self.calls.append(("deactivate_driver", dp_id, idempotency_key))
        return {"ok": True}

    def error_codes(self):
        return []


class FakeTicketing:
    def pods(self):
        return []

    def list(self):
        return []


class FakeAdapter:
    def __init__(self) -> None:
        self.sent: list[str] = []

    def send_text(self, chat, text, *, reply_to=None, idempotency_key=""):
        self.sent.append(text)
        return f"wamid.fake{len(self.sent)}"

    def send_reaction(self, *a, **kw):
        return None


@pytest.fixture()
def env(tmp_path):
    s = Settings(sie_fake=True, sie_api_key="", anthropic_api_key="", ops_token=TOKEN, db_path=str(tmp_path / "t.db"),
                 media_dir=str(tmp_path / "media"), trace_dir=str(tmp_path / "traces"), index_dir=str(tmp_path / "index"),
                 graph_base_url="http://127.0.0.1:9", portal_base_url="http://127.0.0.1:9/portal",
                 ticketing_base_url="http://127.0.0.1:9/ticketing")
    portal = FakePortal()
    app = create_app(s, portal=portal, ticketing=FakeTicketing(), adapter=FakeAdapter(), start_worker=False)
    client = TestClient(app)  # no `with`: the lifespan (worker, KB load) never starts
    pa = app.state.approvals.hold("I-auth-1", ProposedPortalAction(type="deactivate_driver", target_id="DP10452"),
                                  "R11_PORTAL_WRITE_HOLD", "portal write held for an approver")
    return client, portal, pa.action_id


def _status(client: TestClient, action_id: str) -> str:
    return next(a["status"] for a in client.get("/api/approvals").json() if a["action_id"] == action_id)


BODY = {"approver_id": "ops_neha", "note": "ok", "reason": "no"}


@pytest.mark.parametrize("op", ["approve", "reject"])
@pytest.mark.parametrize("headers", [{}, {"X-Ops-Token": "wrong-token"}, {"X-Ops-Token": ""}, {"X-Ops-Token": TOKEN + "x"}],
                         ids=["no-token", "wrong-token", "empty-token", "token-prefix"])
def test_decision_without_the_ops_token_is_401_and_changes_nothing(env, op, headers):
    client, portal, aid = env
    r = client.post(f"/api/approvals/{aid}/{op}", json=BODY, headers=headers)
    assert r.status_code == 401
    assert r.json() == {"error": "ops token required"}
    assert _status(client, aid) == "PENDING" and portal.calls == []


def test_approve_with_the_ops_token_executes(env):
    client, portal, aid = env
    r = client.post(f"/api/approvals/{aid}/approve", json=BODY, headers={"X-Ops-Token": TOKEN})
    assert r.status_code == 200
    assert r.json()["status"] == "EXECUTED" and r.json()["decided_by"] == "ops_neha"
    assert portal.calls == [("deactivate_driver", "DP10452", r.json()["idempotency_key"])]


def test_reject_with_the_ops_token_rejects(env):
    client, portal, aid = env
    r = client.post(f"/api/approvals/{aid}/reject", json=BODY, headers={"X-Ops-Token": TOKEN})
    assert r.status_code == 200
    assert r.json()["status"] == "REJECTED" and portal.calls == []


@pytest.mark.parametrize("op", ["approve", "reject"])
def test_the_token_does_not_make_anyone_an_approver(env, op):
    client, portal, aid = env
    r = client.post(f"/api/approvals/{aid}/{op}", json={"approver_id": "random_agent"}, headers={"X-Ops-Token": TOKEN})
    assert r.status_code == 403
    assert _status(client, aid) == "PENDING" and portal.calls == []


def test_unknown_action_with_the_token_is_404_and_without_it_401(env):
    client, _portal, _aid = env
    assert client.post("/api/approvals/act_missing/approve", json=BODY).status_code == 401
    assert client.post("/api/approvals/act_missing/approve", json=BODY, headers={"X-Ops-Token": TOKEN}).status_code == 404


def _held(tmp_path, **settings_kw) -> tuple[TestClient, FakePortal, str]:
    """App on temp state, no .env file, with one held portal write. settings_kw override (e.g. ops_token)."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    s = Settings(_env_file=None, sie_fake=True, sie_api_key="", db_path=str(tmp_path / "t.db"), media_dir=str(tmp_path / "m"),
                 trace_dir=str(tmp_path / "tr"), index_dir=str(tmp_path / "ix"), graph_base_url="http://127.0.0.1:9",
                 **settings_kw)
    portal = FakePortal()
    app = create_app(s, portal=portal, ticketing=FakeTicketing(), adapter=FakeAdapter(), start_worker=False)
    aid = app.state.approvals.hold("I-auth-2", ProposedPortalAction(type="deactivate_driver", target_id="DP10452"),
                                   "R11_PORTAL_WRITE_HOLD", "held").action_id
    return TestClient(app), portal, aid


def test_unset_ops_token_fails_closed(tmp_path):
    client, portal, aid = _held(tmp_path, ops_token="")
    for headers in ({}, {"X-Ops-Token": ""}):
        assert client.post(f"/api/approvals/{aid}/approve", json=BODY, headers=headers).status_code == 401
    assert portal.calls == []


PUBLIC_DEFAULT = Settings.model_fields["ops_token"].default  # in app/settings.py: anyone who reads the repo knows it


@pytest.mark.parametrize("op", ["approve", "reject"])
def test_the_public_default_ops_token_is_refused(tmp_path, monkeypatch, op):
    """No OPS_TOKEN in the environment or .env: the default from app/settings.py is no secret, so it is refused like an
    unset token (`make dev` with the stock .env must not let anyone who can reach :8000 approve as an ops lead)."""
    monkeypatch.delenv("OPS_TOKEN", raising=False)
    client, portal, aid = _held(tmp_path)
    for headers in ({"X-Ops-Token": PUBLIC_DEFAULT}, {}):
        r = client.post(f"/api/approvals/{aid}/{op}", json=BODY, headers=headers)
        assert r.status_code == 401 and r.json() == {"error": "ops token required"}
    assert _status(client, aid) == "PENDING" and portal.calls == []


def test_the_public_default_is_refused_even_when_set_explicitly(tmp_path):
    client, portal, aid = _held(tmp_path, ops_token=PUBLIC_DEFAULT)
    assert client.post(f"/api/approvals/{aid}/approve", json=BODY, headers={"X-Ops-Token": PUBLIC_DEFAULT}).status_code == 401
    assert portal.calls == []


def test_a_startup_warning_names_the_missing_ops_token(tmp_path, monkeypatch, caplog):
    monkeypatch.delenv("OPS_TOKEN", raising=False)
    with caplog.at_level("WARNING", logger="gaadidesk.main"):
        _held(tmp_path / "a")
    assert any("OPS_TOKEN" in r.getMessage() for r in caplog.records if r.name == "gaadidesk.main")
    caplog.clear()
    with caplog.at_level("WARNING", logger="gaadidesk.main"):
        _held(tmp_path / "b", ops_token=TOKEN)
    assert not any("OPS_TOKEN" in r.getMessage() for r in caplog.records if r.name == "gaadidesk.main")
