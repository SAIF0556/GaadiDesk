"""Mock ticketing HTTP API (spec 8.3): pods, tickets with dedupe_key de-duplication, comments."""

from __future__ import annotations

import json
from pathlib import Path

import yaml
from fastapi import APIRouter, Header, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from mocks.portal.store import now
from mocks.ticketing.store import TicketStore

MODULES_YAML = Path(__file__).resolve().parents[2] / "config" / "modules.yaml"
OPEN_STATUSES = ("open", "in_progress")


class TicketIn(BaseModel):
    ticket_id: str | None = None
    pod: str
    module: str
    title: str
    summary_masked: str
    severity: str = "normal"
    dedupe_key: str
    entity_refs: list[str] = Field(default_factory=list)
    error_code: str | None = None
    evidence: list[dict] = Field(default_factory=list)
    reporters: list[str] = Field(default_factory=list)
    portal_snapshot: dict = Field(default_factory=dict)
    source_incident_ids: list[str] = Field(default_factory=list)
    status: str = "open"


class PatchIn(BaseModel):
    status: str


class CommentIn(BaseModel):
    author: str
    body_masked: str
    evidence: list[dict] = Field(default_factory=list)
    reporter: str | None = None


def load_pods(path: Path = MODULES_YAML) -> dict[str, dict]:
    """pod -> {prefix, modules[]} read from config/modules.yaml (single source of truth), plus the fallback pod."""
    cfg = yaml.safe_load(path.read_text())
    pods: dict[str, dict] = {}
    for name, m in cfg["modules"].items():
        p = pods.setdefault(m["pod"], {"pod": m["pod"], "prefix": m["pod_prefix"], "modules": []})
        p["modules"].append(name)
    pods.setdefault(cfg["fallback_pod"], {"pod": cfg["fallback_pod"], "prefix": cfg["fallback_pod_prefix"], "modules": [cfg["fallback_module"]]})
    return pods


def _union(a: list, b: list) -> list:
    out = list(a)
    for x in b:
        if x not in out:
            out.append(x)
    return out


def make_ticketing_router(store: TicketStore, pods: dict[str, dict] | None = None) -> APIRouter:
    r = APIRouter(prefix="/ticketing", tags=["ticketing"])
    pods = pods or load_pods()

    def _404(ticket_id: str) -> HTTPException:
        return HTTPException(404, detail={"code": "TICKET_NOT_FOUND", "message": f"no ticket {ticket_id}"})

    @r.get("/pods")
    def list_pods():
        out = []
        for p in pods.values():
            n = store.one("SELECT COUNT(*) AS n FROM tickets WHERE pod=? AND status IN ('open','in_progress')", (p["pod"],))["n"]
            out.append({**p, "open_tickets": n})
        return out

    @r.post("/tickets")
    def create(body: TicketIn, idempotency_key: str | None = Header(default=None)):
        if body.pod not in pods:
            raise HTTPException(422, detail={"code": "UNKNOWN_POD", "message": f"unknown pod {body.pod}"})
        with store.tx():
            if idempotency_key:
                seen = store.replay(idempotency_key, "/ticketing/tickets")
                if seen:
                    return JSONResponse(seen[1], status_code=seen[0], headers={"Idempotent-Replay": "true"})
            existing = store.one(f"SELECT ticket_id FROM tickets WHERE dedupe_key=? AND status IN ({','.join('?' * len(OPEN_STATUSES))}) "
                                 "ORDER BY created_at LIMIT 1", (body.dedupe_key, *OPEN_STATUSES))
            if existing:  # same problem already open: fold this report into it rather than opening a second ticket
                cur = store.hydrate(store.one("SELECT * FROM tickets WHERE ticket_id=?", (existing["ticket_id"],)))
                store.update_json(existing["ticket_id"],
                                  reporters=_union(cur["reporters"], body.reporters),
                                  evidence=cur["evidence"] + body.evidence,
                                  source_incident_ids=_union(cur["source_incident_ids"], body.source_incident_ids),
                                  entity_refs=_union(cur["entity_refs"], body.entity_refs))
                resp, code = {"ticket": store.get(existing["ticket_id"]), "deduped": True}, 200
            else:
                tid = store.next_id(pods[body.pod]["prefix"])
                store.insert(tid, body.model_dump())
                resp, code = {"ticket": store.get(tid), "deduped": False}, 201
            if idempotency_key:
                store.remember(idempotency_key, "/ticketing/tickets", code, resp)
            return JSONResponse(resp, status_code=code)

    @r.get("/tickets")
    def list_tickets(pod: str | None = None, status: str | None = None, dedupe_key: str | None = None, limit: int = Query(200, ge=1, le=1000)):
        sql, args = "SELECT ticket_id FROM tickets WHERE 1=1", []
        for col, val in (("pod", pod), ("status", status), ("dedupe_key", dedupe_key)):
            if val:
                sql += f" AND {col}=?"
                args.append(val)
        ids = [row["ticket_id"] for row in store.query(sql + " ORDER BY created_at DESC, ticket_id DESC LIMIT ?", (*args, limit))]
        return [store.get(i) for i in ids]

    @r.get("/tickets/{ticket_id}")
    def get_ticket(ticket_id: str):
        t = store.get(ticket_id)
        if t is None:
            raise _404(ticket_id)
        return t

    @r.patch("/tickets/{ticket_id}")
    def patch_ticket(ticket_id: str, body: PatchIn):
        if body.status not in ("open", "in_progress", "resolved", "closed"):
            raise HTTPException(422, detail={"code": "BAD_STATUS", "message": body.status})
        if store.get(ticket_id) is None:
            raise _404(ticket_id)
        store.update_json(ticket_id.upper(), status=body.status)
        return store.get(ticket_id)

    @r.post("/tickets/{ticket_id}/comments")
    def comment(ticket_id: str, body: CommentIn):
        t = store.get(ticket_id)
        if t is None:
            raise _404(ticket_id)
        with store.tx():
            store.execute("INSERT INTO comments(ticket_id, author, body_masked, evidence, reporter, created_at) VALUES(?,?,?,?,?,?)",
                          (t["ticket_id"], body.author, body.body_masked, json.dumps(body.evidence, ensure_ascii=False), body.reporter, now()))
            cols = {}
            if body.reporter and body.reporter not in t["reporters"]:
                cols["reporters"] = t["reporters"] + [body.reporter]
            if body.evidence:
                cols["evidence"] = t["evidence"] + body.evidence
            store.update_json(t["ticket_id"], **cols) if cols else store.execute(
                "UPDATE tickets SET updated_at=? WHERE ticket_id=?", (now(), t["ticket_id"]))
        return store.get(ticket_id)

    return r
