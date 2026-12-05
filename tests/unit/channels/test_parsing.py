from zoneinfo import ZoneInfo

from app.channels.parsing import asset_id_for, parse_envelope
from app.contracts.schemas import InboundMessage, MsgType, StatusEvent

from .payloads import GROUP, NEHA, RAVI, envelope, msg

TZ = ZoneInfo("Asia/Kolkata")
APPROVERS = [{"id": "ops_neha", "bsuid": "IN.NEHA0001", "phone": "919800000001"}]


def parse(payload, **kw):
    return parse_envelope(payload, approvers=APPROVERS, tz=TZ, provider="simulator", **kw)


def one(m, contacts=None):
    (ev,) = parse(envelope([m], contacts=contacts or [RAVI, NEHA]))
    assert isinstance(ev, InboundMessage)
    return ev


def test_text_group_bsuid_first():
    ev = one(msg("w1", "text", {"body": "MH01EW6115 assign nahi ho rahi"}))
    assert ev.type == MsgType.text and ev.text.startswith("MH01EW6115")
    assert ev.chat_id == GROUP and ev.chat_type == "group"
    assert ev.sender_id == "IN.RAVI0001" and ev.sender_phone == "919800000011" and ev.sender_name == "Ravi"
    assert ev.sender_role == "field_agent" and ev.phone_number_id == "SIM_PHONE_ID"
    assert ev.ts.tzinfo is not None and ev.ts.utcoffset().total_seconds() == 19800


def test_direct_chat_falls_back_to_phone_and_phone_sender():
    m = msg("w2", "text", {"body": "hi"}, group=None, bsuid=None)
    del m["from_user_id"]
    ev = one(m, contacts=[{"profile": {"name": "Ravi"}, "wa_id": "919800000011"}])
    assert ev.chat_type == "direct" and ev.chat_id == "919800000011" and ev.sender_id == "919800000011"


def test_devanagari_text_kept_intact():
    ev = one(msg("w3", "text", {"body": "गाड़ी असाइन नहीं हो रही"}))
    assert ev.text == "गाड़ी असाइन नहीं हो रही"


def test_image_with_caption_and_inline_url():
    ev = one(msg("w4", "image", {"id": "MEDIA1", "mime_type": "image/png", "sha256": "ab", "caption": "ye dekho",
                                 "url": "http://x/media/MEDIA1"}))
    assert ev.type == MsgType.image and ev.media.provider_media_id == "MEDIA1" and ev.media.caption == "ye dekho"
    assert ev.media.asset_id == asset_id_for("w4") and ev.raw["media_url"] == "http://x/media/MEDIA1"
    assert not ev.media.is_voice


def test_document_filename():
    ev = one(msg("w5", "document", {"id": "M2", "mime_type": "application/pdf", "filename": "invoice.pdf"}))
    assert ev.type == MsgType.document and ev.media.filename == "invoice.pdf"


def test_voice_note_flag():
    ev = one(msg("w6", "audio", {"id": "M3", "mime_type": "audio/ogg; codecs=opus", "voice": True}))
    assert ev.type == MsgType.audio and ev.media.is_voice


def test_reaction_targets_message():
    ev = one(msg("w7", "reaction", {"message_id": "w1", "emoji": "\U0001F44D"}))
    assert ev.type == MsgType.reaction and ev.reply_to_wamid == "w1" and ev.reaction_emoji == "\U0001F44D"


def test_edit_points_at_original():
    ev = one(msg("w8", "edit", None, edit={"original_message_id": "w1", "message": {"type": "text", "text": {"body": "fixed"}}}))
    assert ev.type == MsgType.edit and ev.edit_of_wamid == "w1" and ev.text == "fixed"


def test_context_id_becomes_reply_to():
    ev = one(msg("w9", "text", {"body": "ok"}, context={"id": "wamid.BOT1"}))
    assert ev.reply_to_wamid == "wamid.BOT1"


def test_approver_and_bot_roles():
    assert one(msg("w10", "text", {"body": "approve WO-1"}, who="919800000001", bsuid="IN.NEHA0001")).sender_role == "approver"
    bot = msg("w11", "text", {"body": "hello"}, who="15550000000", bsuid=None)
    del bot["from_user_id"]
    assert one(bot).sender_role == "bot"


def test_unknown_type_is_unsupported_not_crash():
    ev = one(msg("w12", "location", {"latitude": 1, "longitude": 2}))
    assert ev.type == MsgType.unsupported


def test_statuses():
    evs = parse(envelope(statuses=[{"id": "wamid.OUT1", "status": "delivered", "timestamp": "1796400005", "recipient_id": GROUP}]))
    assert len(evs) == 1 and isinstance(evs[0], StatusEvent)
    assert evs[0].status_id == "wamid.OUT1" and evs[0].status == "delivered"


def test_empty_and_garbage_payloads():
    assert parse({}) == []
    assert parse({"entry": [{"changes": [{"value": {}}]}]}) == []
    assert parse(envelope([{"type": "text"}])) == []  # no id
