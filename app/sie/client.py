"""Single choke point for every SIE call: retries, call ledger, trace events, safe failure.

Rules:
- Every call site passes `step` (state-machine name) and `trace_id` (incident id).
- Transient errors (429/5xx/timeouts/cold start) retry with Retry-After; fatal ones raise SIEFatal.
- A failed or empty guard verdict is NEVER treated as safe (see guard_verdict()).
- gliner2's HTTP 500 "...conserved billing settlement" means "nothing found" on Serverless.
"""

from __future__ import annotations

import logging
import re
import threading
import time
import uuid
from dataclasses import asdict, dataclass
from typing import Any
from collections.abc import Callable

log = logging.getLogger("gaadidesk.sie")

TRANSIENT_STATUS = {408, 425, 429, 500, 502, 503, 504}
FATAL_HINTS = ("invalid api key", "unauthorized", "forbidden", "insufficient credit", "no credits",
               "unknown model", "model not found", "not available in region")
EMPTY_EXTRACT_HINT = "conserved billing settlement"
GUARD_RE = re.compile(r"Safety:\s*(Safe|Unsafe|Controversial)")
GUARD_MODEL = "Qwen/Qwen3Guard-Gen-4B"


class SIEFatal(RuntimeError):
    """Bad key, no credits, unknown model: stop and show a banner; retrying won't help."""


class SIEUnavailable(RuntimeError):
    """Transient failures exhausted retries; caller must use its fallback."""


@dataclass
class SIECall:
    call_id: str
    trace_id: str
    step: str
    primitive: str  # encode | score | extract | chat_completions | generate
    model: str
    n_items: int
    started_at: float
    latency_ms: float = 0.0
    server_ms: float | None = None
    request_id: str | None = None
    credits: float | None = None
    served_by: str | None = None
    attempts: int = 1
    status: str = "ok"  # ok | empty | error | fatal
    error: str | None = None
    summary: str = ""  # short output summary filled by callers via note()


def _status_of(exc: BaseException) -> int | None:
    for attr in ("status_code", "status"):
        v = getattr(exc, attr, None)
        if isinstance(v, int):
            return v
    resp = getattr(exc, "response", None)
    v = getattr(resp, "status_code", None)
    return v if isinstance(v, int) else None


def _retry_after_s(exc: BaseException, default: float) -> float:
    resp = getattr(exc, "response", None)
    headers = getattr(resp, "headers", None) or getattr(exc, "headers", None) or {}
    try:
        return min(60.0, float(headers.get("Retry-After") or headers.get("retry-after")))
    except (TypeError, ValueError, AttributeError):
        return default


def _meta(result: Any) -> dict:
    """Request metadata the SDK attaches. Verified shape on Serverless: result['request'] =
    {id, credits_debited, usage{credits_charged,...}, served_by}. For lists we read the first item
    (every item of one request carries the same request block)."""
    first = result[0] if isinstance(result, list) and result else result
    if not isinstance(first, dict):
        return {}
    req = first.get("request") or {}
    usage = req.get("usage") or first.get("usage") or {}
    credits = req.get("credits_debited", usage.get("credits_charged"))
    try:
        credits = float(credits) if credits is not None else None
    except (TypeError, ValueError):
        credits = None
    return {"request_id": req.get("id"), "credits": credits, "served_by": req.get("served_by"),
            "server_ms": (first.get("timing") or {}).get("total_ms")}


