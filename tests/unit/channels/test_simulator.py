"""whatsapp_sim round trips, in-process (ASGITransport on both sides, no sockets)."""
import json

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse
from whatsapp_sim import create_app

from app.channels.signature import verify
from app.channels.webhook import make_webhook_router
from app.channels.whatsapp_cloud import WhatsAppCloudAdapter
from app.conversation import ConversationService
from app.db import Database
from app.settings import Settings

SECRET, TOKEN = "sim-app-secret", "sim-token"


def recorder():
    """A stand-in agent: records raw webhook bodies after checking the signature."""
    app = FastAPI()
    app.state.bodies, app.state.bad = [], 0

    @app.get("/webhooks/whatsapp")
    async def v(request: Request):
        q = request.query_params
        return PlainTextResponse(q["hub.challenge"]) if q.get("hub.verify_token") == "gaadidesk-verify" else PlainTextResponse("no", status_code=403)

    @app.post("/webhooks/whatsapp")
    async def p(request: Request):
        body = await request.body()
        if not verify(SECRET, body, request.headers.get("x-hub-signature-256")):
            app.state.bad += 1
            return PlainTextResponse("bad", status_code=401)
        app.state.bodies.append(json.loads(body))
        return {}

    return app


def make(agent_app, **kw):
    agent_client = httpx.AsyncClient(transport=httpx.ASGITransport(app=agent_app), base_url="http://agent")
    app = create_app(webhook_url="http://agent/webhooks/whatsapp", app_secret=SECRET, access_token=TOKEN, agent_client=agent_client,
                     public_url="http://sim", status_delay_s=0, **kw)
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://sim")
    return app.state.sim, client


AUTH = {"Authorization": f"Bearer {TOKEN}"}


def values(agent_app):
    return [b["entry"][0]["changes"][0]["value"] for b in agent_app.state.bodies]


async def test_text_webhook_is_signed_and_cloud_shaped():
    agent = recorder()
    sim, c = make(agent)
    r = await c.post("/api/send", data={"persona": "ravi", "type": "text", "text": "MH01EW6115 assign nahi ho rahi"})
    assert r.status_code == 200
    (v,) = values(agent)
    m = v["messages"][0]
    assert agent.state.bad == 0 and v["metadata"]["phone_number_id"] == "SIM_PHONE_ID"
    assert m["type"] == "text" and m["text"]["body"].startswith("MH01EW6115") and m["from_user_id"] == "IN.RAVI0001"
    assert m["group_id"].endswith("@g.us") and v["contacts"][0]["profile"]["name"].startswith("Ravi")
    assert (await c.get("/api/inspector")).json()["last_webhook"]["status"] == 200


async def test_graph_requires_bearer_and_emits_status_webhooks():
    agent = recorder()
    sim, c = make(agent)
    body = {"messaging_product": "whatsapp", "recipient_type": "group", "to": sim.chat["id"], "type": "text", "text": {"body": "ok"}}
    assert (await c.post("/v26.0/SIM_PHONE_ID/messages", json=body)).status_code == 401
    r = await c.post("/v26.0/SIM_PHONE_ID/messages", json=body, headers=AUTH)
    wamid = r.json()["messages"][0]["id"]
    await sim.idle()
    st = [s for v in values(agent) for s in v.get("statuses", [])]
    assert [s["status"] for s in st] == ["sent", "delivered", "read"] and all(s["id"] == wamid for s in st)
    assert sim.bot_messages()[0]["text"] == "ok"


async def test_media_round_trip_two_step_download():
    agent = recorder()
    sim, c = make(agent)
    await c.post("/api/send", data={"persona": "ravi", "type": "image", "caption": "ye dekho"},
                 files={"file": ("shot.png", b"\x89PNGDATA", "image/png")})
    img = values(agent)[0]["messages"][0]["image"]
    assert img["caption"] == "ye dekho" and img["mime_type"] == "image/png"
    assert (await c.get(f"/v26.0/{img['id']}")).status_code == 401
    meta = (await c.get(f"/v26.0/{img['id']}", headers=AUTH)).json()
    assert meta["url"] == f"http://sim/media/{img['id']}" and meta["sha256"] == img["sha256"]
    assert (await c.get(f"/media/{img['id']}")).status_code == 401
    got = await c.get(f"/media/{img['id']}", headers=AUTH)
    assert got.content == b"\x89PNGDATA"
    up = await c.post("/v26.0/SIM_PHONE_ID/media", headers=AUTH, files={"file": ("a.pdf", b"%PDF", "application/pdf")},
                      data={"messaging_product": "whatsapp"})
    assert up.json()["id"] in sim.media


async def test_voice_and_document_shapes():
    agent = recorder()
    sim, c = make(agent)
    await c.post("/api/send", data={"persona": "imran", "type": "audio"}, files={"file": ("v.ogg", b"OggS", "audio/ogg")})
    await c.post("/api/send", data={"persona": "imran", "type": "document"}, files={"file": ("inv.pdf", b"%PDF", "application/pdf")})
    a, d = (v["messages"][0] for v in values(agent))
    assert a["audio"]["voice"] is True and d["document"]["filename"] == "inv.pdf"


