"""PDF reading: docling:ocr (handles scans) -> pypdfium2 text layer -> per-page LightOnOCR."""

from __future__ import annotations

import io
import logging

from app.ingest.ocr import ocr_image
from app.sie.client import SIEUnavailable

log = logging.getLogger("gaadidesk.ingest.pdf")
PDF_MODEL = "docling:ocr"
MAX_BYTES = 16 * 1024 * 1024
MAX_PAGES = 100


def _text_layer(data: bytes) -> str:
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(data)
    parts = []
    for i in range(min(len(pdf), MAX_PAGES)):
        parts.append(pdf[i].get_textpage().get_text_range())
    return "\n".join(p.strip() for p in parts if p.strip())


def _render_pages(data: bytes, max_pages: int = 4) -> list[bytes]:
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(data)
    out = []
    for i in range(min(len(pdf), max_pages)):
        buf = io.BytesIO()
        pdf[i].render(scale=2).to_pil().save(buf, format="PNG")
        out.append(buf.getvalue())
    return out


def read_pdf(sie, data: bytes, *, trace_id: str, name: str = "doc") -> tuple[str, str]:
    """Returns (text, model_id) where model_id tells which route produced the text."""
    from sie_sdk.types import Item

    if len(data) > MAX_BYTES:
        return "", PDF_MODEL
    try:
        reply = sie.extract(PDF_MODEL, Item(id=f"pdf/{name}", document={"data": data, "format": "pdf"}),
                            step="pdf", trace_id=trace_id)
        d = (reply or {}).get("data")
        text = str((d or {}).get("markdown") or (d or {}).get("text") or "").strip() if isinstance(d, dict) else ""
        if text:
            return text, PDF_MODEL
    except SIEUnavailable:
        pass
    try:
        text = _text_layer(data)
        if text:
            return text, "pypdfium2"
    except Exception as exc:  # noqa: BLE001
        log.info("pdf text layer / page OCR failed for %s: %s", name, exc)
    try:
        pages = [ocr_image(sie, png, trace_id=trace_id, name=f"{name}-p{i}", allow_fallback=False)
                 for i, png in enumerate(_render_pages(data), start=1)]
        text = "\n\n".join(t for t, _ in pages if t)
        if text:
            return text, pages[0][1]
    except Exception as exc:  # noqa: BLE001
        log.info("pdf text layer / page OCR failed for %s: %s", name, exc)
    return "", PDF_MODEL
