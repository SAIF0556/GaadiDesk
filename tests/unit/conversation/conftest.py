from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.channels.fake import FakeAdapter
from app.contracts.schemas import InboundMessage, MediaAsset, MsgType
from app.conversation import ConversationService
from app.db import Database
from app.settings import Settings

IST = ZoneInfo("Asia/Kolkata")
GROUP = "120363000000000001@g.us"
T0 = datetime(2026, 12, 5, 10, 0, 0, tzinfo=IST)


class Clock:
    def __init__(self):
        self.t = T0

    def __call__(self):
        return self.t

    def advance(self, seconds: float):
        self.t += timedelta(seconds=seconds)
        return self.t


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def settings(tmp_path):
    return Settings(media_dir=str(tmp_path / "media"), burst_quiet_s=8, burst_max_wait_s=90, clarify_ttl_min=30, _env_file=None)


@pytest.fixture
def adapter():
    return FakeAdapter()


@pytest.fixture
def svc(tmp_path, adapter, settings, clock):
    return ConversationService(Database(str(tmp_path / "t.db")), adapter, settings, clock=clock, send_retry_sleep=0)


def make_msg(wamid, text=None, *, sender="IN.RAVI0001", name="Ravi", ts=None, reply_to=None, mtype=MsgType.text, media_id=None,
             mime="image/png", role="field_agent", chat=GROUP, voice=False, caption=None, filename=None):
    media = None
    if media_id:
        media = MediaAsset(asset_id=f"A-{wamid}", provider_media_id=media_id, mime_type=mime, caption=caption, is_voice=voice,
                           filename=filename)
        mtype = {"image": MsgType.image, "audio": MsgType.audio, "application/pdf": MsgType.document}.get(mime.split("/")[0], mtype)
        if mime == "application/pdf":
            mtype = MsgType.document
    return InboundMessage(wamid=wamid, chat_id=chat, chat_type="group", sender_id=sender, sender_name=name, sender_role=role,
                          ts=ts or T0, type=mtype, text=text, media=media, reply_to_wamid=reply_to)
