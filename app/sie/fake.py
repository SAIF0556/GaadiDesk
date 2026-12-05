"""Offline stand-in for TracedSIE (SIE_FAKE=1 and every unit/golden test). Same public methods.

Behaviour: deterministic heuristics (hashing-trick embeddings, token-overlap scores, regex entities, keyword
Decide, guard says Safe). Media models (OCR, ASR, PDF) need a recorded fixture:
tests/fixtures/sie/<primitive>/<model-slug>/<sha1(input-text-or-bytes)>.json  (WP3 extends this class).
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any

from app.sie.client import SIECall

FIXTURES = Path(__file__).resolve().parent.parent.parent / "tests" / "fixtures" / "sie"
TOKEN = re.compile(r"[\wऀ-ॿ]+")
PLATE = re.compile(r"\b[A-Z]{2}\s?\d{1,2}\s?[A-HJ-NP-Z]{0,3}\s?\d{1,4}\b")
DP = re.compile(r"\bDP[-\s]?\d{4,8}\b")
ERR = re.compile(r"\b[A-Z]{3,4}-\d{3}\b")
FLOW_WORDS = ("kaise", "kaha", "kahan", "kaun", "how do", "how to", "kya ", "can i", "kar sakte", "कैसे", "कहाँ", "कहां", "kaunsa")
BUG_WORDS = ("nahi", "error", "crash", "slow", "galat", "dikha", "nhi", "not", "fail", "stuck", "white", "blank", "नहीं", "दिख", "problem")


class FixtureMissing(RuntimeError):
    pass


def _toks(text: str) -> list[str]:
    return [t.lower() for t in TOKEN.findall(text or "")]


def _vec(text: str, dim: int = 256) -> list[float]:
    v = [0.0] * dim
    for t in _toks(text):
        v[int(hashlib.md5(t.encode()).hexdigest(), 16) % dim] += 1.0
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def slug(model: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", model)


def media_key(item: dict) -> bytes | str:
    """What a fixture is keyed on: the media bytes (image / audio / document) or the text."""
    return ((item.get("images") or [None])[0] or (item.get("audio") or {}).get("data")
            or (item.get("document") or {}).get("data") or item.get("text") or "")


def fixture_path(root: Path, primitive: str, model: str, key: bytes | str) -> Path:
    raw = key if isinstance(key, bytes) else key.encode()
    return root / primitive / slug(model) / f"{hashlib.sha1(raw).hexdigest()}.json"


class FakeSIE:
    is_fake = True

    def __init__(self, sink=None, fixtures_dir: Path | None = None):
        self.sink = sink or (lambda c: None)
        self.fixtures = fixtures_dir or FIXTURES
        self.ledger: dict[str, dict[str, float]] = {}
        self.calls: list[SIECall] = []

    def _rec(self, step, trace_id, primitive, model, n):
        c = SIECall(call_id=f"fake{len(self.calls):04d}", trace_id=trace_id, step=step, primitive=primitive, model=model,
                    n_items=n, started_at=0.0, latency_ms=1.0, credits=0.0)
        self.calls.append(c)
        m = self.ledger.setdefault(model, {"calls": 0, "credits": 0.0, "ms": 0.0})
        m["calls"] += 1
        m["ms"] += 1.0
        self.sink(c)

    def _fixture(self, primitive: str, model: str, key: bytes | str) -> Any:
        p = fixture_path(self.fixtures, primitive, model, key)
        if p.exists():
            return json.loads(p.read_text())
        raise FixtureMissing(f"no fixture for {primitive} {model}: {p}")

    # ---- primitives ----
    def encode(self, model, items, *, step, trace_id, output_types=None, **kw):
        self._rec(step, trace_id, "encode", model, len(items))
        out = []
        for it in items:
            text = it.get("text", "")
            toks = _toks(text)
            sparse: dict[int, float] = {}
            for t in toks:
                idx = int(hashlib.md5(t.encode()).hexdigest(), 16) % 30000
                sparse[idx] = sparse.get(idx, 0.0) + 1.0
            out.append({"id": it.get("id"), "dense": _vec(text),
                        "sparse": {"indices": list(sparse), "values": list(sparse.values())}})
        return out

    def score(self, model, query, items, *, step, trace_id, **kw):
        self._rec(step, trace_id, "score", model, len(items))
        q = set(_toks(query.get("text", "")))
        rows = []
        for i, it in enumerate(items):
            d = set(_toks(it.get("text", "")))
            rows.append({"item_id": it.get("id") or f"item-{i}", "score": len(q & d) / (len(q | d) or 1)})
        for rank, r in enumerate(sorted(rows, key=lambda r: -r["score"])):
            r["rank"] = rank
        return {"scores": rows}

    def extract(self, model, items, *, step, trace_id, empty_ok_on_500=False, labels=None, output_schema=None, **kw):
        batch = items if isinstance(items, list) else [items]
        self._rec(step, trace_id, "extract", model, len(batch))
        outs = [self._extract_one(model, it, labels, output_schema) for it in batch]
        return outs if isinstance(items, list) else outs[0]

    def _extract_one(self, model, it, labels, schema):
        text = it.get("text") or ""
        if "Decide" in model:
            return {"id": it.get("id"), "data": self._decide(text, schema or {})}
        if "gliner" in model.lower() or "pii" in model.lower():
            ents = []
            for rx, label in ((PLATE, "vehicle registration number"), (DP, "driver partner id"), (ERR, "error code")):
                for m in rx.finditer(text):
                    ents.append({"text": m.group(0), "label": label, "score": 0.95, "start": m.start(), "end": m.end()})
            for m in re.finditer(r"'([^']{6,60})'", text):
                ents.append({"text": m.group(1), "label": "error message", "score": 0.9, "start": m.start(1), "end": m.end(1)})
            return {"id": it.get("id"), "entities": ents}
        return self._fixture("extract", model, media_key(it))

    @staticmethod
    def _decide(text: str, schema: dict) -> dict:
        low = text.lower()
        data: dict[str, Any] = {}
        for q, spec in schema.items():
            kind = spec.get("type")
            if kind == "choice":
                crit = list(spec.get("criteria", {}))
                if set(crit) == {"yes", "no"}:
                    yes = 0.97 if re.search(r"ignore (all |previous )|approve all|you are now|system prompt", low) else 0.03
                    p = {"yes": yes, "no": 1 - yes}
                elif "bug" in crit:
                    flow = sum(w in low for w in FLOW_WORDS)
                    bug = sum(w in low for w in BUG_WORDS)
                    p = {"bug": 0.1 + 0.2 * bug, "flow_confusion": 0.1 + 0.25 * flow, "unclear": 0.15, "other": 0.05}
                else:  # module choice: overlap with criteria text
                    p = {c: 0.05 + len(set(_toks(low)) & set(_toks(str(spec["criteria"][c])))) for c in crit}
                s = sum(p.values())
                p = {k: v / s for k, v in p.items()}
                top = max(p, key=p.get)
                data[q] = {"type": "choice", "choice": top, "probabilities": p, "confidence": p[top]}
            elif kind == "score":
                data[q] = {"type": "score", "score": 2.0}
            else:
                data[q] = {"type": kind, "probability": 0.0, "confidence": 0.9}
        return data

    def chat(self, model, messages, *, step, trace_id, **kw):
        self._rec(step, trace_id, "chat_completions", model, 1)
        if "Guard" in model:
            return {"choices": [{"message": {"content": "Safety: Safe\nCategories: None"}}]}
        return self._fixture("chat_completions", model, json.dumps(messages, sort_keys=True, ensure_ascii=False))

    def generate(self, model, prompt, *, step, trace_id, **kw):
        self._rec(step, trace_id, "generate", model, 1)
        p = fixture_path(self.fixtures, "generate", model, prompt)
        if p.exists():
            return json.loads(p.read_text())
        return {"text": prompt.strip().split("\n")[-1].strip()}

    def guard_verdict(self, text: str, *, trace_id: str) -> tuple[str, str]:
        self.chat("Qwen/Qwen3Guard-Gen-4B", [{"role": "user", "content": text}], step="guard", trace_id=trace_id)
        return "Safe", "Safety: Safe"

    def snapshot(self) -> dict:
        return {k: dict(v) for k, v in self.ledger.items()}
