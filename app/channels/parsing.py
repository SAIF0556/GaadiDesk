"""Cloud API webhook envelope -> InboundEvent list. Pure, no I/O. Shared by the real adapter and FakeAdapter.

Identity: BSUID first (messages[].from_user_id, contacts[].user_id), phone (`from` / wa_id) second.
Reactions: `reply_to_wamid` carries the message that was reacted to.
Media: the inline URL (if the payload had one) is kept in `msg.raw["media_url"]` for the download step.
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.contracts.schemas import InboundEvent, InboundMessage, MediaAsset, MsgType, StatusEvent

_MEDIA_TYPES = {"image": MsgType.image, "document": MsgType.document, "audio": MsgType.audio, "video": MsgType.video,
                "sticker": MsgType.sticker}


def digits(s: str | None) -> str:
    return re.sub(r"\D", "", s or "")


def asset_id_for(wamid: str) -> str:
    return "A-" + hashlib.sha1(wamid.encode()).hexdigest()[:10]


def _ts(raw: Any, tz: ZoneInfo) -> datetime:
    try:
        return datetime.fromtimestamp(int(raw), tz)
    except (TypeError, ValueError):
        return datetime.now(tz)


def _role(bsuid: str | None, phone: str | None, display: str, approvers: list[dict]) -> str:
    p = digits(phone)
    if p and display and p == display:
        return "bot"
    for a in approvers:
        if (bsuid and a.get("bsuid") == bsuid) or (p and digits(a.get("phone")) == p):
            return "approver"
    return "field_agent"


def parse_envelope(payload: dict, *, approvers: list[dict], tz: ZoneInfo, provider: str = "meta_cloud") -> list[InboundEvent]:
    events: list[InboundEvent] = []
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            value = change.get("value") or {}
            meta = value.get("metadata") or {}
            pid = meta.get("phone_number_id") or ""
            display = digits(meta.get("display_phone_number"))
            contacts: dict[str, dict] = {}
            for c in value.get("contacts") or []:
                info = {"name": (c.get("profile") or {}).get("name"), "user_id": c.get("user_id") or c.get("bsuid"),
                        "wa_id": c.get("wa_id")}
                for k in (c.get("wa_id"), c.get("user_id"), c.get("bsuid")):
                    if k:
                        contacts[k] = info
            for m in value.get("messages") or []:
                msg = _parse_message(m, contacts, pid, display, approvers, tz, provider)
                if msg:
                    events.append(msg)
            for st in value.get("statuses") or []:
                events.append(StatusEvent(status_id=str(st.get("id") or ""), status=str(st.get("status") or ""),
                                          recipient_id=st.get("recipient_id") or st.get("recipient_user_id"),
                                          ts=_ts(st.get("timestamp"), tz) if st.get("timestamp") else None))
    return events


def _parse_message(m: dict, contacts: dict, pid: str, display: str, approvers: list[dict], tz: ZoneInfo,
                   provider: str) -> InboundMessage | None:
    wamid = m.get("id")
    if not wamid:
        return None
    key = m.get("from_user_id") or m.get("from")
    contact = contacts.get(key) or contacts.get(m.get("from")) or {}
    bsuid = m.get("from_user_id") or contact.get("user_id")
    phone = m.get("from") or contact.get("wa_id")
    sender_id = bsuid or phone or "unknown"
    group = m.get("group_id") or (m.get("group") or {}).get("id")
    chat_id = group or (phone or sender_id)
    mtype = str(m.get("type") or "unsupported")
    base = dict(provider=provider, wamid=wamid, chat_id=chat_id, chat_type="group" if group else "direct", sender_id=sender_id,
                sender_phone=phone, sender_name=contact.get("name"), sender_role=_role(bsuid, phone, display, approvers),
                ts=_ts(m.get("timestamp"), tz), phone_number_id=pid,
                reply_to_wamid=(m.get("context") or {}).get("id"), raw={"message": m})
    if mtype == "text":
        return InboundMessage(type=MsgType.text, text=(m.get("text") or {}).get("body", ""), **base)
    if mtype in _MEDIA_TYPES:
        body = m.get(mtype) or {}
        asset = MediaAsset(asset_id=asset_id_for(wamid), provider_media_id=body.get("id"),
                           mime_type=str(body.get("mime_type") or "application/octet-stream"), sha256=body.get("sha256"),
                           filename=body.get("filename"), caption=body.get("caption"),
                           is_voice=bool(body.get("voice")) if mtype == "audio" else False)
        base["raw"] = {"message": m, "media_url": body.get("url")}
        return InboundMessage(type=_MEDIA_TYPES[mtype], media=asset, **base)
    if mtype == "reaction":
        r = m.get("reaction") or {}
        base["reply_to_wamid"] = r.get("message_id") or base["reply_to_wamid"]
        return InboundMessage(type=MsgType.reaction, reaction_emoji=r.get("emoji"), **base)
    if mtype == "edit":
        e = m.get("edit") or {}
        text = ((e.get("message") or {}).get("text") or {}).get("body") or (m.get("text") or {}).get("body") or ""
        return InboundMessage(type=MsgType.edit, text=text, edit_of_wamid=e.get("original_message_id"), **base)
    return InboundMessage(type=MsgType.unsupported, **base)
