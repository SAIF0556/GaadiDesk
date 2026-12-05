"""Read-only tool implementations handed to the planner. They never write: portal writes only happen through
ApprovalService after an approver says yes."""

from __future__ import annotations

from typing import Any
from collections.abc import Callable


def build_tools(*, kb, portal, ticketing, trace_id: str, arm: str = "full") -> dict[str, Callable[..., Any]]:
    def search_sop(query: str, module: str = "any") -> list[dict]:
        hits = kb.search(query, k=3, module=None if module in ("any", "", None) else module,
                         rerank=arm != "no_rerank", trace_id=trace_id)
        return [{"chunk_id": h.chunk_id, "title": h.title, "section": h.section, "rerank": h.rerank, "text": h.text[:700]} for h in hits]

    def lookup_vehicle(reg_canonical: str) -> dict:
        return portal.snapshot(vehicle=reg_canonical)

    def lookup_driver(dp_id: str) -> dict:
        return {"driver": portal.driver(dp_id), "onboarding": portal.onboarding(dp_id)}

    def get_error_code(code: str) -> dict:
        rec = portal.error_code(code)
        return rec.model_dump() if rec else {"error": f"unknown error code {code}"}

    def find_open_tickets(module: str, entity: str) -> list[dict]:
        out = []
        for t in ticketing.list(status="open"):
            if t.module == module and (not entity or entity in t.entity_refs):
                out.append({"ticket_id": t.ticket_id, "title": t.title, "pod": t.pod, "reporters": len(t.reporters)})
        return out[:5]

    return {"search_sop": search_sop, "lookup_vehicle": lookup_vehicle, "lookup_driver": lookup_driver,
            "get_error_code": get_error_code, "find_open_tickets": find_open_tickets}
