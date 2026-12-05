"""WhatsAppCloudAdapter: serves both the local simulator and Meta's Cloud API (only GRAPH_BASE_URL and the
credentials change). Every Graph URL is f"{GRAPH_BASE_URL}/{GRAPH_API_VERSION}/{phone_number_id}/messages"."""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Literal
from collections.abc import Mapping
from zoneinfo import ZoneInfo

import httpx
import yaml

from app.channels.base import InvalidSignature
from app.channels.parsing import parse_envelope
from app.channels.signature import verify
from app.contracts.schemas import ChatRef, InboundEvent
from app.settings import Settings, get_settings

log = logging.getLogger("gaadidesk.channel")


class SendError(RuntimeError):
    pass


def load_approvers(config_dir: str) -> list[dict]:
    p = Path(config_dir) / "approvers.yaml"
    if not p.exists():
        return []
    return (yaml.safe_load(p.read_text()) or {}).get("approvers", [])


class WhatsAppCloudAdapter:
    name = "whatsapp_cloud"

    def __init__(self, settings: Settings | None = None, *, http: httpx.Client | None = None,
                 approvers: list[dict] | None = None, retries: int = 3, retry_sleep: float = 0.5):
        self.s = settings or get_settings()
        self.http = http or httpx.Client(timeout=20)
        self.approvers = approvers if approvers is not None else load_approvers(self.s.config_dir)
        self.tz = ZoneInfo(self.s.tz)
        self.retries, self.retry_sleep = retries, retry_sleep
        self.default_pid = self.s.default_phone_number_id

    # ------------------------------------------------------------------ inbound
    def verify_challenge(self, params: Mapping[str, str]) -> str | None:
        if params.get("hub.mode") == "subscribe" and params.get("hub.verify_token") == self.s.wa_verify_token:
            return params.get("hub.challenge", "")
        return None

    def parse_webhook(self, raw_body: bytes, headers: Mapping[str, str]) -> list[InboundEvent]:
        lower = {k.lower(): v for k, v in headers.items()}
        if not verify(self.s.wa_app_secret, raw_body, lower.get("x-hub-signature-256")):
            raise InvalidSignature("bad or missing X-Hub-Signature-256")
        payload = json.loads(raw_body or b"{}")
        return parse_envelope(payload, approvers=self.approvers, tz=self.tz, provider="meta_cloud")

    # ------------------------------------------------------------------ outbound
    def _url(self, *parts: str) -> str:
        return "/".join([self.s.graph_base_url.rstrip("/"), self.s.graph_api_version, *parts])

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.s.wa_access_token}", "Content-Type": "application/json"}

    def _post_messages(self, pid: str, body: dict, idempotency_key: str | None = None) -> dict:
        headers = self._headers()
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key  # ignored by Meta, honoured by our simulator logs
        last: Exception | None = None
        for attempt in range(1, self.retries + 1):
            try:
                r = self.http.post(self._url(pid or self.default_pid, "messages"), json=body, headers=headers)
                if r.status_code < 300:
                    return r.json()
                if r.status_code < 500 and r.status_code != 429:
                    raise SendError(f"Graph {r.status_code}: {r.text[:300]}")
                last = SendError(f"Graph {r.status_code}: {r.text[:200]}")
            except httpx.TransportError as exc:
                last = exc
            if attempt < self.retries:
                time.sleep(self.retry_sleep * attempt)
        raise SendError(f"send failed after {self.retries} attempts: {last}")

    @staticmethod
    def _addr(chat: ChatRef) -> dict:
        return {"recipient_type": "group" if chat.chat_type == "group" else "individual", "to": chat.chat_id}

    @staticmethod
    def _wamid(resp: dict) -> str:
        msgs = resp.get("messages") or []
        if not msgs or not msgs[0].get("id"):
            raise SendError(f"no message id in Graph response: {str(resp)[:200]}")
        return msgs[0]["id"]

    def send_text(self, chat: ChatRef, text: str, *, reply_to: str | None, idempotency_key: str) -> str:
        body: dict = {"messaging_product": "whatsapp", **self._addr(chat), "type": "text", "text": {"body": text}}
        if reply_to:
            body["context"] = {"message_id": reply_to}
        return self._wamid(self._post_messages(chat.phone_number_id, body, idempotency_key))

    def send_reaction(self, chat: ChatRef, message_id: str, emoji: str) -> None:
        body = {"messaging_product": "whatsapp", **self._addr(chat), "type": "reaction",
                "reaction": {"message_id": message_id, "emoji": emoji}}
        self._post_messages(chat.phone_number_id, body)

    def send_media(self, chat: ChatRef, kind: Literal["image", "document", "audio"], *, link: str | None = None,
                   media_id: str | None = None, caption: str | None = None, filename: str | None = None) -> str:
        if not (link or media_id):
            raise ValueError("send_media needs link or media_id")
        obj: dict = {"link": link} if link else {"id": media_id}
        if caption and kind != "audio":
            obj["caption"] = caption
        if filename and kind == "document":
            obj["filename"] = filename
        body = {"messaging_product": "whatsapp", **self._addr(chat), "type": kind, kind: obj}
        return self._wamid(self._post_messages(chat.phone_number_id, body))

    def mark_read(self, message_id: str) -> None:
        body = {"messaging_product": "whatsapp", "status": "read", "message_id": message_id}
        self._post_messages(self.default_pid, body)

    # ------------------------------------------------------------------ media
    def _absolute(self, url: str) -> str:
        return url if url.startswith("http") else self.s.graph_base_url.rstrip("/") + "/" + url.lstrip("/")

    def download_media(self, media_id: str, inline_url: str | None = None) -> tuple[bytes, str]:
        """Two steps: GET /{v}/{media_id} -> url, then GET url with the same bearer token. A webhook-supplied
        inline url is preferred (Meta's lookaside URLs expire after 5 minutes)."""
        mime = ""
        url = inline_url
        if not url:
            meta = self.http.get(self._url(media_id), headers=self._headers())
            meta.raise_for_status()
            info = meta.json()
            url, mime = info["url"], info.get("mime_type", "")
        r = self.http.get(self._absolute(url), headers={"Authorization": f"Bearer {self.s.wa_access_token}"})
        r.raise_for_status()
        return r.content, mime or r.headers.get("content-type", "application/octet-stream").split(";")[0]
