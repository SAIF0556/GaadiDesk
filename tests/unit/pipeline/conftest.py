"""Offline pipeline harness: the real Pipeline with FakeSIE, the in-memory mock portal and ticketing, FakeAdapter and a
stub planner. Everything lives under pytest's tmp_path (no developer state is touched)."""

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
from app.contracts.schemas import InboundMessage, MediaAsset, MsgType, Plan
from app.conversation.service import ConversationService
from app.db import Database
from app.kb.search import KnowledgeBase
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


def no_planner(*_a, **_k):
    return None, "rules", []


def plan_factory(**kw):
    def _planner(sie, ev, tools, *, trace_id, rule_hint=None):
        return Plan(**kw), "stub", []
    return _planner


class World:
    def __init__(self, tmp: Path, index_dir: Path, planner=None):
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
        tc = TestClient(mocks)
        self.portal = PortalClient("http://mocks/portal", client=tc)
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
                             ticketing=self.ticketing, approvals=self.approvals, rules=self.rules, guard=ReplyGuard(self.sie),
                             settings=self.s, modules_cfg=self.modules_cfg, rules_cfg=self.rules_cfg,
                             arm_getter=lambda: "full", planner=planner or no_planner)
        self.n = 0

    def _run_due(self) -> None:
        self.t += timedelta(seconds=30)
        for iid in self.svc.due_incidents():
            if self.svc.claim(iid):
                self.pipe.process(iid)

    def _record_of(self, wamid: str) -> dict:
        row = self.db.one("SELECT incident_id FROM messages WHERE wamid=?", (wamid,))
        iid = row["incident_id"] if row else None
        r = self.db.one("SELECT record_json FROM decision_records WHERE incident_id=?", (iid,))
        rec = json.loads(r["record_json"]) if r else {}
        rec["_iid"] = iid
        return rec

    def say(self, who: str, text: str, reply_to: str | None = None) -> dict:
        """Ingest one text message, run every due incident; return the stored DecisionRecord of that message's incident."""
        self.n += 1
        bsuid, phone, name, role = PEOPLE[who]
        wamid = f"wamid.TEST.{self.n}"
        m = InboundMessage(provider="simulator", wamid=wamid, chat_id=GROUP, chat_type="group", sender_id=bsuid,
                           sender_phone=phone, sender_name=name, sender_role=role, ts=self.t, type=MsgType.text, text=text,
                           reply_to_wamid=reply_to)
        self.svc.ingest([m])
        self._run_due()
        return self._record_of(wamid)

    def send_media(self, who: str, *, data: bytes, mime: str, msg_type: MsgType, caption: str | None = None,
                   filename: str | None = None, is_voice: bool = False) -> dict:
        self.n += 1
        bsuid, phone, name, role = PEOPLE[who]
        wamid, media_id = f"wamid.TEST.{self.n}", f"MID-TEST-{self.n}"
        self.adapter.media[media_id] = (data, mime)
        m = InboundMessage(provider="simulator", wamid=wamid, chat_id=GROUP, chat_type="group", sender_id=bsuid,
                           sender_phone=phone, sender_name=name, sender_role=role, ts=self.t, type=msg_type,
                           media=MediaAsset(asset_id=f"A-test-{self.n}", provider_media_id=media_id, mime_type=mime,
                                            filename=filename, caption=caption, is_voice=is_voice))
        self.svc.ingest([m])
        self._run_due()
        return self._record_of(wamid)

    def sent_texts(self) -> list[dict]:
        return [s for s in self.adapter.sent if s["kind"] == "text"]

    def last_bot_wamid(self) -> str | None:
        texts = self.sent_texts()
        return texts[-1]["wamid"] if texts else None


@pytest.fixture(scope="session")
def kb_index_dir(tmp_path_factory) -> Path:
    return tmp_path_factory.mktemp("kb_index")


@pytest.fixture
def make_world(tmp_path, kb_index_dir):
    n = {"i": 0}

    def _make(planner=None) -> World:
        n["i"] += 1
        d = tmp_path / f"world{n['i']}"
        d.mkdir()
        return World(d, kb_index_dir, planner=planner)
    return _make


def text_layer_only(w: World) -> None:
    """FakeSIE has no docling: make the PDF reader fall back to the pypdfium2 text layer."""
    from app.sie.client import SIEUnavailable

    orig = w.sie.extract

    def extract(model, items, **kw):
        if model == "docling:ocr":
            raise SIEUnavailable("docling down (offline)")
        return orig(model, items, **kw)
    w.sie.extract = extract


def make_pdf(text: str) -> bytes:
    """A one-page PDF with a text layer (no OCR needed)."""
    stream = f"BT /F1 14 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offs = bytearray(b"%PDF-1.4\n"), []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    x = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offs)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, x)
    return bytes(out)
