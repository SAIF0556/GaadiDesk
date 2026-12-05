import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.channels.signature import sign
from app.channels.webhook import make_webhook_router
from app.channels.whatsapp_cloud import WhatsAppCloudAdapter
from app.settings import Settings

from .payloads import RAVI, envelope, msg, raw

S = Settings(wa_app_secret="shh", wa_verify_token="vt", _env_file=None)


class StubService:
    def __init__(self, fail=False):
        self.events, self.dead, self.fail = [], [], fail

    def ingest(self, events):
        if self.fail:
            raise RuntimeError("db down")
        self.events += events
        return ["I-1"]

    def dead_letter(self, raw_body, error):
        self.dead.append(error)


def client(service, on_ingested=None):
    a = WhatsAppCloudAdapter(S, http=httpx.Client(), approvers=[])
    app = FastAPI()
    app.include_router(make_webhook_router(a, service, on_ingested=on_ingested))
    return TestClient(app)


def post(c, body, sig=None):
    return c.post("/webhooks/whatsapp", content=body, headers={"X-Hub-Signature-256": sig or sign("shh", body)})


def test_get_handshake():
    c = client(StubService())
    r = c.get("/webhooks/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "vt", "hub.challenge": "777"})
    assert r.status_code == 200 and r.text == "777"
    assert c.get("/webhooks/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "no", "hub.challenge": "1"}).status_code == 403


def test_valid_post_ingests_and_wakes():
    svc, woken = StubService(), []
    c = client(svc, on_ingested=woken.append)
    body = raw(envelope([msg("w1", "text", {"body": "hi"})], contacts=[RAVI]))
    r = post(c, body)
    assert r.status_code == 200 and r.json() == {}
    assert [e.wamid for e in svc.events] == ["w1"] and woken == [["I-1"]]


def test_bad_signature_is_401_and_ingests_nothing():
    svc = StubService()
    body = raw(envelope([msg("w1", "text", {"body": "hi"})]))
    assert post(client(svc), body, sig="sha256=00").status_code == 401
    assert client(svc).post("/webhooks/whatsapp", content=body).status_code == 401
    assert svc.events == []


def test_unparseable_body_is_200_and_dead_lettered():
    svc = StubService()
    r = post(client(svc), b"not json")
    assert r.status_code == 200 and svc.dead and svc.dead[0].startswith("parse")


def test_ingest_failure_is_dead_lettered_not_raised():
    svc = StubService(fail=True)
    body = raw(envelope([msg("w1", "text", {"body": "hi"})]))
    assert post(client(svc), body).status_code == 200
    assert svc.dead and svc.dead[0].startswith("ingest")


def test_statuses_only_payload_still_200():
    svc = StubService()
    body = raw(envelope(statuses=[{"id": "o1", "status": "read"}]))
    assert post(client(svc), body).status_code == 200
