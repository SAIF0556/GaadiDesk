"""Trace sink: every SIE call and every local step becomes one TraceEvent row (SQLite) and one JSONL line.

`Tracer.sie_sink` is handed to TracedSIE; `Tracer.span()` wraps local steps (thread, normalise, match, rules, act...).
Summaries are masked and cut to 300 characters, so a trace never carries a phone or ID number."""

from __future__ import annotations

import json
import threading
import time
import uuid
from collections import defaultdict
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.contracts.schemas import TraceEvent
from app.db import Database, dumps
from app.ingest.redact import mask


def _clip(s: Any, n: int = 300) -> str:
    s = mask(str(s or ""))
    return s if len(s) <= n else s[: n - 1] + "…"


class SpanHandle:
    """Filled by the caller inside `with tracer.span(...) as sp:`."""

    def __init__(self) -> None:
        self.output = ""
        self.scores: dict[str, Any] = {}
        self.status = "ok"
        self.error: str | None = None
        self.model: str | None = None
        self.method: str | None = None

    def out(self, summary: str = "", **scores: Any) -> None:
        self.output = summary
        self.scores.update(scores)

    def degrade(self, why: str) -> None:
        self.status, self.error = "degraded", why


class Tracer:
    def __init__(self, db: Database, trace_dir: str | None = None):
        self.db = db
        self.dir = Path(trace_dir) if trace_dir else None
        if self.dir:
            self.dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._calls: dict[str, list[dict]] = defaultdict(list)
        self._timings: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))

    # ------------------------------------------------------------------ writing
    def emit(self, ev: TraceEvent) -> None:
        payload = ev.model_dump(mode="json")
        with self._lock:
            self._timings[ev.trace_id][ev.step] += ev.latency_ms
        try:
            self.db.execute(
                "INSERT OR REPLACE INTO trace_events(span_id, trace_id, parent_id, step, provider, model, method, ts_start,"
                " ts_end, latency_ms, request_id, credits, status, event_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (ev.span_id, ev.trace_id, ev.parent_id, ev.step, ev.provider, ev.model, ev.method, payload["ts_start"],
                 payload["ts_end"], ev.latency_ms, ev.request_id, ev.credits, ev.status, dumps(payload)))
            if self.dir:
                with (self.dir / f"{ev.trace_id}.jsonl").open("a", encoding="utf-8") as f:
                    f.write(json.dumps(payload, ensure_ascii=False) + "\n")
        except Exception:  # noqa: BLE001  tracing must never break a decision
            pass

    def sie_sink(self, call) -> None:
        """TracedSIE sink: one SIECall -> one TraceEvent."""
        start = datetime.fromtimestamp(call.started_at, UTC)
        end = datetime.fromtimestamp(call.started_at + call.latency_ms / 1000.0, UTC)
        status = {"ok": "ok", "empty": "empty"}.get(call.status, "error")
        self.emit(TraceEvent(
            trace_id=call.trace_id, span_id=call.call_id, ts_start=start, ts_end=end, latency_ms=round(call.latency_ms, 1),
            step=call.step, provider="sie", model=call.model, method=call.primitive, request_id=call.request_id,
            credits=call.credits, input_summary=f"{call.n_items} item(s)", output_summary=_clip(call.summary),
            scores={"attempts": call.attempts, "served_by": call.served_by, "server_ms": call.server_ms},
            status=status, error=call.error))
        with self._lock:
            self._calls[call.trace_id].append({
                "step": call.step, "primitive": call.primitive, "model": call.model, "latency_ms": round(call.latency_ms, 1),
                "request_id": call.request_id, "credits": call.credits, "status": call.status, "attempts": call.attempts})

    @contextmanager
    def span(self, trace_id: str, step: str, *, provider: str = "local", model: str | None = None, method: str | None = None,
             input_summary: str = ""):
        h = SpanHandle()
        h.model, h.method = model, method
        t0, p0 = datetime.now(UTC), time.perf_counter()
        try:
            yield h
        except Exception as exc:
            h.status, h.error = "error", f"{type(exc).__name__}: {exc}"[:200]
            raise
        finally:
            ms = (time.perf_counter() - p0) * 1000
            self.emit(TraceEvent(
                trace_id=trace_id, span_id="sp_" + uuid.uuid4().hex[:10], ts_start=t0, ts_end=datetime.now(UTC),
                latency_ms=round(ms, 1), step=step, provider=provider, model=h.model, method=h.method,
                input_summary=_clip(input_summary), output_summary=_clip(h.output), scores=h.scores, status=h.status,
                error=h.error))

    # ------------------------------------------------------------------ reading
    def calls_for(self, trace_id: str) -> list[dict]:
        with self._lock:
            return list(self._calls.get(trace_id, []))

    def timings_for(self, trace_id: str) -> dict[str, float]:
        with self._lock:
            return {k: round(v, 1) for k, v in self._timings.get(trace_id, {}).items()}

    def events(self, trace_id: str) -> list[dict]:
        rows = self.db.query("SELECT event_json FROM trace_events WHERE trace_id=? ORDER BY ts_start, rowid", (trace_id,))
        return [json.loads(r["event_json"]) for r in rows]

    def reset(self, trace_id: str) -> None:
        """Forget the in-memory call list for a re-run (DB rows stay: they are the history)."""
        with self._lock:
            self._calls.pop(trace_id, None)
            self._timings.pop(trace_id, None)
