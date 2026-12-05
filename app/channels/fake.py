"""FakeAdapter for offline tests: no signature check, records everything sent, serves canned media."""

from __future__ import annotations

import itertools
import json
from typing import Literal
from collections.abc import Mapping
from zoneinfo import ZoneInfo

from app.channels.parsing import parse_envelope
from app.contracts.schemas import ChatRef, InboundEvent


class FakeAdapter:
    name = "fake"

    def __init__(self, approvers: list[dict] | None = None, tz: str = "Asia/Kolkata"):
        self.approvers = approvers or []
        self.tz = ZoneInfo(tz)
        self.sent: list[dict] = []  # {"kind","chat","text","reply_to","key","wamid"}
        self.media: dict[str, tuple[bytes, str]] = {}
        self.fail_next = 0  # make the next N send_text calls raise
        self.downloads: list[str] = []
        self._n = itertools.count(1)

    def verify_challenge(self, params: Mapping[str, str]) -> str | None:
        return params.get("hub.challenge") if params.get("hub.verify_token") == "t" else None

    def parse_webhook(self, raw_body: bytes, headers: Mapping[str, str]) -> list[InboundEvent]:
        return parse_envelope(json.loads(raw_body), approvers=self.approvers, tz=self.tz, provider="simulator")

    def send_text(self, chat: ChatRef, text: str, *, reply_to: str | None, idempotency_key: str) -> str:
        if self.fail_next > 0:
            self.fail_next -= 1
            raise RuntimeError("simulated Graph failure")
        wamid = f"wamid.OUT.{next(self._n)}"
        self.sent.append({"kind": "text", "chat": chat.chat_id, "text": text, "reply_to": reply_to, "key": idempotency_key,
                          "wamid": wamid})
        return wamid

    def send_reaction(self, chat: ChatRef, message_id: str, emoji: str) -> None:
        self.sent.append({"kind": "reaction", "chat": chat.chat_id, "message_id": message_id, "emoji": emoji})

    def send_media(self, chat: ChatRef, kind: Literal["image", "document", "audio"], *, link: str | None = None,
                   media_id: str | None = None, caption: str | None = None, filename: str | None = None) -> str:
        wamid = f"wamid.OUT.{next(self._n)}"
        self.sent.append({"kind": kind, "chat": chat.chat_id, "link": link, "media_id": media_id, "wamid": wamid})
        return wamid

    def download_media(self, media_id: str, inline_url: str | None = None) -> tuple[bytes, str]:
        self.downloads.append(media_id)
        if media_id not in self.media:
            raise RuntimeError(f"no canned media {media_id}")
        return self.media[media_id]

    def mark_read(self, message_id: str) -> None:
        self.sent.append({"kind": "read", "message_id": message_id})
