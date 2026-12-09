"""Run one ablation arm over the 60 labelled messages and write eval/results/<run>/<arm>.json.

    uv run python eval/run_eval.py --arm full [--run latest] [--limit 10] [--workers 3]

Everything is in process except SIE (real calls): fresh mock Fleet Portal + ticketing databases on a private port, a fake
WhatsApp adapter, a fresh agent database. Each labelled message becomes its own incident (20 simulated minutes apart,
rotating senders as in the scenario file). Nothing from the labels is visible to the agent.
Arms: full | no_rerank | no_decide | no_ocr_fix | no_portal_rules | decide_on_gloss (see app.contracts.schemas.ARMS)."""

from __future__ import annotations

import argparse
import json
import mimetypes
import shutil
import socket
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import uvicorn  # noqa: E402
import yaml  # noqa: E402

from app.agent.pipeline import Pipeline  # noqa: E402
from app.agent.trace import Tracer  # noqa: E402
from app.channels.fake import FakeAdapter  # noqa: E402
from app.clients.portal import PortalClient  # noqa: E402
from app.clients.ticketing import TicketingClient  # noqa: E402
from app.contracts.schemas import ARMS, InboundMessage, MediaAsset, MsgType  # noqa: E402
from app.conversation.service import ConversationService  # noqa: E402
from app.db import open_db  # noqa: E402
from app.kb.search import KnowledgeBase  # noqa: E402
from app.policy.approvals import ApprovalService  # noqa: E402
from app.policy.reply_guard import ReplyGuard  # noqa: E402
from app.policy.rules import RuleEngine  # noqa: E402
from app.settings import Settings  # noqa: E402
from app.sie.client import TracedSIE  # noqa: E402
from eval.metrics import score_item, summarise  # noqa: E402
from eval.report import config_fingerprint  # noqa: E402

IST = ZoneInfo("Asia/Kolkata")
T0 = datetime(2026, 12, 7, 9, 0, 0, tzinfo=IST)
MEDIA_TYPES = {"image": MsgType.image, "document": MsgType.document, "audio": MsgType.audio}


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_mocks(tmp: Path) -> tuple[str, uvicorn.Server]:
    from mocks.main import create_app

    port = _free_port()
    app = create_app(str(tmp / "portal.db"), str(tmp / "ticketing.db"))
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.1)
    return f"http://127.0.0.1:{port}", server


def build_messages(scn: dict, base: Path, adapter: FakeAdapter, chat_id: str) -> list[tuple[dict, InboundMessage]]:
    out, ids = [], {}
    for i, spec in enumerate(scn["messages"]):
        p = scn["personas"][spec["from"]]
        wamid = f"wamid.EVAL.{spec['id']}"
        ids[spec["id"]] = wamid
        media, mtype = None, MsgType.text
        if spec.get("file"):
            path = (base / spec["file"]).resolve()
            mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            if path.suffix in (".ogg", ".opus"):
                mime = "audio/ogg"
            adapter.media[f"M-{spec['id']}"] = (path.read_bytes(), mime)
            mtype = MEDIA_TYPES[spec["type"]]
            media = MediaAsset(asset_id=f"A-{spec['id']}", provider_media_id=f"M-{spec['id']}", mime_type=mime,
                               caption=spec.get("caption"), is_voice=spec["type"] == "audio", filename=path.name)
        out.append((spec, InboundMessage(
            provider="simulator", wamid=wamid, chat_id=chat_id, chat_type="group", sender_id=p["bsuid"], sender_phone=p["phone"],
            sender_name=p["name"], sender_role=p.get("role", "field_agent"), ts=T0 + timedelta(minutes=20 * i), type=mtype,
            text=spec.get("text") if not media else None, media=media, reply_to_wamid=ids.get(spec.get("reply_to") or "", None))))
    return out


