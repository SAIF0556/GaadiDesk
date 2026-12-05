"""Record live SIE answers for the media in samples/media as offline fixtures (tests/fixtures/sie/...).

The offline FakeSIE replays a fixture keyed by (primitive, model, sha1(media bytes)), so golden tests and
SIE_FAKE=1 demos can read images, PDFs and voice notes without network. Re-run after changing a sample file.

Usage: uv run python scripts/record_sie_fixtures.py [--media samples/media] [--only d1_asn409.png]
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.ingest.asr import format_for, transcribe
from app.ingest.ocr import ocr_image
from app.ingest.pdf import read_pdf
from app.sie.client import TracedSIE
from app.sie.fake import FIXTURES, fixture_path, media_key


class RecordingSIE:
    """Delegates to TracedSIE and writes every answer next to the fake's fixtures."""

    is_fake = False

    def __init__(self, inner: TracedSIE, root: Path = FIXTURES):
        self.inner, self.root, self.written = inner, root, []

    def _save(self, primitive: str, model: str, key, result) -> None:
        if result is None:
            return
        p = fixture_path(self.root, primitive, model, key)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(result, ensure_ascii=False, default=str))
        self.written.append(p)

    def extract(self, model, items, **kw):
        out = self.inner.extract(model, items, **kw)
        if isinstance(items, dict) and (items.get("images") or items.get("audio") or items.get("document")):
            self._save("extract", model, media_key(items), out)
        return out

    def chat(self, model, messages, **kw):
        out = self.inner.chat(model, messages, **kw)
        self._save("chat_completions", model, json.dumps(messages, sort_keys=True, ensure_ascii=False), out)
        return out

    def generate(self, model, prompt, **kw):
        out = self.inner.generate(model, prompt, **kw)
        self._save("generate", model, prompt, out)
        return out

    def __getattr__(self, name):
        return getattr(self.inner, name)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--media", default=str(ROOT / "samples" / "media"))
    ap.add_argument("--only")
    args = ap.parse_args()
    rec = RecordingSIE(TracedSIE(sink=lambda c: None))
    files = sorted(p for p in Path(args.media).iterdir() if p.is_file() and (not args.only or p.name == args.only))
    for f in files:
        mime = mimetypes.guess_type(f.name)[0] or ""
        data = f.read_bytes()
        try:
            if mime.startswith("image/"):
                text, model = ocr_image(rec, data, trace_id="record", name=f.name)
            elif mime == "application/pdf":
                text, model = read_pdf(rec, data, trace_id="record", name=f.name)
            elif mime.startswith("audio/") or f.suffix in (".ogg", ".opus"):
                text, model = transcribe(rec, data, format_for(mime, f.name), trace_id="record", name=f.name)
            else:
                print(f"skip  {f.name} ({mime or 'unknown type'})")
                continue
            print(f"ok    {f.name:28} {model:40} {text[:70]!r}")
        except Exception as exc:  # noqa: BLE001
            print(f"FAIL  {f.name}: {type(exc).__name__}: {str(exc)[:200]}")
    print(f"{len(rec.written)} fixture files under {FIXTURES}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
