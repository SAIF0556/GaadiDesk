"""Warm every model in config/sie_models.yaml (cold starts took 80-140 s on Serverless). Run before a demo or an eval.

Usage: uv run python scripts/sie_warmup.py
"""

from __future__ import annotations

import io
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sie_sdk.types import Item

from app.sie.client import TracedSIE


def _png() -> bytes:
    from PIL import Image

    b = io.BytesIO()
    Image.new("RGB", (64, 32), (255, 255, 255)).save(b, "PNG")
    return b.getvalue()


def _warm(sie: TracedSIE, spec: dict) -> tuple[str, float, str]:
    mid, cap, role = spec["id"], spec["capability"], spec["role"]
    t0 = time.time()
    try:
        if cap == "encode":
            sie.encode(mid, [Item(id="w", text="warm up")], step="warmup", trace_id="warmup")
        elif cap == "score":
            sie.score(mid, Item(text="warm"), [Item(id="1", text="warm up")], step="warmup", trace_id="warmup")
        elif cap == "chat_completions":
            msgs = [{"role": "user", "content": "hi"}]
            sie.chat(mid, msgs, step="warmup", trace_id="warmup", max_completion_tokens=8)
        elif cap == "generate":
            sie.generate(mid, "Translate into English:\n\nnamaste\n", step="warmup", trace_id="warmup", max_new_tokens=8)
        elif role == "asr":
            import wave

            b = io.BytesIO()
            with wave.open(b, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(16000)
                w.writeframes(b"\x00\x00" * 16000)
            sie.extract(mid, Item(id="w", audio={"data": b.getvalue(), "format": "wav"}), step="warmup", trace_id="warmup",
                        empty_ok_on_500=True)
        elif role in ("ocr",):
            sie.extract(mid, Item(id="w", images=[_png()]), step="warmup", trace_id="warmup", empty_ok_on_500=True)
        elif role == "pdf":
            return mid, 0.0, "skipped (needs a real PDF; docling warms on first use)"
        elif role == "decide":
            sie.extract(mid, Item(id="w", text="warm up"), step="warmup", trace_id="warmup", options={"overflow_policy": "truncate_text"},
                        output_schema={"q": {"type": "choice", "instructions": "x", "criteria": {"a": "a", "b": "b"}}})
        else:
            sie.extract(mid, Item(id="w", text="warm up"), step="warmup", trace_id="warmup", labels=["thing"], empty_ok_on_500=True)
        return mid, time.time() - t0, "ok"
    except Exception as exc:  # noqa: BLE001
        return mid, time.time() - t0, f"FAILED {type(exc).__name__}: {str(exc)[:120]}"


def main() -> int:
    specs = yaml.safe_load((ROOT / "config" / "sie_models.yaml").read_text())["models"]
    sie = TracedSIE(sink=lambda c: None)
    with ThreadPoolExecutor(max_workers=4) as ex:
        results = list(ex.map(lambda s: _warm(sie, s), specs))
    bad = 0
    for mid, secs, status in results:
        print(f"{status[:6]:6} {secs:6.1f}s  {mid}  {'' if status == 'ok' else status}")
        bad += status.startswith("FAILED")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
