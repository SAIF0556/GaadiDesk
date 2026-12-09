"""Offline world for approval-by-chat tests: the real Pipeline and ApprovalService on FakeSIE, the in-memory mock portal
(seeded) and ticketing, FakeAdapter and a stub planner. Everything lives under pytest's tmp_path."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import yaml
from fastapi.testclient import TestClient

from app.agent.pipeline import Pipeline
from app.agent.trace import Tracer
from app.channels.fake import FakeAdapter
from app.clients.portal import PortalClient
from app.clients.ticketing import TicketingClient
from app.contracts.schemas import InboundMessage, MsgType, Plan
from app.conversation.service import ConversationService
from app.db import Database
from app.kb.search import KnowledgeBase
from app.policy import templates
from app.policy.approvals import ApprovalService
from app.policy.reply_guard import ReplyGuard
from app.policy.rules import RuleEngine
from app.settings import Settings
from app.sie.fake import FakeSIE
from mocks.data.seed import build_dataset
from mocks.main import create_app as create_mocks

REPO = Path(__file__).resolve().parents[3]
IST = ZoneInfo("Asia/Kolkata")
GROUP = "120363000000000001@g.us"
PEOPLE = {"ravi": ("IN.RAVI0001", "919800000011", "Ravi", "field_agent"),
          "sunita": ("IN.SUNI0002", "919800000012", "Sunita", "field_agent"),
          "neha": ("IN.NEHA0001", "919800000001", "Neha (Ops lead)", "approver")}


class SpyPortal(PortalClient):
    """The real portal client against the in-memory mock; records every write."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.writes: list[tuple] = []

    def assign(self, vehicle, dp_id, idempotency_key):
        self.writes.append(("assign", vehicle, dp_id))
        return super().assign(vehicle, dp_id, idempotency_key)

    def approve_work_order(self, wo_id, idempotency_key):
        self.writes.append(("approve_work_order", wo_id))
        return super().approve_work_order(wo_id, idempotency_key)

    def deactivate_driver(self, dp_id, idempotency_key):
        self.writes.append(("deactivate_driver", dp_id))
        return super().deactivate_driver(dp_id, idempotency_key)

    def deactivate_vehicle(self, reg, idempotency_key):
        self.writes.append(("deactivate_vehicle", reg))
        return super().deactivate_vehicle(reg, idempotency_key)


def no_planner(*_a, **_k):
    return None, "rules", []


def is_unclear_prompt(rec: dict, action_id: str) -> bool:
    """The reply is the approval_unclear template (in the reply's language) followed by the held action's
    'Ref <action_id>: ...' line, which binds a follow-up "approve" / "reject" to that one hold."""
    reply = rec.get("reply") or {}
    head, _, ref = (reply.get("text") or "").partition("\n")
    return head == templates.render("approval_unclear", reply.get("language") or "en") and ref.startswith(f"Ref {action_id}:")


def plan_factory(**kw):
    def _planner(sie, ev, tools, *, trace_id, rule_hint=None):
        return Plan(**kw), "stub", []
    return _planner


