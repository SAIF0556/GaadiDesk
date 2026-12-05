"""Tiny agent for trying the simulator without GaadiDesk.

    uvicorn echo_agent:app --port 8000      (from this folder)
    python -m whatsapp_sim                  (another terminal; open http://localhost:8090)

It verifies the HMAC, prints each message and replies "echo: <text>" through the simulator's Graph API.
"""
import hashlib
import hmac
import json
import os

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import PlainTextResponse

SECRET = os.environ.get("APP_SECRET", "sim-app-secret")
GRAPH = os.environ.get("GRAPH_BASE_URL", "http://localhost:8090")
TOKEN = os.environ.get("SIM_ACCESS_TOKEN", "sim-token")
app = FastAPI()


@app.get("/webhooks/whatsapp")
def verify(request: Request):
    q = request.query_params
    if q.get("hub.verify_token") == os.environ.get("VERIFY_TOKEN", "gaadidesk-verify"):
        return PlainTextResponse(q.get("hub.challenge", ""))
    raise HTTPException(403)


@app.post("/webhooks/whatsapp")
async def hook(request: Request):
    raw = await request.body()
    want = "sha256=" + hmac.new(SECRET.encode(), raw, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(want, request.headers.get("x-hub-signature-256", "")):
        raise HTTPException(401, "bad signature")
    value = json.loads(raw)["entry"][0]["changes"][0]["value"]
    for m in value.get("messages", []):
        text = (m.get("text") or {}).get("body") or f"<{m['type']}>"
        print("got", m["id"], text)
        async with httpx.AsyncClient() as c:
            await c.post(f"{GRAPH}/v26.0/{value['metadata']['phone_number_id']}/messages",
                         headers={"Authorization": f"Bearer {TOKEN}"},
                         json={"messaging_product": "whatsapp", "recipient_type": "group", "to": m.get("group_id"),
                               "type": "text", "text": {"body": f"echo: {text}"}, "context": {"message_id": m["id"]}})
    return {}
