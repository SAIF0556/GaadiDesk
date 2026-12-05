"""Screenshot / photo OCR: lightonai/LightOnOCR-3-4B via SIE extract, Qwen3.8 vision as a last resort."""

from __future__ import annotations

import base64
import io

from PIL import Image, ImageOps

from app.matching.plate_regex import find_dp_ids, find_error_codes, find_plates
from app.sie.client import SIEFatal, SIEUnavailable

OCR_MODEL = "lightonai/LightOnOCR-3-4B"
VISION_MODEL = "Qwen/Qwen3.8-27B-FP8"
MAX_SIDE = 2048


def prep_image(data: bytes) -> bytes:
    """EXIF transpose, RGB, longest side <= 2048, re-encoded as PNG. Deterministic (the fixture key hashes it)."""
    image = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    image.thumbnail((MAX_SIDE, MAX_SIDE))
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def _markdown(reply: dict | None) -> str:
    if not reply:
        return ""
    text = ""
    for entity in reply.get("entities") or []:
        if isinstance(entity, dict) and entity.get("label") == "markdown":
            text = str(entity.get("text", ""))
    if not text and isinstance(reply.get("data"), dict):
        text = str(reply["data"].get("markdown") or reply["data"].get("text") or "")
    return text.replace("**", "").strip()


def _vision_fallback(sie, png: bytes, *, trace_id: str) -> str:
    """Read a screenshot with Qwen3.8 vision. Image message shape follows the OpenAI chat format [U on Serverless];
    any failure returns ''."""
    try:
        uri = "data:image/png;base64," + base64.b64encode(png).decode()
        msg = [{"role": "user", "content": [
            {"type": "text", "text": "Transcribe all text visible in this screenshot exactly, including error codes, "
                                     "vehicle registration numbers and button labels. Output only the text."},
            {"type": "image_url", "image_url": {"url": uri}}]}]
        reply = sie.chat(VISION_MODEL, msg, step="ocr", trace_id=trace_id, max_completion_tokens=800, temperature=0)
        return str(reply["choices"][0]["message"].get("content") or "").strip()
    except SIEFatal:
        raise
    except Exception:  # noqa: BLE001 - fallback only
        return ""


def _has_id(text: str) -> bool:
    return bool(find_plates(text) or find_error_codes(text) or find_dp_ids(text))


def _has_devanagari(text: str) -> bool:
    return any("\u0900" <= ch <= "\u097F" for ch in text)


def ocr_image(sie, data: bytes, *, trace_id: str, name: str = "img", allow_fallback: bool = True) -> tuple[str, str]:
    """Returns (text, model_id). Empty text means nothing was read; the caller marks the asset 'empty'.

    LightOnOCR is the primary reader. Live finding: on mixed-script screenshots it transliterates Latin IDs into
    Devanagari ("MH04GH8812" -> "048812"). So when its text has no ID/error code, or contains Devanagari, Qwen3.8
    vision also reads the image and its text is appended (regexes then find IDs in either).
    """
    from sie_sdk.types import Item

    png = prep_image(data)
    text = ""
    try:
        reply = sie.extract(OCR_MODEL, Item(id=f"ocr/{name}", images=[png]), step="ocr", trace_id=trace_id)
        text = _markdown(reply)
    except SIEUnavailable:
        text = ""
    if allow_fallback and (not text or not _has_id(text) or _has_devanagari(text)):
        vision = _vision_fallback(sie, png, trace_id=trace_id)
        if vision and text:
            return f"{text}\n\n{vision}", f"{OCR_MODEL}+{VISION_MODEL}"
        if vision:
            return vision, VISION_MODEL
    return (text, OCR_MODEL) if text else ("", OCR_MODEL)