class World:
    def __init__(self, tmp: Path, index_dir: Path, planner=None, guard=None):
        self.tmp = tmp
        self.s = Settings(db_path=str(tmp / "agent.db"), media_dir=str(tmp / "media"), trace_dir=str(tmp / "traces"),
                          index_dir=str(index_dir), burst_quiet_s=8, sie_fake=True, _env_file=None)
        cfg = REPO / "config"
        self.modules_cfg = yaml.safe_load((cfg / "modules.yaml").read_text())
        self.rules_cfg = yaml.safe_load((cfg / "rules.yaml").read_text())
        self.approvers = yaml.safe_load((cfg / "approvers.yaml").read_text())
        self.db = Database(self.s.db_path)
        self.tracer = Tracer(self.db, self.s.trace_dir)
        self.sie = FakeSIE(sink=self.tracer.sie_sink)
        mocks = create_mocks(":memory:", ":memory:", auto_seed=False)
        mocks.state.portal.load(build_dataset())
        self.mocks = mocks
        tc = TestClient(mocks)
        self.portal = SpyPortal("http://mocks/portal", client=tc)
        self.ticketing = TicketingClient("http://mocks/ticketing", client=tc)
        self.adapter = FakeAdapter(approvers=self.approvers.get("approvers", []))
        self.t = datetime(2026, 12, 7, 10, 0, 0, tzinfo=IST)
        self.svc = ConversationService(self.db, self.adapter, self.s, clock=lambda: self.t, send_retry_sleep=0)
        self.kb = KnowledgeBase(self.sie, sops_dir=str(REPO / "data" / "sops"), index_dir=self.s.index_dir,
                                thresholds=self.rules_cfg.get("thresholds", {}))
        self.kb.load()
        self.approvals = ApprovalService(self.db, self.portal, self.approvers)
        self.rules = RuleEngine(self.rules_cfg, self.modules_cfg)
        self.pipe = Pipeline(service=self.svc, sie=self.sie, tracer=self.tracer, kb=self.kb, portal=self.portal,
                             ticketing=self.ticketing, approvals=self.approvals, rules=self.rules,
                             guard=guard or ReplyGuard(self.sie), settings=self.s, modules_cfg=self.modules_cfg,
                             rules_cfg=self.rules_cfg, arm_getter=lambda: "full", planner=planner or no_planner)
        self.n = 0

    def _ingest(self, who: str, text: str, reply_to: str | None = None) -> str:
        self.n += 1
        bsuid, phone, name, role = PEOPLE[who]
        wamid = f"wamid.APPROVALS.{self.n}"
        m = InboundMessage(provider="simulator", wamid=wamid, chat_id=GROUP, chat_type="group", sender_id=bsuid,
                           sender_phone=phone, sender_name=name, sender_role=role, ts=self.t, type=MsgType.text, text=text,
                           reply_to_wamid=reply_to)
        self.svc.ingest([m])
        return wamid

    def _run_due(self) -> None:
        self.t += timedelta(seconds=30)
        for iid in self.svc.due_incidents():
            if self.svc.claim(iid):
                self.pipe.process(iid)

    def say(self, who: str, text: str, reply_to: str | None = None) -> dict:
        """Ingest one text message, run every due incident; return the stored DecisionRecord of that message's incident
        (plus `_iid` and `_wamid`)."""
        wamid = self._ingest(who, text, reply_to)
        self._run_due()
        iid = self.incident_of(wamid)
        rec = self.record(iid) if iid else {}
        rec["_iid"], rec["_wamid"] = iid, wamid
        return rec

    def burst(self, who: str, *texts: str, gap_s: float = 3) -> list[str]:
        """Several messages from one sender a few seconds apart (inside the burst window, so one incident), then run
        every due incident. -> their wamids."""
        wamids = []
        for text in texts:
            wamids.append(self._ingest(who, text))
            self.t += timedelta(seconds=gap_s)
        self._run_due()
        return wamids

    def incident_of(self, wamid: str) -> str | None:
        row = self.db.one("SELECT incident_id FROM messages WHERE wamid=?", (wamid,))
        return row["incident_id"] if row else None

    def holds_of(self, iid: str | None) -> list:
        return [p for p in self.approvals.list() if p.incident_id == iid]

    def record(self, key: str) -> dict:
        r = self.db.one("SELECT record_json FROM decision_records WHERE incident_id=?", (key,))
        return json.loads(r["record_json"]) if r else {}

    def sent_texts(self) -> list[dict]:
        return [s for s in self.adapter.sent if s["kind"] == "text"]

    def last_bot_wamid(self) -> str | None:
        texts = self.sent_texts()
        return texts[-1]["wamid"] if texts else None

    def audit(self, prefix: str = "") -> list[dict]:
        return self.db.query("SELECT actor, event, ref_id, payload_json FROM audit_log WHERE event LIKE ? ORDER BY id",
                             (f"{prefix}%",))

    def guard_spans(self, trace_id: str) -> int:
        return sum(1 for e in self.tracer.events(trace_id) if e["step"] == "guard" and e["provider"] == "local")

    def hold_deactivation(self, who: str = "ravi", dp: str = "DP40218") -> dict:
        rec = self.say(who, f"{dp} ko deactivate kar do please")
        assert rec["pending_action"]["status"] == "PENDING", rec.get("decision")
        return rec


@pytest.fixture(scope="session")
def approvals_kb_index(tmp_path_factory) -> Path:
    return tmp_path_factory.mktemp("approvals_kb_index")


@pytest.fixture
def make_world(tmp_path, approvals_kb_index):
    n = {"i": 0}

    def _make(planner=None, guard=None) -> World:
        n["i"] += 1
        d = tmp_path / f"world{n['i']}"
        d.mkdir()
        return World(d, approvals_kb_index, planner=planner, guard=guard)
    return _make


@pytest.fixture
def world(make_world) -> World:
    return make_world()