def run(arm: str, run_name: str, limit: int | None, workers: int, scenario: str) -> dict:
    config = config_fingerprint(arm)  # computed at start: the code and config this run decided with
    scn = json.loads((ROOT / scenario).read_text())
    labels = json.loads((ROOT / scenario.replace(".json", ".labels.json")).read_text())
    tmp = Path(tempfile.mkdtemp(prefix=f"gd_eval_{arm}_"))
    mock_url, server = start_mocks(tmp)
    s = Settings(db_path=str(tmp / "agent.db"), media_dir=str(tmp / "media"), trace_dir=str(tmp / "traces"),
                 burst_quiet_s=8, ablation_arm=arm, portal_base_url=f"{mock_url}/portal",
                 ticketing_base_url=f"{mock_url}/ticketing", agent_base_url="http://eval.local", _env_file=ROOT / ".env")
    cfg = Path(s.config_dir)
    modules_cfg, rules_cfg = yaml.safe_load((cfg / "modules.yaml").read_text()), yaml.safe_load((cfg / "rules.yaml").read_text())
    approvers = yaml.safe_load((cfg / "approvers.yaml").read_text())
    db = open_db(s.db_path)
    tracer = Tracer(db, s.trace_dir)
    sie = TracedSIE(sink=tracer.sie_sink)
    portal, ticketing = PortalClient(s.portal_base_url), TicketingClient(s.ticketing_base_url)
    adapter = FakeAdapter(approvers=approvers.get("approvers", []))
    clock = {"t": T0}
    svc = ConversationService(db, adapter, s, clock=lambda: clock["t"], send_retry_sleep=0)
    kb = KnowledgeBase(sie, sops_dir=s.sops_dir, index_dir=s.index_dir, thresholds=rules_cfg.get("thresholds", {}))
    kb.load()
    pipe = Pipeline(service=svc, sie=sie, tracer=tracer, kb=kb, portal=portal, ticketing=ticketing,
                    approvals=ApprovalService(db, portal, approvers), rules=RuleEngine(rules_cfg, modules_cfg),
                    guard=ReplyGuard(sie), settings=s, modules_cfg=modules_cfg, rules_cfg=rules_cfg, arm_getter=lambda: arm)
    pipe.keep_evidence = True
    chat_id = scn["chat"]["id"]
    msgs = build_messages(scn, (ROOT / scenario).parent, adapter, chat_id)
    if limit:
        msgs = msgs[:limit]
    wam2item: dict[str, str] = {}
    futures: dict[str, object] = {}
    errors: dict[str, str] = {}
    t_start = time.time()

    def work(item_id: str, iid: str):
        try:
            pipe.process(iid)
        except Exception as exc:  # noqa: BLE001
            errors[item_id] = f"{type(exc).__name__}: {exc}"[:300]

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for spec, m in msgs:
            clock["t"] = m.ts
            svc.ingest([m])
            wam2item[m.wamid] = spec["id"]
            clock["t"] = m.ts + timedelta(seconds=20)
            for iid in svc.due_incidents():
                if svc.claim(iid):
                    futures[spec["id"]] = pool.submit(work, spec["id"], iid)
            print(f"  queued {spec['id']} ({len(futures)}/{len(msgs)})", file=sys.stderr, flush=True)
        for f in futures.values():
            f.result()
    # map each labelled message to its incident record
    items = []
    for spec, m in msgs:
        row = db.one("SELECT incident_id FROM messages WHERE wamid=?", (m.wamid,))
        iid = row["incident_id"] if row else None
        rec = None
        if iid:
            r = db.one("SELECT record_json FROM decision_records WHERE incident_id=?", (iid,))
            rec = json.loads(r["record_json"]) if r else None
        label = labels.get(spec["id"]) or spec.get("expect") or {}
        scores = score_item(label, rec) if label else {}
        calls = (rec or {}).get("sie_calls", [])
        items.append({
            "id": spec["id"], "case": label.get("case"), "incident_id": iid, "label": label,
            "got": None if rec is None else {
                "action": rec["decision"]["action"], "rule_id": rec["decision"]["rule_id"], "explanation": rec["decision"]["explanation"],
                "kind": (rec.get("classification") or {}).get("kind"), "module": (rec.get("classification") or {}).get("module"),
                "language": rec.get("language"),
                "matches": [{"query": x["query"], "status": x["status"], "best": (x.get("best") or {}).get("id"),
                             "conf": (x.get("best") or {}).get("confidence")} for x in rec.get("match", [])],
                "sop_top": ((rec.get("sop") or {}).get("hits") or [{}])[0].get("sop_id"),
                "reply": (rec.get("reply") or {}).get("text")},
            "evidence": pipe.evidence_log.get(iid or ""),
            "scores": scores, "degraded": (rec or {}).get("degraded", []), "error": errors.get(spec["id"]),
            "latency_ms": (rec or {}).get("timings_ms", {}).get("total"), "sie_calls": len(calls),
            "credits": sum(c.get("credits") or 0 for c in calls)})
    summary = summarise(items)
    summary["wall_s"] = round(time.time() - t_start, 1)
    result = {"arm": arm, "run": run_name, "scenario": scenario, "finished_at": datetime.now().isoformat(timespec="seconds"),
              "summary": summary, "items": items, "sie_ledger": sie.snapshot(), "config": config}
    outdir = ROOT / "eval" / "results" / run_name
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / f"{arm}.json").write_text(json.dumps(result, ensure_ascii=False, indent=2))
    server.should_exit = True
    shutil.rmtree(tmp, ignore_errors=True)
    return result


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm", default="full", choices=ARMS)
    ap.add_argument("--run", default="latest")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--scenario", default="samples/eval_main.json")
    a = ap.parse_args()
    res = run(a.arm, a.run, a.limit or None, a.workers, a.scenario)
    s = res["summary"]
    print(json.dumps({k: s[k] for k in ("n_items", "action_acc", "kind_acc", "match_ok", "sop_ok", "false_accepts", "money_unheld",
                                        "no_record", "latency_ms", "wall_s")}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
