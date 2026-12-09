"""/media serves raw sender uploads (licence or Aadhaar photos, invoices), so it needs the same ops token as approve/reject.

The public default token from app/settings.py and an empty OPS_TOKEN must never open it. The app is built in-process with
FakeSIE and temp state, with no worker and no network, like test_approvals_auth.py."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.settings import Settings

from .test_approvals_auth import FakeAdapter, FakePortal, FakeTicketing

TOKEN = "test-ops-token-9c1e"
DEFAULT = Settings.model_fields["ops_token"].default


def _client(tmp_path, ops_token: str) -> TestClient:
    s = Settings(sie_fake=True, sie_api_key="", anthropic_api_key="", ops_token=ops_token, db_path=str(tmp_path / "t.db"),
                 media_dir=str(tmp_path / "media"), trace_dir=str(tmp_path / "traces"), index_dir=str(tmp_path / "index"),
                 graph_base_url="http://127.0.0.1:9", portal_base_url="http://127.0.0.1:9/portal",
                 ticketing_base_url="http://127.0.0.1:9/ticketing")
    app = create_app(s, portal=FakePortal(), ticketing=FakeTicketing(), adapter=FakeAdapter(), start_worker=False)
    blob = tmp_path / "dl.png"
    blob.write_bytes(b"\x89PNG fake licence photo")
    app.state.db.execute("INSERT INTO media_assets (asset_id, mime_type, local_path) VALUES (?, ?, ?)",
                         ("A-media1", "image/png", str(blob)))
    return TestClient(app)


def test_default_token_does_not_open_media(tmp_path):
    client = _client(tmp_path, DEFAULT)
    assert DEFAULT  # the repo ships a non-empty public default; it must not work as a secret
    r = client.get("/media/A-media1", headers={"X-Ops-Token": DEFAULT})
    assert r.status_code == 401 and r.json() == {"error": "ops token required"}


def test_empty_token_does_not_open_media(tmp_path):
    client = _client(tmp_path, "")
    for headers in ({}, {"X-Ops-Token": ""}):
        assert client.get("/media/A-media1", headers=headers).status_code == 401


@pytest.mark.parametrize("headers", [{}, {"X-Ops-Token": "wrong"}, {"X-Ops-Token": ""}, {"X-Ops-Token": TOKEN + "x"}],
                         ids=["no-token", "wrong-token", "empty-token", "token-prefix"])
def test_media_needs_the_configured_token(tmp_path, headers):
    client = _client(tmp_path, TOKEN)
    assert client.get("/media/A-media1", headers=headers).status_code == 401


def test_media_with_the_configured_token(tmp_path):
    client = _client(tmp_path, TOKEN)
    r = client.get("/media/A-media1", headers={"X-Ops-Token": TOKEN})
    assert r.status_code == 200 and r.content == b"\x89PNG fake licence photo"
    assert client.get("/media/A-unknown", headers={"X-Ops-Token": TOKEN}).status_code == 404
