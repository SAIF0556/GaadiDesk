"""FROZEN: provider adapter interface. WhatsAppCloudAdapter (simulator and Meta) and FakeAdapter implement it."""

from __future__ import annotations

from typing import Literal, Protocol
from collections.abc import Mapping

from app.contracts.schemas import ChatRef, InboundEvent


class InvalidSignature(Exception):
    pass


class ChannelAdapter(Protocol):
    name: str

    def verify_challenge(self, params: Mapping[str, str]) -> str | None: ...

    def parse_webhook(self, raw_body: bytes, headers: Mapping[str, str]) -> list[InboundEvent]:
        """Raises InvalidSignature; returns InboundMessage | StatusEvent items; never does I/O."""

    def send_text(self, chat: ChatRef, text: str, *, reply_to: str | None, idempotency_key: str) -> str:
        """Returns the outbound wamid."""

    def send_reaction(self, chat: ChatRef, message_id: str, emoji: str) -> None: ...

    def send_media(self, chat: ChatRef, kind: Literal["image", "document", "audio"], *, link: str | None = None,
                   media_id: str | None = None, caption: str | None = None, filename: str | None = None) -> str: ...

    def download_media(self, media_id: str, inline_url: str | None = None) -> tuple[bytes, str]:
        """Returns (bytes, mime)."""

    def mark_read(self, message_id: str) -> None: ...