class TracedSIE:
    """Wraps sie_sdk.SIEClient. Use one instance per process (thread-safe ledger)."""

    is_fake = False

    def __init__(self, sink: Callable[[SIECall], None] | None = None, *, api_key: str | None = None,
                 base_url: str | None = None, timeout_s: float = 300, max_attempts: int = 4, gen_concurrency: int = 3):
        from sie_sdk import SIEClient

        from app.settings import get_settings

        s = get_settings()
        self.client = SIEClient(api_key=api_key or s.sie_api_key, base_url=base_url or s.sie_base_url, timeout_s=timeout_s)
        self.sink = sink or (lambda c: log.info("sie_call %s", asdict(c)))
        self.max_attempts = max_attempts
        self._gen_slots = threading.BoundedSemaphore(gen_concurrency)  # 4 in flight per key max
        self._lock = threading.Lock()
        self.ledger: dict[str, dict[str, float]] = {}  # model -> {calls, credits, ms}

    # ---------- core ----------
    def _call(self, *, step: str, trace_id: str, primitive: str, model: str, n_items: int,
              fn: Callable[[], Any], empty_ok_on_500: bool = False) -> Any:
        rec = SIECall(call_id=uuid.uuid4().hex[:12], trace_id=trace_id, step=step, primitive=primitive,
                      model=model, n_items=n_items, started_at=time.time())
        delay = 2.0
        try:
            for attempt in range(1, self.max_attempts + 1):
                rec.attempts = attempt
                t0 = time.perf_counter()
                try:
                    result = fn()
                    rec.latency_ms = (time.perf_counter() - t0) * 1000
                    rec.__dict__.update({k: v for k, v in _meta(result).items() if v is not None})
                    return result
                except Exception as exc:  # SDK exception classes are not pinned here
                    rec.latency_ms = (time.perf_counter() - t0) * 1000
                    msg, status = str(exc), _status_of(exc)
                    if empty_ok_on_500 and EMPTY_EXTRACT_HINT in msg.lower():
                        rec.status = "empty"
                        return None
                    if any(h in msg.lower() for h in FATAL_HINTS) or status in (401, 402, 403, 404):
                        rec.status, rec.error = "fatal", msg[:300]
                        raise SIEFatal(f"{model}: {msg}") from exc
                    transient = status in TRANSIENT_STATUS or status is None  # timeouts / connection errors
                    if not transient or attempt == self.max_attempts:
                        rec.status, rec.error = "error", msg[:300]
                        raise SIEUnavailable(f"{model}: {msg}") from exc
                    wait = _retry_after_s(exc, delay)
                    log.warning("SIE %s %s transient (%s), retry in %.1fs", primitive, model, status, wait)
                    time.sleep(wait)
                    delay = min(delay * 2, 30.0)
        finally:
            with self._lock:
                m = self.ledger.setdefault(model, {"calls": 0, "credits": 0.0, "ms": 0.0})
                m["calls"] += 1
                m["credits"] += float(rec.credits or 0)
                m["ms"] += rec.latency_ms
            self.sink(rec)

    # ---------- primitives (signatures mirror sie_sdk) ----------
    def encode(self, model: str, items: list, *, step: str, trace_id: str, **kw):
        return self._call(step=step, trace_id=trace_id, primitive="encode", model=model, n_items=len(items),
                          fn=lambda: self.client.encode(model, items, provision_timeout_s=240, **kw))

    def score(self, model: str, query, items: list, *, step: str, trace_id: str, **kw):
        return self._call(step=step, trace_id=trace_id, primitive="score", model=model, n_items=len(items),
                          fn=lambda: self.client.score(model, query, items, provision_timeout_s=240, **kw))

    def extract(self, model: str, items, *, step: str, trace_id: str, empty_ok_on_500: bool = False, **kw):
        n = len(items) if isinstance(items, list) else 1
        return self._call(step=step, trace_id=trace_id, primitive="extract", model=model, n_items=n,
                          fn=lambda: self.client.extract(model, items, provision_timeout_s=240, **kw),
                          empty_ok_on_500=empty_ok_on_500)

    def chat(self, model: str, messages: list[dict], *, step: str, trace_id: str, **kw):
        with self._gen_slots:
            return self._call(step=step, trace_id=trace_id, primitive="chat_completions", model=model, n_items=1,
                              fn=lambda: self.client.chat_completions(model, messages, provision_timeout_s=240, **kw))

    def generate(self, model: str, prompt: str, *, step: str, trace_id: str, **kw):
        with self._gen_slots:
            return self._call(step=step, trace_id=trace_id, primitive="generate", model=model, n_items=1,
                              fn=lambda: self.client.generate(model, prompt, provision_timeout_s=240, **kw))

    # ---------- helpers with safety semantics ----------
    def guard_verdict(self, text: str, *, trace_id: str) -> tuple[str, str]:
        """Returns (verdict, detail). verdict in {"Safe","Unsafe","Controversial","invalid_guard_verdict"}.
        Anything except an explicit "Safe" must be handled as NOT safe by the caller."""
        try:
            ans = self.chat(GUARD_MODEL, [{"role": "user", "content": text}], step="guard", trace_id=trace_id,
                            max_completion_tokens=64, temperature=0)
            content = ((ans or {}).get("choices") or [{}])[0].get("message", {}).get("content") or ""
            m = GUARD_RE.search(content)
            return (m.group(1), content[:200]) if m else ("invalid_guard_verdict", content[:200])
        except (SIEUnavailable, SIEFatal) as exc:
            return "invalid_guard_verdict", str(exc)[:200]

    def snapshot(self) -> dict:
        with self._lock:
            return {k: dict(v) for k, v in self.ledger.items()}
