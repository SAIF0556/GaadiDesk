import io
import json
from datetime import UTC, datetime

import pytest
from PIL import Image

from app.contracts.schemas import InboundMessage, MediaAsset, MsgType
from app.ingest.normalise import build_blocks
from app.ingest.ocr import OCR_MODEL, prep_image
from app.sie.client import SIEFatal
from app.sie.fake import FakeSIE, fixture_path


def _png(color=(255, 255, 255)) -> bytes:
    b = io.BytesIO()
    Image.new("RGB", (40, 20), color).save(b, "PNG")
    return b.getvalue()


def _msg(i, typ, *, text=None, media=None):
    return InboundMessage(wamid=f"w{i}", chat_id="g1", sender_id="s1", ts=datetime(2026, 12, 7, 10, i, tzinfo=UTC),
                          type=typ, text=text, media=media)


def _fixture(root, primitive, model, key, payload):
    p = fixture_path(root, primitive, model, key)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(payload))


@pytest.fixture
def sie(tmp_path):
    return FakeSIE(fixtures_dir=tmp_path), tmp_path


def test_text_only(sie):
    s, _ = sie
    blocks, degraded, assets = build_blocks(s, [_msg(1, MsgType.text, text="MH01EW6115 assign nahi ho rahi")], trace_id="t",
                                            load_bytes=lambda a: b"")
    assert [b.source for b in blocks] == ["text"] and not degraded and not assets


def test_image_ocr_block_from_fixture(sie):
    s, root = sie
    data = _png()
    _fixture(root, "extract", OCR_MODEL, prep_image(data), {"entities": [{"label": "markdown", "text": "ASN-409 Vehicle already mapped\nMH04GH88I2"}]})
    asset = MediaAsset(asset_id="a1", mime_type="image/png", caption="ye error aa raha")
    blocks, degraded, assets = build_blocks(s, [_msg(1, MsgType.image, media=asset)], trace_id="t", load_bytes=lambda a: data)
    srcs = {b.source for b in blocks}
    assert "ocr" in srcs and "caption" in srcs
    assert any("ASN-409" in b.text for b in blocks)
    assert assets[0].derive_status == "ok" and "ASN-409" in (assets[0].derived_text or "")
    assert not degraded


def test_media_failure_degrades_and_keeps_text(sie):
    s, _ = sie  # no fixture -> FixtureMissing inside the reader
    asset = MediaAsset(asset_id="a1", mime_type="image/png")
    msgs = [_msg(1, MsgType.text, text="dekho"), _msg(2, MsgType.image, media=asset)]
    blocks, degraded, assets = build_blocks(s, msgs, trace_id="t", load_bytes=lambda a: _png())
    assert any(b.source == "text" for b in blocks)
    assert degraded and assets[0].derive_status in ("failed", "empty")


def test_fatal_propagates(sie):
    s, _ = sie

    def boom(*a, **k):
        raise SIEFatal("bad key")
    s.extract = boom
    asset = MediaAsset(asset_id="a1", mime_type="image/png")
    with pytest.raises(SIEFatal):
        build_blocks(s, [_msg(1, MsgType.image, media=asset)], trace_id="t", load_bytes=lambda a: _png())


def test_messages_ordered_by_time(sie):
    s, _ = sie
    msgs = [_msg(5, MsgType.text, text="second"), _msg(1, MsgType.text, text="first")]
    blocks, *_ = build_blocks(s, msgs, trace_id="t", load_bytes=lambda a: b"")
    assert [b.text for b in blocks] == ["first", "second"]


def test_prep_image_exif_and_size():
    b = io.BytesIO()
    Image.new("RGB", (5000, 100), (1, 2, 3)).save(b, "JPEG")
    out = Image.open(io.BytesIO(prep_image(b.getvalue())))
    assert max(out.size) <= 2048 and out.format == "PNG"
