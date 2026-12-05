"""Live SIE checks (run with `uv run pytest -m live`). Skipped without SIE_API_KEY."""

from pathlib import Path

import pytest
import yaml

from app.contracts.schemas import Kind, TextBlock
from app.ingest.asr import format_for, transcribe
from app.ingest.ocr import ocr_image
from app.ingest.pdf import read_pdf
from app.sie.classify import classify
from app.sie.client import TracedSIE
from app.sie.entities import extract_entities

pytestmark = pytest.mark.live
MEDIA = Path(__file__).resolve().parents[3] / "samples" / "media"
CFG = yaml.safe_load((Path(__file__).resolve().parents[3] / "config" / "modules.yaml").read_text())


@pytest.fixture(scope="module")
def sie():
    from app.settings import get_settings

    if not get_settings().sie_api_key:
        pytest.skip("SIE_API_KEY not set")
    return TracedSIE(sink=lambda c: None)


def test_whisper_hindi_wav(sie):
    text, model = transcribe(sie, (MEDIA / "eval_otp_hi.wav").read_bytes(), "wav", trace_id="live")
    assert "10452" in text.replace(" ", "") and "whisper" in model


def test_whisper_ogg_direct(sie):
    text, _ = transcribe(sie, (MEDIA / "d3_voice.ogg").read_bytes(), format_for("audio/ogg", "x.ogg"), trace_id="live")
    assert text.strip()


def test_ocr_challan_png(sie):
    text, _ = ocr_image(sie, (MEDIA / "d1_asn409.png").read_bytes(), trace_id="live")
    assert "ASN-409" in text and "MH01EW6115" in text.replace(" ", "")


def test_docling_invoice_pdf(sie):
    text, _ = read_pdf(sie, (MEDIA / "d5_invoice_WO-311.pdf").read_bytes(), trace_id="live")
    assert "WO-311" in text


@pytest.mark.parametrize("msg,kind", [
    ("MH12QW4471 assign nahi ho rahi, 'Vehicle already mapped' error aa raha hai", Kind.bug),
    ("insurance PDF upload nahi ho rahi, file size 2MB hi hai fir bhi reject", Kind.bug),
    ("DP-20931 ka payout screen pe 'NaN' likha aa raha", Kind.bug),
])
def test_decide_hinglish_bugs(sie, msg, kind):
    assert classify(sie, msg, modules_cfg=CFG, thresholds={}, trace_id="live").kind == kind


def test_decide_module_routing(sie):
    c = classify(sie, "Vehicle create karte waqt 'chassis number invalid' bol raha hai", modules_cfg=CFG, thresholds={}, trace_id="live")
    assert c.module == "vehicle_creation" and c.module_margin > 0.3


def test_gliner2_error_message(sie):
    blk = TextBlock(block_id="w1:text", wamid="w1", source="text", text="MH01EW6115 assign nahi ho rahi, 'Vehicle already mapped' error aa raha hai")
    ents, degraded = extract_entities(sie, [blk], trace_id="live")
    assert any(e.label == "error_message" and "already mapped" in e.raw.lower() for e in ents) and not degraded
