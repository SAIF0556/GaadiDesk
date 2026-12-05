"""whatsapp_sim: a stand-in WhatsApp Cloud API simulator (GaadiDesk's own; the original is not on this machine).

It plays both sides of the Cloud API:
- sends Cloud-API-shaped webhooks, signed with X-Hub-Signature-256 = sha256=HMAC(APP_SECRET, raw body), to AGENT_WEBHOOK_URL;
- serves the mock Graph API the agent replies through: POST /v26.0/{phone_number_id}/messages, POST .../media,
  GET /v26.0/{media_id}, GET /media/{media_id}, all behind `Authorization: Bearer SIM_ACCESS_TOKEN`;
- emits sent -> delivered -> read status webhooks after every bot message;
- replays scenario files (see docs/interfaces.md), with step mode and compressed delays;
- chaos toggles: duplicate, out_of_order, delayed delivery.
In-memory state only (a restart clears the chat).
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import mimetypes
import os
import re
import time
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, Response

STATIC = Path(__file__).with_name("static")
DEFAULT_PERSONAS = {
    "ravi": {"name": "Ravi (Pune field)", "phone": "919800000011", "bsuid": "IN.RAVI0001", "role": "field_agent"},
    "sunita": {"name": "Sunita (Delhi onboarding)", "phone": "919800000012", "bsuid": "IN.SUNITA01", "role": "field_agent"},
    "imran": {"name": "Imran (Bengaluru hub)", "phone": "919800000013", "bsuid": "IN.IMRAN001", "role": "field_agent"},
    "neha": {"name": "Neha (Ops lead)", "phone": "919800000001", "bsuid": "IN.NEHA0001", "role": "approver"},
}
VER = re.compile(r"^v\d+(\.\d+)?$")


def sign(secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def guess_mime(name: str) -> str:
    ext = Path(name).suffix.lower()
    return {".ogg": "audio/ogg", ".opus": "audio/ogg", ".wav": "audio/wav", ".mp3": "audio/mpeg", ".m4a": "audio/mp4",
            ".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
            ".webp": "image/webp"}.get(ext) or mimetypes.guess_type(name)[0] or "application/octet-stream"


class Sim:
    def __init__(self, *, webhook_url: str, app_secret: str, access_token: str, verify_token: str, phone_number_id: str,
                 public_url: str = "", agent_client: httpx.AsyncClient | None = None, status_delay_s: float = 0.3,
                 inline_media_url: bool = False, display_phone: str = "15550000000"):
        self.webhook_url, self.app_secret, self.access_token = webhook_url, app_secret, access_token
        self.verify_token, self.pid, self.public_url = verify_token, phone_number_id, public_url.rstrip("/")
        self.client = agent_client
        self.status_delay_s, self.inline_media_url, self.display_phone = status_delay_s, inline_media_url, display_phone
        self.chat = {"id": "120363000000000001@g.us", "name": "Fleet Portal Support"}
        self.personas: dict[str, dict] = dict(DEFAULT_PERSONAS)
        self.messages: list[dict] = []
        self.media: dict[str, dict] = {}
        self.chaos = {"duplicate": False, "out_of_order": False, "delay_s": 0.0}
        self.held: list[bytes] = []
        self.inspector: dict[str, Any] = {"last_webhook": None, "last_graph": None}
        self.scenario: dict | None = None
        self.scenario_dir = Path(".")
        self.run = {"running": False, "index": 0, "total": 0, "error": None, "ids": {}}
        self.task: asyncio.Task | None = None
        self.tasks: set[asyncio.Task] = set()
        self._n = 0

    # ---------------------------------------------------------------- helpers
    def next_id(self, prefix: str) -> str:
        self._n += 1
        return f"{prefix}{self._n:04d}"

    def spawn(self, coro) -> asyncio.Task:
        t = asyncio.create_task(coro)
        self.tasks.add(t)
        t.add_done_callback(self.tasks.discard)
        return t

    async def idle(self, timeout: float = 5.0) -> None:
        """Wait for in-flight delivery tasks (used by tests)."""
        end = time.time() + timeout
        while self.tasks and time.time() < end:
            await asyncio.sleep(0.01)

    def bot_messages(self) -> list[dict]:
        return [m for m in self.messages if m["from"] == "bot"]

    def find(self, wamid: str | None) -> dict | None:
        return next((m for m in self.messages if m["wamid"] == wamid), None)

    def media_info(self, media_id: str) -> dict | None:
        return self.media.get(media_id)

    def put_media(self, data: bytes, mime: str, filename: str) -> str:
        mid = self.next_id("MEDIA")
        self.media[mid] = {"bytes": data, "mime": mime, "filename": filename, "sha256": hashlib.sha256(data).hexdigest()}
        return mid

    # ---------------------------------------------------------------- webhooks
    def _envelope(self, value: dict) -> dict:
        value = {"messaging_product": "whatsapp",
                 "metadata": {"display_phone_number": self.display_phone, "phone_number_id": self.pid}, **value}
        return {"object": "whatsapp_business_account", "entry": [{"id": "WABA0001", "changes": [{"field": "messages", "value": value}]}]}

    def message_payload(self, rec: dict) -> dict:
        p = self.personas[rec["from"]]
        m: dict[str, Any] = {"from": p["phone"], "from_user_id": p["bsuid"], "id": rec["wamid"], "timestamp": str(rec["ts"]),
                             "type": rec["type"], "group_id": self.chat["id"]}
        if rec.get("reply_to"):
            m["context"] = {"id": rec["reply_to"]}
        t = rec["type"]
        if t == "text":
            m["text"] = {"body": rec["text"]}
        elif t in ("image", "document", "audio"):
            info = self.media[rec["media_id"]]
            body: dict[str, Any] = {"id": rec["media_id"], "mime_type": info["mime"], "sha256": info["sha256"]}
            if rec.get("caption"):
                body["caption"] = rec["caption"]
            if t == "document":
                body["filename"] = info["filename"]
            if t == "audio":
                body["voice"] = True
            if self.inline_media_url:
                body["url"] = f"{self.public_url}/media/{rec['media_id']}"
            m[t] = body
        elif t == "reaction":
            m["reaction"] = {"message_id": rec["target"], "emoji": rec["emoji"]}
        elif t == "edit":
            m["edit"] = {"original_message_id": rec["target"], "message": {"type": "text", "text": {"body": rec["text"]}}}
        return self._envelope({"contacts": [{"profile": {"name": p["name"]}, "wa_id": p["phone"], "user_id": p["bsuid"]}],
                               "messages": [m]})

    async def post_webhook(self, body: bytes) -> int | None:
        headers = {"Content-Type": "application/json", "X-Hub-Signature-256": sign(self.app_secret, body)}
        info: dict[str, Any] = {"time": time.time(), "url": self.webhook_url, "headers": headers, "body": json.loads(body)}
        status = None
        try:
            client = self.client or httpx.AsyncClient(timeout=15)
            try:
                r = await client.post(self.webhook_url, content=body, headers=headers)
                status = r.status_code
            finally:
                if self.client is None:
                    await client.aclose()
        except Exception as exc:  # the agent being down is a normal demo hiccup
            info["error"] = repr(exc)
        info["status"] = status
        self.inspector["last_webhook"] = info
        return status

    async def deliver(self, payload: dict, *, chaos: bool = True) -> None:
        body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode()
        if not chaos:
            await self.post_webhook(body)
            return
        if self.chaos["delay_s"] > 0:
            self.spawn(self._delayed(body, self.chaos["delay_s"]))
            return
        await self._deliver_now(body)

    async def _delayed(self, body: bytes, delay: float) -> None:
        await asyncio.sleep(delay)
        await self._deliver_now(body)

    async def _deliver_now(self, body: bytes) -> None:
        if self.chaos["out_of_order"]:
            if not self.held:  # hold this one back; it goes out after the next message
                self.held.append(body)
                return
            await self.post_webhook(body)
            held, self.held = self.held, []
            for b in held:
                await self.post_webhook(b)
            return
        await self.post_webhook(body)
        if self.chaos["duplicate"]:
            await self.post_webhook(body)

    async def flush_held(self) -> int:
        held, self.held = self.held, []
        for b in held:
            await self.post_webhook(b)
        return len(held)

    # ---------------------------------------------------------------- user side
    async def user_send(self, persona: str, mtype: str, *, text: str | None = None, caption: str | None = None,
                        data: bytes | None = None, filename: str = "file", reply_to: str | None = None,
                        target: str | None = None, emoji: str | None = None, scenario_id: str | None = None,
                        expect: dict | None = None) -> dict:
        if persona not in self.personas:
            raise KeyError(f"unknown persona {persona}")
        p = self.personas[persona]
        rec: dict[str, Any] = {"seq": len(self.messages) + 1, "wamid": f"wamid.SIM.{self.next_id('m')}", "from": persona,
                               "name": p["name"], "type": mtype, "text": text, "caption": caption, "filename": filename,
                               "reply_to": reply_to, "ts": int(time.time()), "statuses": [], "scenario_id": scenario_id}
        if expect is not None:
            rec["expect"] = expect
        if mtype in ("image", "document", "audio"):
            if data is None:
                raise ValueError("media message needs a file")
            rec["media_id"] = self.put_media(data, guess_mime(filename), filename)
        if mtype in ("reaction", "edit"):
            rec["target"], rec["emoji"] = target, emoji
        self.messages.append(rec)
        await self.deliver(self.message_payload(rec))
        return rec

    # ---------------------------------------------------------------- bot side (statuses)
    async def status_sequence(self, rec: dict, recipient: str) -> None:
        for status in ("sent", "delivered", "read"):
            await asyncio.sleep(self.status_delay_s)
            rec["statuses"].append(status)
            await self.deliver(self._envelope({"statuses": [{"id": rec["wamid"], "status": status, "timestamp": str(int(time.time())),
                                                             "recipient_id": recipient}]}), chaos=False)

    # ---------------------------------------------------------------- scenarios
    def load_scenario(self, scenario: dict, base_dir: str | Path | None = None) -> dict:
        self.scenario = scenario
        self.scenario_dir = Path(base_dir or ".")
        self.personas = {**DEFAULT_PERSONAS, **(scenario.get("personas") or {})}
        self.chat = {**self.chat, **(scenario.get("chat") or {})}
        self.run = {"running": False, "index": 0, "total": len(scenario.get("messages", [])), "error": None, "ids": {}}
        return {"name": scenario.get("name"), "messages": self.run["total"]}

    def _resolve_ref(self, ref: str | None) -> str | None:
        if not ref:
            return None
        if ref.startswith("bot:"):
            bots = self.bot_messages()
            n = int(ref.split(":", 1)[1])
            return bots[n - 1]["wamid"] if 0 < n <= len(bots) else None
        return self.run["ids"].get(ref, ref)

    async def send_next(self, bot_wait_s: float = 90.0) -> dict | None:
        assert self.scenario
        msgs = self.scenario["messages"]
        i = self.run["index"]
        if i >= len(msgs):
            return None
        spec = msgs[i]
        ref = spec.get("reply_to")
        if ref and ref.startswith("bot:"):
            end = time.time() + bot_wait_s
            while self._resolve_ref(ref) is None and time.time() < end:
                await asyncio.sleep(0.1)
        self.run["index"] = i + 1
        reply_to = self._resolve_ref(ref)
        kind = spec.get("type", "text")
        data = None
        filename = "file"
        if spec.get("file"):
            path = (self.scenario_dir / spec["file"]).resolve()
            data, filename = path.read_bytes(), path.name
        if kind == "reaction":
            rec = await self.user_send(spec["from"], "reaction", target=reply_to, emoji=spec.get("emoji", "\U0001F44D"),
                                       scenario_id=spec.get("id"), expect=spec.get("expect"))
        else:
            rec = await self.user_send(spec["from"], kind, text=spec.get("text"), caption=spec.get("caption"), data=data,
                                       filename=filename, reply_to=reply_to, scenario_id=spec.get("id"), expect=spec.get("expect"))
        if spec.get("id"):
            self.run["ids"][spec["id"]] = rec["wamid"]
        return rec

    async def run_all(self, *, speed: float = 1.0, mode: str = "compressed", bot_wait_s: float = 90.0) -> None:
        assert self.scenario
        self.run.update(running=True, error=None)
        try:
            prev = 0.0
            msgs = self.scenario["messages"]
            while self.run["index"] < len(msgs):
                spec = msgs[self.run["index"]]
                at = float(spec.get("at", 0))
                if mode != "all" and speed > 0 and at > prev:
                    await asyncio.sleep((at - prev) / speed)
                prev = max(prev, at)
                await self.send_next(bot_wait_s)
        except Exception as exc:
            self.run["error"] = repr(exc)
        finally:
            self.run["running"] = False

    # ---------------------------------------------------------------- state for the UI
    def state(self) -> dict:
        return {"chat": self.chat, "personas": self.personas, "chaos": self.chaos, "held": len(self.held),
                "scenario": {"name": (self.scenario or {}).get("name"), **{k: v for k, v in self.run.items() if k != "ids"}},
                "webhook_url": self.webhook_url,
                "messages": [{k: v for k, v in m.items()} | ({"media": {"mime": self.media[m["media_id"]]["mime"]}} if m.get("media_id") else {})
                             for m in self.messages]}


def create_app(*, webhook_url: str | None = None, app_secret: str | None = None, access_token: str | None = None,
               verify_token: str | None = None, phone_number_id: str | None = None, public_url: str | None = None,
               agent_client: httpx.AsyncClient | None = None, status_delay_s: float | None = None,
               inline_media_url: bool | None = None) -> FastAPI:
    env = os.environ.get
    sim = Sim(webhook_url=webhook_url or env("AGENT_WEBHOOK_URL", "http://localhost:8000/webhooks/whatsapp"),
              app_secret=app_secret or env("APP_SECRET", "sim-app-secret"),
              access_token=access_token or env("SIM_ACCESS_TOKEN", "sim-token"),
              verify_token=verify_token or env("VERIFY_TOKEN", "gaadidesk-verify"),
              phone_number_id=phone_number_id or env("SIM_PHONE_NUMBER_ID", "SIM_PHONE_ID"),
              public_url=public_url if public_url is not None else env("SIM_PUBLIC_URL", ""), agent_client=agent_client,
              status_delay_s=status_delay_s if status_delay_s is not None else float(env("SIM_STATUS_DELAY_S", "0.3")),
              inline_media_url=inline_media_url if inline_media_url is not None else env("SIM_INLINE_MEDIA_URL", "0") == "1")
    app = FastAPI(title="whatsapp_sim")
    app.state.sim = sim

    def graph_auth(request: Request) -> JSONResponse | None:
        if request.headers.get("authorization") != f"Bearer {sim.access_token}":
            return JSONResponse({"error": {"message": "Invalid OAuth access token.", "type": "OAuthException", "code": 190}},
                                status_code=401)
        return None

    def log_graph(request: Request, body: Any, status: int) -> None:
        sim.inspector["last_graph"] = {"time": time.time(), "method": request.method, "path": request.url.path,
                                       "headers": {k: ("Bearer ***" if k == "authorization" else v) for k, v in request.headers.items()
                                                   if k in ("authorization", "content-type", "idempotency-key")},
                                       "body": body, "status": status}

    # ------------------------------------------------------------ UI + simulator API (registered first)
    @app.get("/", response_class=HTMLResponse)
    async def index():
        return HTMLResponse((STATIC / "index.html").read_text())

    @app.get("/api/state")
    async def api_state():
        return sim.state()

    @app.get("/api/inspector")
    async def api_inspector():
        return sim.inspector

    @app.get("/api/media/{media_id}")
    async def api_media(media_id: str):  # unauthenticated, for the chat UI only
        info = sim.media_info(media_id)
        if not info:
            return Response(status_code=404)
        return Response(info["bytes"], media_type=info["mime"])

    @app.post("/api/send")
    async def api_send(persona: str = Form(...), type: str = Form("text"), text: str = Form(""), caption: str = Form(""),
                       reply_to: str = Form(""), file: UploadFile | None = File(None)):
        data = await file.read() if file is not None and file.filename else None
        rec = await sim.user_send(persona, type, text=text or None, caption=caption or None, data=data,
                                  filename=(file.filename if file is not None and file.filename else "file"),
                                  reply_to=reply_to or None)
        return {"wamid": rec["wamid"], "seq": rec["seq"]}

    @app.post("/api/scenario/load")
    async def api_scenario_load(request: Request):
        body = await request.json()
        if body.get("path"):
            path = Path(body["path"]).expanduser().resolve()
            return sim.load_scenario(json.loads(path.read_text()), path.parent)
        return sim.load_scenario(body["scenario"], body.get("base_dir"))

    @app.post("/api/scenario/run")
    async def api_scenario_run(request: Request):
        body = await request.json() if (await request.body()) else {}
        if not sim.scenario:
            return JSONResponse({"error": "load a scenario first"}, status_code=400)
        if sim.run["running"]:
            return JSONResponse({"error": "already running"}, status_code=409)
        mode = body.get("mode", "compressed")
        sim.task = sim.spawn(sim.run_all(speed=float(body.get("speed", 5)), mode=mode, bot_wait_s=float(body.get("bot_wait_s", 90))))
        return {"started": True, "mode": mode}

    @app.post("/api/scenario/step")
    async def api_scenario_step():
        if not sim.scenario:
            return JSONResponse({"error": "load a scenario first"}, status_code=400)
        rec = await sim.send_next(bot_wait_s=5)
        return {"sent": rec["wamid"] if rec else None, "index": sim.run["index"], "total": sim.run["total"]}

    @app.post("/api/chaos")
    async def api_chaos(request: Request):
        body = await request.json()
        for k in ("duplicate", "out_of_order"):
            if k in body:
                sim.chaos[k] = bool(body[k])
        if "delay_s" in body:
            sim.chaos["delay_s"] = float(body["delay_s"])
        flushed = 0 if sim.chaos["out_of_order"] else await sim.flush_held()
        return {"chaos": sim.chaos, "flushed": flushed}

    @app.post("/api/chaos/flush")
    async def api_flush():
        return {"flushed": await sim.flush_held()}

    @app.get("/api/export.jsonl")
    async def api_export():
        lines = []
        for m in sim.messages:
            row = {k: v for k, v in m.items() if k != "media_id"}
            if m.get("media_id"):
                row["media"] = {"mime": sim.media[m["media_id"]]["mime"], "sha256": sim.media[m["media_id"]]["sha256"]}
            lines.append(json.dumps(row, ensure_ascii=False))
        return PlainTextResponse("\n".join(lines) + ("\n" if lines else ""), media_type="application/x-ndjson")

    @app.get("/webhooks/verify-test")
    async def verify_test():
        challenge = "sim-challenge-123"
        try:
            client = sim.client or httpx.AsyncClient(timeout=10)
            try:
                r = await client.get(sim.webhook_url, params={"hub.mode": "subscribe", "hub.verify_token": sim.verify_token,
                                                              "hub.challenge": challenge})
            finally:
                if sim.client is None:
                    await client.aclose()
        except Exception as exc:
            return JSONResponse({"ok": False, "error": repr(exc)}, status_code=502)
        return {"ok": r.status_code == 200 and r.text == challenge, "status": r.status_code, "body": r.text[:200]}

    @app.get("/media/{media_id}")
    async def get_media(media_id: str, request: Request):
        if (bad := graph_auth(request)):
            return bad
        info = sim.media_info(media_id)
        if not info:
            return JSONResponse({"error": {"message": "Unsupported get request.", "code": 100}}, status_code=404)
        return Response(info["bytes"], media_type=info["mime"])

    # ------------------------------------------------------------ mock Graph API
    @app.post("/{ver}/{pid}/messages")
    async def graph_messages(ver: str, pid: str, request: Request):
        if not VER.match(ver):
            return JSONResponse({"error": "not found"}, status_code=404)
        if (bad := graph_auth(request)):
            log_graph(request, None, 401)
            return bad
        body = await request.json()
        if body.get("status") == "read":
            log_graph(request, body, 200)
            return {"success": True}
        mtype = body.get("type", "text")
        to = body.get("to", sim.chat["id"])
        rec: dict[str, Any] = {"seq": len(sim.messages) + 1, "wamid": f"wamid.SIM.OUT.{sim.next_id('o')}", "from": "bot",
                               "name": "GaadiDesk", "type": mtype, "text": None, "caption": None, "filename": None,
                               "reply_to": (body.get("context") or {}).get("message_id"), "ts": int(time.time()), "statuses": [],
                               "to": to}
        if mtype == "text":
            rec["text"] = (body.get("text") or {}).get("body", "")
        elif mtype == "reaction":
            r = body.get("reaction") or {}
            target = sim.find(r.get("message_id"))
            if target is not None:
                target.setdefault("reactions", []).append({"emoji": r.get("emoji"), "by": "bot"})
            log_graph(request, body, 200)
            return {"messaging_product": "whatsapp", "contacts": [{"input": to, "wa_id": to}], "messages": [{"id": rec["wamid"]}]}
        elif mtype in ("image", "document", "audio"):
            obj = body.get(mtype) or {}
            rec["caption"], rec["filename"] = obj.get("caption"), obj.get("filename")
            if obj.get("id") and obj["id"] in sim.media:
                rec["media_id"] = obj["id"]
            else:
                rec["link"] = obj.get("link")
        else:
            log_graph(request, body, 400)
            return JSONResponse({"error": {"message": f"unsupported message type {mtype}", "code": 100}}, status_code=400)
        sim.messages.append(rec)
        log_graph(request, body, 200)
        sim.spawn(sim.status_sequence(rec, to))
        return {"messaging_product": "whatsapp", "contacts": [{"input": to, "wa_id": to}], "messages": [{"id": rec["wamid"]}]}

    @app.post("/{ver}/{pid}/media")
    async def graph_upload(ver: str, pid: str, request: Request, file: UploadFile = File(...),
                           messaging_product: str = Form("whatsapp"), type: str = Form("")):
        if not VER.match(ver):
            return JSONResponse({"error": "not found"}, status_code=404)
        if (bad := graph_auth(request)):
            return bad
        data = await file.read()
        mid = sim.put_media(data, type or file.content_type or guess_mime(file.filename or ""), file.filename or "upload")
        log_graph(request, {"upload": file.filename, "bytes": len(data), "id": mid}, 200)
        return {"id": mid}

    @app.get("/{ver}/{media_id}")
    async def graph_media_meta(ver: str, media_id: str, request: Request):
        if not VER.match(ver):
            return JSONResponse({"error": "not found"}, status_code=404)
        if (bad := graph_auth(request)):
            return bad
        info = sim.media_info(media_id)
        if not info:
            return JSONResponse({"error": {"message": "Unsupported get request. Object does not exist.", "code": 100}}, status_code=404)
        meta = {"messaging_product": "whatsapp", "url": f"{sim.public_url}/media/{media_id}", "mime_type": info["mime"],
                "sha256": info["sha256"], "file_size": len(info["bytes"]), "id": media_id}
        log_graph(request, {"media_meta": media_id}, 200)
        return meta

    return app


def app_from_env() -> FastAPI:
    return create_app()
