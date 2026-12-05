import json

import httpx
import pytest

from app.channels.base import InvalidSignature
from app.channels.signature import sign
from app.channels.whatsapp_cloud import SendError, WhatsAppCloudAdapter
from app.contracts.schemas import ChatRef
from app.settings import Settings

from .payloads import GROUP, RAVI, envelope, msg, raw

S = Settings(graph_base_url="http://graph.test", wa_access_token="tok", wa_app_secret="shh", wa_verify_token="vt",
             default_phone_number_id="PID1", _env_file=None)
CHAT = ChatRef(chat_id=GROUP, chat_type="group", phone_number_id="PID1")


def adapter(handler, **kw):
    return WhatsAppCloudAdapter(S, http=httpx.Client(transport=httpx.MockTransport(handler)), approvers=[], retry_sleep=0, **kw)


def ok(request):
    return httpx.Response(200, json={"messaging_product": "whatsapp", "messages": [{"id": "wamid.OUT.1"}]})


def test_verify_challenge():
    a = adapter(ok)
    assert a.verify_challenge({"hub.mode": "subscribe", "hub.verify_token": "vt", "hub.challenge": "42"}) == "42"
    assert a.verify_challenge({"hub.mode": "subscribe", "hub.verify_token": "bad", "hub.challenge": "42"}) is None
    assert a.verify_challenge({}) is None


def test_parse_webhook_checks_signature():
    a = adapter(ok)
    body = raw(envelope([msg("w1", "text", {"body": "hi"})], contacts=[RAVI]))
    (ev,) = a.parse_webhook(body, {"X-Hub-Signature-256": sign("shh", body)})
    assert ev.wamid == "w1" and ev.provider == "meta_cloud"
    with pytest.raises(InvalidSignature):
        a.parse_webhook(body, {"x-hub-signature-256": sign("wrong", body)})
    with pytest.raises(InvalidSignature):
        a.parse_webhook(body, {})


def test_send_text_group_with_quote():
    seen = {}

    def h(request):
        seen["url"], seen["auth"], seen["body"] = str(request.url), request.headers["authorization"], json.loads(request.content)
        seen["idem"] = request.headers.get("idempotency-key")
        return ok(request)

    wamid = adapter(h).send_text(CHAT, "नमस्ते", reply_to="wamid.IN.1", idempotency_key="k1")
    assert wamid == "wamid.OUT.1"
    assert seen["url"] == "http://graph.test/v26.0/PID1/messages" and seen["auth"] == "Bearer tok" and seen["idem"] == "k1"
    assert seen["body"]["recipient_type"] == "group" and seen["body"]["to"] == GROUP
    assert seen["body"]["context"] == {"message_id": "wamid.IN.1"} and seen["body"]["text"]["body"] == "नमस्ते"


def test_send_text_direct_has_no_context():
    seen = {}

    def h(request):
        seen["body"] = json.loads(request.content)
        return ok(request)

    adapter(h).send_text(ChatRef(chat_id="9198", chat_type="direct", phone_number_id="PID1"), "hi", reply_to=None, idempotency_key="k")
    assert seen["body"]["recipient_type"] == "individual" and "context" not in seen["body"]


def test_retries_on_5xx_then_succeeds():
    calls = []

    def h(request):
        calls.append(1)
        return httpx.Response(503) if len(calls) < 3 else ok(request)

    assert adapter(h).send_text(CHAT, "x", reply_to=None, idempotency_key="k") == "wamid.OUT.1"
    assert len(calls) == 3


def test_gives_up_after_retries_and_4xx_is_immediate():
    calls = []

    def h500(request):
        calls.append(1)
        return httpx.Response(500)

    with pytest.raises(SendError):
        adapter(h500).send_text(CHAT, "x", reply_to=None, idempotency_key="k")
    assert len(calls) == 3
    calls.clear()

    def h400(request):
        calls.append(1)
        return httpx.Response(400, json={"error": {"message": "bad"}})

    with pytest.raises(SendError):
        adapter(h400).send_text(CHAT, "x", reply_to=None, idempotency_key="k")
    assert len(calls) == 1


def test_transport_error_retried():
    calls = []

    def h(request):
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ConnectError("boom")
        return ok(request)

    assert adapter(h).send_text(CHAT, "x", reply_to=None, idempotency_key="k")


def test_reaction_media_and_mark_read_bodies():
    bodies = []

    def h(request):
        bodies.append(json.loads(request.content))
        return ok(request)

    a = adapter(h)
    a.send_reaction(CHAT, "w1", "\U0001F44D")
    a.send_media(CHAT, "document", media_id="M9", caption="c", filename="a.pdf")
    a.mark_read("w1")
    assert bodies[0]["reaction"] == {"message_id": "w1", "emoji": "\U0001F44D"}
    assert bodies[1]["document"] == {"id": "M9", "caption": "c", "filename": "a.pdf"}
    assert bodies[2]["status"] == "read" and bodies[2]["message_id"] == "w1"


def test_download_two_step_and_inline():
    log = []

    def h(request):
        log.append((request.method, str(request.url), request.headers.get("authorization")))
        if request.url.path == "/v26.0/M1":
            return httpx.Response(200, json={"url": "http://graph.test/media/M1", "mime_type": "image/png"})
        if request.url.path == "/media/M1":
            return httpx.Response(200, content=b"PNGDATA", headers={"content-type": "image/png"})
        return httpx.Response(404)

    a = adapter(h)
    assert a.download_media("M1") == (b"PNGDATA", "image/png")
    assert [x[1] for x in log] == ["http://graph.test/v26.0/M1", "http://graph.test/media/M1"]
    assert all(x[2] == "Bearer tok" for x in log)
    log.clear()
    assert a.download_media("M1", "http://graph.test/media/M1")[0] == b"PNGDATA"
    assert len(log) == 1
    with pytest.raises(httpx.HTTPStatusError):
        a.download_media("NOPE")
