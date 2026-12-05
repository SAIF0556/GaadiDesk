"""FastAPI router for /webhooks/whatsapp. Returns 200 fast after a valid signature; processing is async."""

from __future__ import annotations

import logging
from collections.abc import Callable

from fastapi import APIRouter, BackgroundTasks, Request
from fastapi.responses import JSONResponse, PlainTextResponse

from app.channels.base import ChannelAdapter, InvalidSignature

log = logging.getLogger("gaadidesk.webhook")


def make_webhook_router(adapter: ChannelAdapter, service, *, on_ingested: Callable[[list[str]], None] | None = None) -> APIRouter:
    """`service` is a ConversationService. `on_ingested(incident_ids)` runs after ingest (e.g. to wake the worker)."""
    router = APIRouter()

    @router.get("/webhooks/whatsapp")
    async def verify(request: Request):
        challenge = adapter.verify_challenge(dict(request.query_params))
        if challenge is None:
            return PlainTextResponse("forbidden", status_code=403)
        return PlainTextResponse(challenge)

    def _process(events: list, raw: bytes) -> None:
        try:
            ids = service.ingest(events)
            if on_ingested and ids:
                on_ingested(ids)
        except Exception as exc:  # never let a bad event take the worker down
            log.exception("ingest failed")
            service.dead_letter(raw, f"ingest: {exc!r}")

    @router.post("/webhooks/whatsapp")
    async def receive(request: Request, background: BackgroundTasks):
        raw = await request.body()
        try:
            events = adapter.parse_webhook(raw, request.headers)
        except InvalidSignature:
            log.warning("webhook rejected: invalid signature")
            return JSONResponse({"error": "invalid signature"}, status_code=401)
        except Exception as exc:  # parse error: 200 (a non-200 triggers Meta retries) plus dead-letter row
            service.dead_letter(raw, f"parse: {exc!r}")
            return JSONResponse({})
        if events:
            background.add_task(_process, events, raw)
        return JSONResponse({})

    return router
