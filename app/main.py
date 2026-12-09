"""GaadiDesk app: webhook in, worker loop, decision pipeline, ops UI and JSON API.

    uv run uvicorn app.main:app --port 8000      (or: make dev, which also starts the mocks and the simulator)

Everything is composed in create_app() so tests can inject fakes (FakeSIE, FakeAdapter, in-process mocks)."""

from __future__ import annotations

import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import yaml
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response

from app.agent.pipeline import Pipeline
from app.agent.trace import Tracer
from app.channels.webhook import make_webhook_router
from app.channels.whatsapp_cloud import WhatsAppCloudAdapter
from app.clients.portal import PortalClient
from app.clients.ticketing import TicketingClient
from app.contracts.schemas import ARMS
from app.conversation.service import ConversationService
from app.db import open_db
from app.kb.search import KnowledgeBase
from app.maintenance import purge_expired_media
from app.policy.approvals import ActionNotFound, AlreadyDecided, ApprovalService, NotApprover
from app.policy.reply_guard import ReplyGuard
from app.policy.rules import RuleEngine
from app.settings import Settings, get_settings
from app.sie.client import SIEFatal

log = logging.getLogger("gaadidesk.main")
UI = Path(__file__).parent / "ui" / "static" / "index.html"
MAX_FAILURES = 3
PURGE_EVERY_S = 3600


def _yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text()) or {}


class Runtime:
    """Mutable process state shared by the worker and the API."""

    def __init__(self, settings: Settings):
        self.arm = settings.ablation_arm
        self.sie_state = "ok"  # ok | fatal
        self.paused_until = 0.0


class Worker(threading.Thread):
    def __init__(self, svc: ConversationService, pipeline: Pipeline, rt: Runtime, workers: int = 3):
        super().__init__(daemon=True, name="gaadidesk-worker")
        self.svc, self.pipeline, self.rt = svc, pipeline, rt
        self.wake, self.stop_flag = threading.Event(), threading.Event()
        self.pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="incident")

    def run(self) -> None:
        self.svc.recover_stuck(older_than_s=0)  # anything PROCESSING at boot is a leftover of the last process
        last_recover = time.time()
        last_purge = 0.0  # run once at boot, then hourly
        while not self.stop_flag.is_set():
            self.wake.wait(timeout=0.7)
            self.wake.clear()
            try:
                if time.time() - last_recover > 30:
                    self.svc.recover_stuck()
                    last_recover = time.time()
                if time.time() - last_purge > PURGE_EVERY_S:
                    last_purge = time.time()
                    purge_expired_media(self.svc.db, self.svc.s, self.svc.now())
                if time.time() < self.rt.paused_until:
                    continue
                for iid in self.svc.due_incidents():
                    if self.svc.claim(iid):
                        self.pool.submit(self._one, iid)
            except Exception:  # noqa: BLE001  the loop must survive anything
                log.exception("worker loop error")

    def _requeue(self, iid: str, delay_s: float) -> None:
        now = self.svc.now()
        self.svc.db.execute("UPDATE incidents SET status='BUFFERING', flush_at=?, updated_at=? WHERE incident_id=?",
                            ((now + timedelta(seconds=delay_s)).isoformat(), now.isoformat(), iid))

    def _one(self, iid: str) -> None:
        try:
            self.pipeline.process(iid)
        except SIEFatal as exc:
            log.error("SIE fatal on %s: %s", iid, exc)
            self.rt.sie_state, self.rt.paused_until = "fatal", time.time() + 30
            self._requeue(iid, 30)
        except Exception as exc:  # noqa: BLE001
            n = int((self.svc.load_output(iid, "__failures__") or {}).get("n", 0)) + 1
            self.svc.save_output(iid, "__failures__", {"n": n, "last": repr(exc)[:200]})
            log.exception("incident %s failed (%d/%d)", iid, n, MAX_FAILURES)
            if n < MAX_FAILURES:
                self._requeue(iid, 5 * n)
            else:
                self.pipeline.fail_safe(iid, exc)
        else:
            if self.rt.sie_state == "fatal":
                self.rt.sie_state = "ok"