async def test_chaos_duplicate_and_out_of_order():
    agent = recorder()
    sim, c = make(agent)
    await c.post("/api/chaos", json={"duplicate": True})
    await c.post("/api/send", data={"persona": "ravi", "type": "text", "text": "a"})
    assert len(agent.state.bodies) == 2 and agent.state.bodies[0] == agent.state.bodies[1]
    agent.state.bodies.clear()
    await c.post("/api/chaos", json={"duplicate": False, "out_of_order": True})
    await c.post("/api/send", data={"persona": "ravi", "type": "text", "text": "first"})
    assert agent.state.bodies == []  # held back
    await c.post("/api/send", data={"persona": "ravi", "type": "text", "text": "second"})
    assert [v["messages"][0]["text"]["body"] for v in values(agent)] == ["second", "first"]


async def test_scenario_step_resolves_bot_reply_reference():
    agent = recorder()
    sim, c = make(agent)
    scenario = {"name": "t", "messages": [{"id": "m1", "at": 0, "from": "ravi", "type": "text", "text": "hello"},
                                          {"id": "m2", "at": 5, "from": "ravi", "type": "text", "text": "answer", "reply_to": "bot:1"},
                                          {"id": "m3", "at": 6, "from": "ravi", "type": "reaction", "emoji": "\U0001F44D",
                                           "reply_to": "m1"}]}
    await c.post("/api/scenario/load", json={"scenario": scenario})
    await c.post("/api/scenario/step")
    out = await c.post("/v26.0/SIM_PHONE_ID/messages", headers=AUTH,
                       json={"messaging_product": "whatsapp", "to": sim.chat["id"], "type": "text", "text": {"body": "kaunsa?"}})
    bot_wamid = out.json()["messages"][0]["id"]
    await c.post("/api/scenario/step")
    await c.post("/api/scenario/step")
    msgs = [v["messages"][0] for v in values(agent) if "messages" in v]
    assert msgs[1]["context"]["id"] == bot_wamid
    assert msgs[2]["type"] == "reaction" and msgs[2]["reaction"]["message_id"] == msgs[0]["id"]
    state = (await c.get("/api/state")).json()
    assert state["scenario"]["index"] == 3 and state["scenario"]["total"] == 3


async def test_scenario_run_all_and_export(tmp_path):
    agent = recorder()
    sim, c = make(agent)
    (tmp_path / "pic.png").write_bytes(b"PNG")
    path = tmp_path / "s.json"
    path.write_text(json.dumps({"name": "f", "messages": [{"id": "a", "at": 0, "from": "ravi", "type": "image", "file": "pic.png",
                                                           "caption": "x", "expect": {"kind": "bug"}},
                                                          {"id": "b", "at": 30, "from": "ravi", "type": "text", "text": "y"}]}))
    assert (await c.post("/api/scenario/load", json={"path": str(path)})).json()["messages"] == 2
    await c.post("/api/scenario/run", json={"mode": "all"})
    await sim.idle()
    assert len(agent.state.bodies) == 2
    lines = [json.loads(x) for x in (await c.get("/api/export.jsonl")).text.splitlines()]
    assert lines[0]["expect"] == {"kind": "bug"} and lines[0]["media"]["mime"] == "image/png"


async def test_verify_test_endpoint_and_agent_down():
    agent = recorder()
    sim, c = make(agent)
    assert (await c.get("/webhooks/verify-test")).json()["ok"] is True
    down = FastAPI()  # no webhook routes: the post fails with 404, sim must not crash
    sim2, c2 = make(down)
    r = await c2.post("/api/send", data={"persona": "ravi", "type": "text", "text": "x"})
    assert r.status_code == 200
    assert (await c2.get("/api/inspector")).json()["last_webhook"]["status"] == 404


async def test_ui_served():
    sim, c = make(recorder())
    r = await c.get("/")
    assert r.status_code == 200 and "whatsapp_sim" in r.text


async def test_end_to_end_with_real_router_and_service(tmp_path):
    s = Settings(wa_app_secret=SECRET, media_dir=str(tmp_path / "m"), _env_file=None)
    adapter = WhatsAppCloudAdapter(s, http=httpx.Client(), approvers=[])
    service = ConversationService(Database(str(tmp_path / "t.db")), adapter, s)
    agent = FastAPI()
    agent.include_router(make_webhook_router(adapter, service))
    sim, c = make(agent)
    await c.post("/api/send", data={"persona": "ravi", "type": "text", "text": "MH01EW6115 assign nahi ho rahi"})
    await c.post("/api/send", data={"persona": "ravi", "type": "text", "text": "dobara try kiya"})
    incs = service.list_incidents()
    assert len(incs) == 1 and len(incs[0]["message_ids"]) == 2 and incs[0]["status"] == "BUFFERING"
