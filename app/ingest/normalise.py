"""NORMALISED state: turn every message of an incident into TextBlocks (text, caption, OCR, PDF, ASR)."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from app.contracts.schemas import InboundMessage, MediaAsset, MsgType, TextBlock
from app.ingest import asr as asr_mod
from app.ingest.ocr import ocr_image
from app.ingest.pdf import read_pdf
from app.ingest.spoken_numbers import normalise_spoken
from app.sie.client import SIEFatal

MAX_PARALLEL = 4


def _kind(m: InboundMessage) -> str | None:
    a = m.media
    if not a:
        return None
    mime = (a.mime_type or "").lower()
    if m.type == MsgType.audio or mime.startswith("audio/"):
        return "asr"
    if m.type == MsgType.image or mime.startswith("image/"):
        return "ocr"
    if m.type == MsgType.document and ("pdf" in mime or (a.filename or "").lower().endswith(".pdf")):
        return "pdf"
    if m.type == MsgType.document and mime.startswith("image/"):
        return "ocr"
    return None


def _read(sie, kind: str, m: InboundMessage, trace_id: str, load_bytes: Callable[[MediaAsset], bytes]) -> tuple[str, str]:
    a = m.media
    data = load_bytes(a)
    if kind == "ocr":
        return ocr_image(sie, data, trace_id=trace_id, name=a.asset_id)
    if kind == "pdf":
        return read_pdf(sie, data, trace_id=trace_id, name=a.asset_id)
    return asr_mod.transcribe(sie, data, asr_mod.format_for(a.mime_type, a.filename), trace_id=trace_id, name=a.asset_id)


def build_blocks(sie, messages: list[InboundMessage], *, trace_id: str,
                 load_bytes: Callable[[MediaAsset], bytes]) -> tuple[list[TextBlock], list[str], list[MediaAsset]]:
    """Returns (blocks, degraded step names, media assets with derived_text / derive_status filled).
    Media failures degrade (listed in the second value) and never raise; SIEFatal propagates."""
    msgs = sorted(messages, key=lambda m: m.ts)
    jobs = [(i, _kind(m)) for i, m in enumerate(msgs) if _kind(m)]
    results: dict[int, tuple[str, str] | Exception] = {}
    # Media already derived in an earlier pass (a resumed incident) is reused, not paid for again.
    cached = [(i, k) for i, k in jobs if msgs[i].media.derive_status in ("ok", "empty") and msgs[i].media.derived_by]
    for i, _k in cached:
        results[i] = (msgs[i].media.derived_text or "", msgs[i].media.derived_by or "cached")
    jobs = [j for j in jobs if j not in cached]

    def run(job: tuple[int, str]):
        i, kind = job
        try:
            return i, _read(sie, kind, msgs[i], trace_id, load_bytes)
        except SIEFatal:
            raise
        except Exception as exc:  # noqa: BLE001
            return i, exc

    if jobs:
        with ThreadPoolExecutor(max_workers=MAX_PARALLEL) as pool:
            for i, res in pool.map(run, jobs):
                results[i] = res

    blocks: list[TextBlock] = []
    degraded: list[str] = []
    assets: list[MediaAsset] = []
    for i, m in enumerate(msgs):
        if m.type == MsgType.reaction:
            continue
        if m.text and m.text.strip():
            blocks.append(TextBlock(block_id=f"{m.wamid}:text", wamid=m.wamid, source="text", text=m.text.strip()))
        if m.media is None:
            continue
        asset = m.media.model_copy()
        if asset.caption and asset.caption.strip() and asset.caption.strip() != (m.text or "").strip():
            blocks.append(TextBlock(block_id=f"{m.wamid}:caption", wamid=m.wamid, source="caption", text=asset.caption.strip()))
        kind = _kind(m)
        if kind:
            res = results.get(i)
            if isinstance(res, Exception) or res is None:
                asset.derive_status = "failed"
                degraded.append(kind)
            else:
                text, model = res
                asset.derived_by = model
                asset.derived_text = text or None
                if text:
                    asset.derive_status = "ok"
                    shown = normalise_spoken(text) if kind == "asr" else text
                    source = {"ocr": "ocr", "pdf": "pdf", "asr": "asr"}[kind]
                    blocks.append(TextBlock(block_id=f"{m.wamid}:{source}", wamid=m.wamid, source=source, text=shown, derived_by=model))
                else:
                    asset.derive_status = "empty"
        assets.append(asset)
    return blocks, sorted(set(degraded)), assets