def create_app(settings: Settings | None = None, *, sie=None, portal=None, ticketing=None, adapter=None, planner=None,
               start_worker: bool = True) -> FastAPI:
    s = settings or get_settings()
    cfg = Path(s.config_dir)
    modules_cfg, rules_cfg, approvers_cfg = _yaml(cfg / "modules.yaml"), _yaml(cfg / "rules.yaml"), _yaml(cfg / "approvers.yaml")
    db = open_db(s.db_path)
    tracer = Tracer(db, s.trace_dir)
    if sie is None:
        if s.sie_fake:
            from app.sie.fake import FakeSIE

            sie = FakeSIE(sink=tracer.sie_sink)
        else:
            from app.sie.client import TracedSIE

            sie = TracedSIE(sink=tracer.sie_sink)
    portal = portal or PortalClient()
    ticketing = ticketing or TicketingClient()
    adapter = adapter or WhatsAppCloudAdapter(s)
    svc = ConversationService(db, adapter, s)
    kb = KnowledgeBase(sie, sops_dir=s.sops_dir, index_dir=s.index_dir, thresholds=rules_cfg.get("thresholds", {}))
    approvals = ApprovalService(db, portal, approvers_cfg)
    rules = RuleEngine(rules_cfg, modules_cfg)
    rt = Runtime(s)
    pipeline = Pipeline(service=svc, sie=sie, tracer=tracer, kb=kb, portal=portal, ticketing=ticketing, approvals=approvals,
                        rules=rules, guard=ReplyGuard(sie), settings=s, modules_cfg=modules_cfg, rules_cfg=rules_cfg,
                        arm_getter=lambda: rt.arm, planner=planner)
    worker = Worker(svc, pipeline, rt)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        threading.Thread(target=_load_kb, daemon=True).start()
        if start_worker:
            worker.start()
        yield
        worker.stop_flag.set()

    def _load_kb() -> None:
        try:
            log.info("knowledge base: %s", kb.load())
        except Exception:  # noqa: BLE001
            log.exception("knowledge base failed to load; SOP answers fall back to handoff")

    app = FastAPI(title="GaadiDesk", lifespan=lifespan)
    app.state.pipeline, app.state.svc, app.state.rt, app.state.worker = pipeline, svc, rt, worker
    app.state.db, app.state.tracer, app.state.approvals, app.state.sie = db, tracer, approvals, sie
    app.state.kb, app.state.portal, app.state.ticketing = kb, portal, ticketing
    app.include_router(make_webhook_router(adapter, svc, on_ingested=lambda ids: worker.wake.set()))

    # ------------------------------------------------------------------ helpers
    def record_of(iid: str) -> dict | None:
        r = db.one("SELECT record_json FROM decision_records WHERE incident_id=?", (iid,))
        return json.loads(r["record_json"]) if r else None

    def row(inc: dict) -> dict:
        rec = record_of(inc["incident_id"]) or {}
        dec = rec.get("decision") or {}
        arm = (svc.load_output(inc["incident_id"], "ARM") or {}).get("arm")
        return {
            "incident_id": inc["incident_id"], "status": inc["status"], "state": inc["state"], "chat_id": inc["chat_id"],
            "sender": inc.get("sender_name") or inc["sender_id"], "first_text_masked": inc.get("first_text_masked", ""),
            "formats": [i["format"] for i in rec.get("inputs", [])], "language": rec.get("language") or inc.get("language"),
            "rule_id": dec.get("rule_id"), "action": dec.get("action"), "risk_tier": dec.get("risk_tier"),
            "ticket_id": (rec.get("ticket") or {}).get("ticket_id"), "arm": arm, "created_at": inc["created_at"],
            "possible_duplicate_of": inc.get("possible_duplicate_of")}

    def notify_decision(pa) -> None:
        """Approve/reject from the UI: tell the group (the notice passes ReplyGuard), quoting the request, close the
        original incident and write an APPROVAL_UI DecisionRecord (Pipeline.notify_ui_decision)."""
        try:
            pipeline.notify_ui_decision(pa)
        except Exception:  # noqa: BLE001
            log.exception("could not notify the group about %s", pa.action_id)

    # ------------------------------------------------------------------ routes
    @app.get("/healthz")
    def healthz():
        def probe(fn) -> str:
            try:
                fn()
                return "ok"
            except Exception:  # noqa: BLE001
                return "down"
        return {"sie": "fake" if getattr(sie, "is_fake", False) else rt.sie_state,
                "portal": probe(lambda: portal.error_codes()), "ticketing": probe(lambda: ticketing.pods()), "arm": rt.arm,
                "kb_chunks": len(kb.chunks), "time": datetime.now(UTC).isoformat()}

    @app.get("/")
    @app.get("/ui")
    def ui():
        return FileResponse(UI)

    @app.get("/api/incidents")
    def incidents(limit: int = 50, status: str | None = None):
        return [row(i) for i in svc.list_incidents(status=status, limit=limit)]

    @app.get("/api/incidents/{iid}")
    def incident(iid: str):
        try:
            inc = svc.incident(iid)
        except KeyError:
            raise HTTPException(404, "unknown incident") from None
        msgs = [{"wamid": m.wamid, "sender_id": m.sender_id, "sender_name": m.sender_name, "type": m.type.value,
                 "text": m.text or (m.media.caption if m.media else None), "ts": m.ts.isoformat(),
                 "media": ({"asset_id": m.media.asset_id, "mime": m.media.mime_type, "derived_by": m.media.derived_by,
                            "derived_status": m.media.derive_status} if m.media else None)} for m in svc.messages(iid)]
        return {"incident": inc, "messages": msgs, "decision_record": record_of(iid)}

    @app.get("/api/traces/{iid}")
    def trace(iid: str):
        return tracer.events(iid)

    @app.get("/api/sie/ledger")
    def ledger():
        snap = sie.snapshot()
        totals = {"calls": sum(v["calls"] for v in snap.values()), "ms": sum(v["ms"] for v in snap.values()),
                  "credits": sum(v["credits"] for v in snap.values())}
        return {"totals": totals, "models": snap}

    @app.get("/api/approvals")
    def list_approvals(status: str | None = None):
        return [a.model_dump(mode="json") for a in reversed(approvals.list(status=status))]

    # Approve / reject and /media need OPS_TOKEN. Unset, or left at the default in app/settings.py (in the repo, so no
    # secret), there is no usable token and every request is refused until OPS_TOKEN is set in .env.
    ops_secret = s.ops_token if s.ops_token != Settings.model_fields["ops_token"].default else ""
    if not ops_secret:
        log.warning("OPS_TOKEN is %s: approve / reject from the ops console and /media answer 401 until you set OPS_TOKEN"
                    " in .env and restart the agent", "the public default from app/settings.py" if s.ops_token else "empty")

    def _require_ops_token(x_ops_token: str | None) -> None:
        """X-Ops-Token check for approve, reject and /media. Constant-time compare; fails closed without a usable token."""
        import hmac
        if not ops_secret or not x_ops_token or not hmac.compare_digest(x_ops_token.encode(), ops_secret.encode()):
            raise HTTPException(401, "ops token required")

    def _decide(action_id: str, op: str, body: dict):
        who = body.get("approver_id", "")
        try:
            pa = (approvals.approve(action_id, who, body.get("note")) if op == "approve"
                  else approvals.reject(action_id, who, body.get("reason")))
        except NotApprover as exc:
            raise HTTPException(403, str(exc)) from None
        except AlreadyDecided as exc:
            raise HTTPException(409, str(exc)) from None
        except ActionNotFound:
            raise HTTPException(404, "unknown action") from None
        notify_decision(pa)
        return pa.model_dump(mode="json")

    @app.post("/api/approvals/{action_id}/approve")
    async def approve(action_id: str, request: Request, x_ops_token: str | None = Header(default=None)):
        _require_ops_token(x_ops_token)
        return _decide(action_id, "approve", await _json(request))

    @app.post("/api/approvals/{action_id}/reject")
    async def reject(action_id: str, request: Request, x_ops_token: str | None = Header(default=None)):
        _require_ops_token(x_ops_token)
        return _decide(action_id, "reject", await _json(request))

    @app.get("/api/tickets")
    def tickets():
        try:
            return [t.model_dump(mode="json") for t in ticketing.list()]
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(502, f"ticketing unavailable: {exc}") from None

    @app.get("/api/ablation")
    def get_arm():
        return {"arm": rt.arm, "arms": list(ARMS)}

    @app.post("/api/ablation")
    async def set_arm(request: Request):
        arm = (await _json(request)).get("arm")
        if arm not in ARMS:
            raise HTTPException(422, f"arm must be one of {list(ARMS)}")
        rt.arm = arm
        return {"arm": rt.arm}

    @app.get("/media/{asset_id}")
    def media(asset_id: str, x_ops_token: str | None = Header(default=None)):
        _require_ops_token(x_ops_token)  # raw uploads (licence or Aadhaar photos, invoices): never the public default
        r = db.one("SELECT local_path, mime_type FROM media_assets WHERE asset_id=?", (asset_id,))
        if not r or not r["local_path"] or not Path(r["local_path"]).exists():
            raise HTTPException(404, "no such media (or purged)")
        return Response(Path(r["local_path"]).read_bytes(), media_type=r["mime_type"])

    @app.exception_handler(HTTPException)
    async def _http_err(_req, exc: HTTPException):
        return JSONResponse({"error": exc.detail}, status_code=exc.status_code)

    return app


async def _json(request: Request) -> dict:
    try:
        body = await request.json()
        return body if isinstance(body, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def __getattr__(name: str):  # `uvicorn app.main:app` builds the app lazily so imports stay cheap in tests
    if name == "app":
        global app
        app = create_app()
        return app
    raise AttributeError(name)
