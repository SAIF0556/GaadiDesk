"""Voice notes: openai/whisper-large-v3-turbo via SIE extract. On failure for non-WAV audio, convert with ffmpeg
(16 kHz mono WAV) and retry once."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from app.sie.client import SIEUnavailable

ASR_MODEL = "openai/whisper-large-v3-turbo"
FORMATS = {"audio/ogg": "ogg", "audio/opus": "ogg", "audio/mpeg": "mp3", "audio/mp3": "mp3", "audio/wav": "wav",
           "audio/x-wav": "wav", "audio/mp4": "m4a", "audio/aac": "aac", "audio/amr": "amr", "audio/webm": "webm"}


def format_for(mime: str | None, filename: str | None = None) -> str:
    mime = (mime or "").split(";")[0].strip().lower()
    if mime in FORMATS:
        return FORMATS[mime]
    if filename and "." in filename:
        return filename.rsplit(".", 1)[1].lower()
    return "ogg"


def to_wav(data: bytes, fmt: str) -> bytes | None:
    """ffmpeg -> 16 kHz mono WAV. None if ffmpeg is missing or fails."""
    if not shutil.which("ffmpeg"):
        return None
    with tempfile.TemporaryDirectory() as tmp:
        src, dst = Path(tmp) / f"in.{fmt}", Path(tmp) / "out.wav"
        src.write_bytes(data)
        run = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-ar", "16000", "-ac", "1", str(dst)],
                             check=False, capture_output=True, timeout=60)
        return dst.read_bytes() if run.returncode == 0 and dst.exists() else None


def _call(sie, data: bytes, fmt: str, *, trace_id: str, name: str) -> str:
    from sie_sdk.types import Item

    reply = sie.extract(ASR_MODEL, Item(id=f"asr/{name}", audio={"data": data, "format": fmt}), step="asr",
                        trace_id=trace_id, options={"timestamp_granularities": ["segment"]})
    d = (reply or {}).get("data")
    return str(d.get("text") or "").strip() if isinstance(d, dict) else ""


def transcribe(sie, data: bytes, fmt: str, *, trace_id: str, name: str = "voice") -> tuple[str, str]:
    """Returns (transcript, model_id). Empty transcript = nothing heard."""
    try:
        text = _call(sie, data, fmt, trace_id=trace_id, name=name)
        if text or fmt == "wav":
            return text, ASR_MODEL
    except SIEUnavailable:
        if fmt == "wav":
            raise
    wav = to_wav(data, fmt)
    if wav is None:
        return "", ASR_MODEL
    return _call(sie, wav, "wav", trace_id=trace_id, name=name), ASR_MODEL
