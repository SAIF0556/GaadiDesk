"""Pipeline: one incident through the state machine.

RECEIVED -> THREADED -> BUFFERING (conversation layer) then, here:
NORMALISED -> LANG -> REDACTED -> EXTRACTED -> MATCHED -> LOOKED_UP -> CLASSIFIED -> RETRIEVED -> PLANNED -> DECIDED
-> GUARDED -> ACT | ASK | HOLD | BLOCK -> REPLIED.

The planner proposes, the rule engine decides, the reply guard checks, and only then does anything leave the building.
Crash safety: every side effect is idempotent (ticket Idempotency-Key, outbox key, pending-action key) and media text is
cached on the media row, so an incident that died half-way is simply re-run from the top by recover_stuck().

Honest shortcuts (also in docs/): ticket replies and every clarifying question are fixed templates (so the language,
the ticket id and the IDs echoed are always right); the planner's free text is used only for SOP answers."""

from __future__ import annotations

import hashlib
import logging
import re
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np

from app.agent.planner import make_plan
from app.agent.tools_impl import build_tools
from app.agent.trace import Tracer
from app.contracts.schemas import (
    Action,
    Candidate,
    Classification,
    Decision,
    DecisionRecord,
    Evidence,
    ExtractedEntity,
    GuardResult,
    Kind,
    Lang,
    MatchResult,
    MsgType,
    PendingAction,
    Plan,
    RiskTier,
    SOPAnswer,
    SOPHit,
    Ticket,
)
from app.db import dumps
from app.ingest.lang import detect_language
from app.ingest.normalise import build_blocks
from app.ingest.redact import mask, model_pii_spans
from app.kb.index import encode_texts
from app.matching.drivers import match_driver_id, match_driver_name
from app.matching.error_codes import ErrorCodeMatcher
from app.matching.plate_regex import find_dp_ids, find_plates
from app.matching.plates import PlateMatcher
from app.policy import templates
from app.policy.approvals import ActionNotFound, AlreadyDecided, NotApprover
from app.policy.audit import log_audit
from app.policy.dedupe import dedupe_key
from app.policy.money import money_signal
from app.policy.reply_guard import find_promise
from app.sie.classify import classify, shield
from app.sie.client import SIEFatal
from app.sie.entities import extract_entities

log = logging.getLogger("gaadidesk.pipeline")

GLOSS_MODEL = "tencent/Hy-MT2-1.8B"
REPLY_LANG = {Lang.en: "en", Lang.hi_latn: "hi-Latn", Lang.hi_deva: "hi-Deva", Lang.mixed: "hi-Latn", Lang.other: "en"}
FORMAT = {MsgType.text: "text", MsgType.image: "image", MsgType.document: "pdf", MsgType.audio: "voice"}

AFFIRM = re.compile(r"^\s*(?:yes|yeah|yep|yup|y|haan|han|haa|ha|ji|ji haan|correct|sahi|right|ok|okay|theek hai|हाँ|हां|जी|सही)(?:\W|$)",
                    re.IGNORECASE)
REJECT_RE = re.compile(r"\b(?:reject(?:ed)?|den(?:y|ied)|decline[d]?|do\s*not\s*approve|don'?t\s*approve|cancel)\b", re.IGNORECASE)
APPROVE_RE = re.compile(r"\b(?:approve[d]?|approving|go\s*ahead)\b", re.IGNORECASE)


def _mask_id(s: str | None) -> str:
    s = s or ""
    return s if len(s) <= 6 else f"{s[:3]}…{s[-4:]}"


def _now() -> str:
    return datetime.now(UTC).isoformat()


class _Cache:
    """Tiny TTL cache for portal reference data (vehicle catalogue, drivers, error codes)."""

    def __init__(self, loader: Callable[[], Any], ttl_s: float = 60.0):
        self.loader, self.ttl, self._v, self._t = loader, ttl_s, None, 0.0

    def get(self):
        if self._v is None or time.time() - self._t > self.ttl:
            self._v, self._t = self.loader(), time.time()
        return self._v

    def drop(self):
        self._v = None


class Pipeline:
    def __init__(self, *, service, sie, tracer: Tracer, kb, portal, ticketing, approvals, rules, guard, settings,
                 modules_cfg: dict, rules_cfg: dict, arm_getter: Callable[[], str] | None = None,
                 planner: Callable[..., tuple[Plan | None, str, list[str]]] | None = None):
        self.svc, self.sie, self.tracer, self.kb = service, sie, tracer, kb
        self.portal, self.ticketing, self.approvals = portal, ticketing, approvals
        self.rules, self.guard, self.s = rules, guard, settings
        self.modules_cfg, self.rules_cfg = modules_cfg, rules_cfg
        self.th = dict(rules_cfg.get("thresholds", {}))
        self.arm_getter = arm_getter or (lambda: settings.ablation_arm)
        self.planner = planner or make_plan
        self.db = service.db
        self.keep_evidence = False  # the eval runner sets this to replay rules offline
        self.evidence_log: dict[str, dict] = {}
        self.fallback_pod = modules_cfg.get("fallback_pod", "pod-triage-humans")
        self._plates = _Cache(self._load_plates)
        self._drivers = _Cache(lambda: {d["dp_id"]: d for d in self.portal.drivers()})
        self._errors = _Cache(lambda: ErrorCodeMatcher(self.portal.error_codes()), ttl_s=300)

    # ------------------------------------------------------------------ reference data
    def _load_plates(self) -> PlateMatcher:
        return PlateMatcher(self.portal.catalogue(), self.th)

    # ================================================================== entry point
    def process(self, iid: str) -> DecisionRecord | None:
        inc = self.svc.incident(iid)
        msgs = self.svc.messages(iid)
        if not msgs:
            self.svc.close(iid)
            return None
        self.tracer.reset(iid)
        done = self._approval_path(inc, msgs)
        if done is not None:
            return done
        return self._run(inc, msgs)

    def fail_safe(self, iid: str, exc: BaseException) -> None:
        """Last resort after repeated crashes: hand the incident to humans with a ticket and say so."""
        try:
            msgs = self.svc.messages(iid)
            text = mask(" | ".join(m.text or "" for m in msgs))[:400]
            t = Ticket(pod=self.fallback_pod, module="other", title="Agent could not process this report",
                       summary_masked=f"{text}\n(agent error: {type(exc).__name__})", severity="normal",
                       dedupe_key=dedupe_key("other", iid, "ERR"), source_incident_ids=[iid],
                       reporters=[_mask_id(msgs[-1].sender_id)] if msgs else [])
            ticket, _ = self.ticketing.create(t, hashlib.sha1(f"{iid}|failsafe".encode()).hexdigest()[:24])
            lang = REPLY_LANG.get(detect_language(text), "en")
            self.svc.send_reply(iid, templates.render("safe_fallback", lang), quote_wamid=msgs[-1].wamid if msgs else None)
            log_audit(self.db, "agent", "pipeline.fail_safe", iid, {"ticket": ticket.ticket_id, "error": repr(exc)[:200]})
        except Exception:  # noqa: BLE001
            log.exception("fail_safe failed for %s", iid)
        finally:
            self.svc.close(iid)

    # ================================================================== approvals by chat
    def _approval_path(self, inc: dict, msgs: list) -> DecisionRecord | None:
        """An approve/reject message that quotes a held notice (or names the pending action) is handled here."""
        last = msgs[-1]
        text = (last.text or "").strip()
        if not text or last.media is not None:
            return None
        rejecting = bool(REJECT_RE.search(text))
        approving = bool(APPROVE_RE.search(text)) and not rejecting
        if not (approving or rejecting):
            return None
        pending = self._pending_for(last, text)
        if pending is None:
            return None
        iid, tid = inc["incident_id"], inc["incident_id"]
        lang = REPLY_LANG.get(self._incident_lang(pending.incident_id), "en")
        approver_id = next((x for x in (last.sender_id, last.sender_phone) if self.approvals.is_approver(x)), last.sender_id)
        status_kind, result = "not_approver", None
        with self.tracer.span(tid, "approval", input_summary=f"{'approve' if approving else 'reject'} {pending.action_id}") as sp:
            try:
                if approving:
                    result = self.approvals.approve(pending.action_id, approver_id, note=text[:200])
                    status_kind = "approved" if result.status == "EXECUTED" else "approval_failed"
                else:
                    result = self.approvals.reject(pending.action_id, approver_id, reason=text[:200])
                    status_kind = "rejected"
            except NotApprover:
                status_kind = "not_approver"
            except AlreadyDecided as exc:
                status_kind, result = "already_decided", exc.action
            except ActionNotFound:
                return None
            sp.out(f"{status_kind} by {_mask_id(approver_id)}", action_id=pending.action_id)
        reply_text = templates.render(status_kind, lang)
        wamid = None
        try:
            wamid = self.svc.send_reply(iid, reply_text, quote_wamid=last.wamid, kind="approval_result")
        except Exception as exc:  # noqa: BLE001
            log.warning("approval reply failed: %s", exc)
        if result is not None and result.status in ("EXECUTED", "REJECTED", "FAILED"):
            self.svc.close(pending.incident_id)
        rec = self._record(
            inc, msgs, Evidence(incident_id=iid, chat_id=inc["chat_id"], language=detect_language(text), masked_text=mask(text)),
            Decision(rule_id="APPROVAL_CHAT", action=Action.ignore, risk_tier=RiskTier.approve,
                     explanation=f"{status_kind}: {pending.action_type} {pending.args.get('target_id', '')} "
                                 f"({pending.action_id}) handled from chat by {_mask_id(approver_id)}."),
            pending=result or pending, reply={"text": reply_text, "language": lang, "wamid": wamid, "quoted_wamid": last.wamid})
        self.svc.close(iid)
        return rec

    def _pending_for(self, last, text: str) -> PendingAction | None:
        pend = self.approvals.list(status="PENDING")
        if last.reply_to_wamid:
            origin = self.svc.incident_of_wamid(last.reply_to_wamid)
            if origin:
                rows = [p for p in self.approvals.list() if p.incident_id == origin]
                rows = [p for p in rows if p.status == "PENDING"] or rows[-1:]
                if rows:
                    return rows[0]
        up = text.upper()
        named = [p for p in pend if p.action_id.upper() in up or (p.args.get("target_id") and str(p.args["target_id"]).upper() in up)]
        return named[0] if len(named) == 1 else None

    def _incident_lang(self, iid: str) -> Lang:
        row = self.db.one("SELECT language FROM incidents WHERE incident_id=?", (iid,))
        try:
            return Lang(row["language"]) if row and row["language"] else Lang.en
        except ValueError:
            return Lang.en

    # ================================================================== main flow
    def _run(self, inc: dict, msgs: list) -> DecisionRecord:
        iid = tid = inc["incident_id"]
        svc, sie, tr = self.svc, self.sie, self.tracer
        arm = self.arm_getter()
        last = msgs[-1]
        ev = Evidence(incident_id=iid, chat_id=inc["chat_id"], attempts=int(inc.get("attempts") or 0), arm=arm,
                      sender={"id_masked": _mask_id(last.sender_id), "name": last.sender_name, "role": last.sender_role})
        thread = svc.resume_info(iid) or {}
        seen = set(svc.load_output(iid, "SEEN") or [])
        resumed = thread.get("kind") == "resume"
        new_msgs = [m for m in msgs if m.wamid not in seen] if resumed else msgs
        svc.save_output(iid, "ARM", {"arm": arm})
        t_start = time.perf_counter()

        # ---- NORMALISED: OCR / PDF / ASR ------------------------------------------------------
        svc.set_state(iid, "NORMALISED")
        with tr.span(tid, "normalise", input_summary=f"{len(msgs)} message(s)") as sp:
            blocks, deg, assets = build_blocks(sie, msgs, trace_id=tid, load_bytes=svc.load_media)
            for a in assets:
                svc.save_media(a)
            ev.blocks, ev.degraded = blocks, list(deg)
            sp.out(", ".join(f"{b.source}:{len(b.text)}c" for b in blocks) or "no text", degraded=deg)

        # ---- LANG + REDACTED ----------------------------------------------------------------
        svc.set_state(iid, "LANG")
        said = [b for b in blocks if b.wamid in {m.wamid for m in new_msgs} and b.source in ("text", "caption", "asr")] \
            or [b for b in blocks if b.source in ("text", "caption", "asr")] or blocks
        with tr.span(tid, "lang") as sp:
            ev.language = detect_language(" ".join(b.text for b in said))
            svc.set_language(iid, ev.language)
            sp.out(ev.language.value)
        svc.set_state(iid, "REDACTED")
        with tr.span(tid, "redact", input_summary=f"{len(blocks)} block(s)") as sp:
            joined = "\n".join(b.text for b in blocks)
            ev.masked_text = self._redact(joined, tid)
            sp.out(ev.masked_text[:200], masked=ev.masked_text != joined)
        ctx_text, ctx_plates, ctx_entities = self._thread_context(thread, iid)
        user_text = mask(" ".join(b.text for b in said))[:500] or ev.masked_text[:500]
        classify_text = f"{ctx_text}\n{ev.masked_text}".strip() if ctx_text else ev.masked_text

        # ---- EXTRACT / CLASSIFY / SHIELD / ERROR CODES / SOP in parallel -----------------------
        svc.set_state(iid, "EXTRACTED")
        with ThreadPoolExecutor(max_workers=6) as pool:
            f_ent = pool.submit(self._guarded, "sie.extract", lambda: extract_entities(sie, blocks, trace_id=tid), ([], ["sie.extract"]))
            f_cls = pool.submit(self._classify, ev, classify_text, tid, arm)
            f_shield = pool.submit(self._guarded, "sie.classify.shield", lambda: shield(sie, user_text or classify_text, trace_id=tid), 0.0)
            f_codes = pool.submit(self._error_codes, classify_text, tid, arm)
            f_sop = pool.submit(self._sop, user_text, tid, arm)
            (entities, deg), cls = f_ent.result(), f_cls.result()
            ev.degraded += deg
            shield_p, (codes, deg_c), (sop, deg_s) = f_shield.result(), f_codes.result(), f_sop.result()
        ev.degraded += deg_c + deg_s
        cls = self._carry_classification(cls, inc, thread, resumed, new_msgs, blocks, iid)
        ev.classification = cls
        if cls is not None:
            cls.instructs_bot = shield_p
        ev.error_codes, ev.sop = codes, sop
        entities = self._entity_filter(entities, thread, resumed, new_msgs, blocks)
        ev.entities = entities
        svc.save_output(iid, "EXTRACTED", [e.model_dump(mode="json") for e in entities])

        # ---- MATCHED ---------------------------------------------------------------------------
        svc.set_state(iid, "MATCHED")
        with tr.span(tid, "match", input_summary=", ".join((e.normalised or e.raw) for e in entities)[:200]) as sp:
            ev.matches = self._match(iid, ev, entities, ctx_plates, thread, resumed, new_msgs, user_text, arm, tid)
            if not entities and ctx_entities and thread.get("kind") in ("quote", "late_evidence"):
                ev.matches += self._inherit(ctx_entities, ev, arm, tid)
            sp.out("; ".join(f"{m.query}->{m.status}:{m.best.id if m.best else '-'}" for m in ev.matches) or "no entities",
                   **{m.query: m.best.confidence for m in ev.matches if m.best})
        svc.save_output(iid, "MATCHED", [m.model_dump(mode="json") for m in ev.matches])
        svc.set_entities(iid, self._entity_rows(entities, ev.matches))

        # ---- LOOKED_UP: portal snapshot ----------------------------------------------------------
        svc.set_state(iid, "LOOKED_UP")
        with tr.span(tid, "portal.lookup", provider="portal") as sp:
            ev.portal = self._portal(ev, arm)
            sp.out(f"available={ev.portal.get('available')}", n_keys=len(ev.portal))
            if ev.portal.get("available") is False and arm != "no_portal_rules":
                sp.degrade("portal unavailable")
                ev.degraded.append("portal")
        # error codes mentioned only in text become entities too (so the guard may echo them)
        known = {(e.label, (e.normalised or e.raw)) for e in ev.entities}
        for ec in ev.error_codes:
            if ec.get("source") == "exact" and ("error_code", ec["code"]) not in known:
                ev.entities.append(ExtractedEntity(label="error_code", raw=ec["code"], normalised=ec["code"], score=1.0,
                                                   source="regex", origin_format="text"))

        # ---- CLASSIFIED: derived signals ----------------------------------------------------------
        svc.set_state(iid, "CLASSIFIED")
        module, _ok = self.rules.module_of(ev)
        ev.money_signal = money_signal(ev.masked_text, None, bool(self.modules_cfg.get("modules", {}).get(module, {}).get("money_module")))
        key = self._dedupe_key(ev, module)
        ev.distinct_reporters_15m = self._distinct_reporters(ev, module, last.sender_id)
        if cls is None or cls.kind == Kind.bug or ev.error_codes:
            ev.open_tickets = self._open_tickets(ev, module, key, user_text, tid)
        svc.set_state(iid, "RETRIEVED")

        # ---- PLANNED ---------------------------------------------------------------------------------
        svc.set_state(iid, "PLANNED")
        tools = build_tools(kb=self.kb, portal=self.portal, ticketing=self.ticketing, trace_id=tid, arm=arm)
        with tr.span(tid, "llm.plan", provider="sie" if self.s.planner_provider != "anthropic" else "anthropic") as sp:
            plan, provider, deg_p = self.planner(sie, ev, tools, trace_id=tid, rule_hint=None)
            ev.degraded += deg_p
            sp.out(f"{plan.action.value}: {plan.rationale[:120]}" if plan else "no plan: rules act alone", provider=provider)
            if plan is None and not getattr(sie, "is_fake", False):
                sp.degrade("planner unavailable")

        # ---- DECIDED ---------------------------------------------------------------------------------
        svc.set_state(iid, "DECIDED")
        if self.keep_evidence:
            self.evidence_log[iid] = {"ev": ev.model_dump(mode="json"), "plan": plan.model_dump(mode="json") if plan else None}
        with tr.span(tid, "rules") as sp:
            decision = self.rules.decide(ev, plan)
            sp.out(f"{decision.rule_id} -> {decision.action.value}", tier=decision.risk_tier.value)
        proposed = self.rules.proposed_action(ev, plan)

        # ---- ACT / reply / GUARDED -----------------------------------------------------------------------
        out = self._deliver(inc, msgs, ev, plan, decision, proposed, module, key, tools, tid)
        decision, ticket, pending, guard, reply = out
        svc.save_output(iid, "SEEN", [m.wamid for m in msgs])
        ev.degraded = list(dict.fromkeys(ev.degraded))
        rec = self._record(inc, msgs, ev, decision, ticket=ticket, pending=pending, guard=guard, reply=reply,
                           total_ms=(time.perf_counter() - t_start) * 1000)
        return rec

    # ================================================================== stages
    def _guarded(self, step: str, fn: Callable[[], Any], default: Any) -> Any:
        try:
            return fn()
        except SIEFatal:
            raise
        except Exception as exc:  # noqa: BLE001
            log.warning("%s failed: %s", step, exc)
            return default

    def _redact(self, text: str, tid: str) -> str:
        out = mask(text)
        for _label, value in model_pii_spans(self.sie, text, trace_id=tid):
            if len(value) < 6 or find_plates(value) or find_dp_ids(value) or value not in out:
                continue
            out = out.replace(value, "[REDACTED]")
        return out

    def _classify(self, ev: Evidence, text: str, tid: str, arm: str) -> Classification | None:
        gloss = None
        if arm == "decide_on_gloss" and ev.language != Lang.en:
            gloss = self._guarded("sie.gloss", lambda: self._gloss(text, tid), None)
        try:
            return classify(self.sie, text, modules_cfg=self.modules_cfg, thresholds=self.th, trace_id=tid, arm=arm, gloss=gloss)
        except SIEFatal:
            raise
        except Exception as exc:  # noqa: BLE001
            log.warning("classify failed: %s", exc)
            ev.degraded.append("classify")
            return None

    def _gloss(self, text: str, tid: str) -> str | None:
        prompt = f"Translate the following segment into English, without additional explanation.\n\n{text[:600]}\n"
        r = self.sie.generate(GLOSS_MODEL, prompt, step="sie.gloss", trace_id=tid, max_new_tokens=200)
        return ((r or {}).get("text") or "").strip() or None

    def _error_codes(self, text: str, tid: str, arm: str) -> tuple[list[dict], list[str]]:
        try:
            return self._errors.get().match(self.sie, text, trace_id=tid, arm=arm), []
        except SIEFatal:
            raise
        except Exception as exc:  # noqa: BLE001
            log.warning("error code match failed: %s", exc)
            return [], ["error_codes"]

    def _sop(self, query: str, tid: str, arm: str) -> tuple[SOPAnswer | None, list[str]]:
        if not query.strip():
            return None, []
        try:
            hits, degraded = self.kb.search_ex(query, k=3, module=None, rerank=arm != "no_rerank", trace_id=tid, arm=arm)
        except SIEFatal:
            raise
        except Exception as exc:  # noqa: BLE001
            log.warning("sop search failed: %s", exc)
            return None, ["kb.search"]
        return SOPAnswer(answerable=self.kb.answerable(hits), hits=hits, degraded=degraded), (["kb.rerank"] if degraded else [])

    _ID_TOKENS = re.compile(r"[A-Za-z]{2}\s?\d{1,2}\s?[A-Za-z]{0,3}\s?\d{3,4}|\bDP\s?\d+\b|\d+|\b(?:yes|no|haan|han|ji|ok|okay|sahi|ye|hai|ka|ki|ke|number|gaadi)\b",
                            re.IGNORECASE)

    def _carry_classification(self, cls, inc, thread, resumed, new_msgs, blocks, iid):
        """The sender answered "which vehicle/driver?" with just an ID: that text says nothing about the problem, so the
        earlier turn's classification stands (re-classifying a bare plate gave 'payouts' in a live run)."""
        if not (resumed and cls is not None and thread.get("slot") in ("vehicle", "driver", "confirm_entity")):
            return cls
        new_ids = {m.wamid for m in new_msgs}
        fresh = " ".join(b.text for b in blocks if b.wamid in new_ids and b.source in ("text", "caption", "asr"))
        if sum(ch.isalpha() for ch in self._ID_TOKENS.sub(" ", fresh)) >= 12:
            return cls
        prior = self.svc.load_output(iid, f"RECORD#{max(0, int(inc.get('attempts') or 0) - 1)}") or {}
        if not prior.get("classification"):
            return cls
        carried = Classification.model_validate(prior["classification"])
        carried.model = f"{carried.model} (carried from the first message)"
        return carried

    # ---- thread context -------------------------------------------------------------------------------
    def _thread_context(self, thread: dict, iid: str) -> tuple[str, list[str], list[dict]]:
        """For a quote or late-evidence incident: the earlier incident's text, plates and entities."""
        if thread.get("kind") not in ("quote", "late_evidence"):
            return "", [], []
        qid = thread.get("quoted_incident_id")
        ents = [e for e in (thread.get("entities") or [])]
        plates = []
        for e in ents:
            v = (e.get("normalised") or e.get("raw")) if isinstance(e, dict) else str(e)
            if v and (found := [c for _, c in find_plates(str(v))]):
                plates += found
        text = ""
        if qid:
            try:
                parts = []
                for m in self.svc.messages(qid):
                    parts.append(m.text or "")
                    if m.media and m.media.derived_text:
                        parts.append(m.media.derived_text)
                text = mask("\n".join(p for p in parts if p))[:1200]
                plates += [c for _, c in find_plates(text)]
            except Exception:  # noqa: BLE001
                pass
        return text, list(dict.fromkeys(plates)), ents

    def _inherit(self, ctx_entities: list[dict], ev: Evidence, arm: str, tid: str) -> list[MatchResult]:
        """'same issue' with no ID of its own: take the quoted incident's vehicle."""
        out = []
        for e in ctx_entities:
            v = (e.get("normalised") or e.get("raw")) if isinstance(e, dict) else str(e)
            if not v or (isinstance(e, dict) and e.get("label", "vehicle_reg") != "vehicle_reg"):
                continue
            try:
                r = self._plates.get().match(str(v), origin_format="text", arm=arm)
            except Exception:  # noqa: BLE001
                continue
            if r.status == "matched":
                r.method = "exact" if r.method == "exact" else r.method
                r.best.reasons.append("inherited from the quoted incident")
                out.append(r)
                ev.entities.append(ExtractedEntity(label="vehicle_reg", raw=str(v), normalised=r.best.id, score=0.9,
                                                   source="user_reply", origin_format="text"))
        return out[:1]

    def _entity_filter(self, entities: list[ExtractedEntity], thread: dict, resumed: bool, new_msgs: list,
                       blocks) -> list[ExtractedEntity]:
        """On a resumed incident an answer to 'which vehicle?' replaces the earlier (rejected) vehicle of that label."""
        if not (resumed and thread.get("slot") in ("vehicle", "confirm_entity", "driver")):
            return entities
        new_ids = {m.wamid for m in new_msgs}
        new_block_ids = {b.block_id for b in blocks if b.wamid in new_ids}
        labels = ("vehicle_reg",) if thread.get("slot") != "driver" else ("driver_partner_id", "driver_name")
        fresh = [e for e in entities if e.label in labels and e.span and e.span.block_id in new_block_ids]
        if not fresh:
            return entities
        return [e for e in entities if e.label not in labels or e in fresh]

    # ---- matching ---------------------------------------------------------------------------------------------
    def _match(self, iid, ev, entities, ctx_plates, thread, resumed, new_msgs, user_text, arm, tid) -> list[MatchResult]:
        out: list[MatchResult] = []
        seen_q: set[tuple[str, str]] = set()
        confirmed = self._confirmation(iid, thread, resumed, new_msgs)
        out += confirmed
        have = {(m.entity_label, m.query) for m in confirmed}
        try:
            plates = self._plates.get()
        except Exception as exc:  # noqa: BLE001
            log.warning("catalogue unavailable: %s", exc)
            ev.degraded.append("portal.catalogue")
            plates = None
        try:
            drivers = self._drivers.get()
        except Exception as exc:  # noqa: BLE001
            log.warning("drivers unavailable: %s", exc)
            ev.degraded.append("portal.drivers")
            drivers = {}
        vehicles = [e for e in entities if e.label == "vehicle_reg"][:3]
        # a bare "6115 wali gaadi": a 3-4 digit token with no plate of its own, resolved against the thread's plates
        if not vehicles and ctx_plates:
            for tok in re.findall(r"(?<![A-Za-z0-9])\d{3,4}(?![A-Za-z0-9])", user_text):
                vehicles.append(ExtractedEntity(label="vehicle_reg", raw=tok, normalised=tok, score=0.8, source="user_reply",
                                                origin_format="text"))
                break
        for e in vehicles:
            q = e.normalised or e.raw
            if ("vehicle_reg", q) in seen_q or ("vehicle_reg", q) in have or plates is None:
                continue
            seen_q.add(("vehicle_reg", q))
            fmt = e.origin_format if e.origin_format in ("asr", "ocr") else "text"
            out.append(plates.match(q, origin_format=fmt, arm=arm, context_plates=ctx_plates))
        for e in [x for x in entities if x.label == "driver_partner_id"][:2]:
            q = e.normalised or e.raw
            if ("driver_partner_id", q) in seen_q or ("driver_partner_id", q) in have:
                continue
            seen_q.add(("driver_partner_id", q))
            out.append(match_driver_id(q, drivers))
        for e in [x for x in entities if x.label == "driver_name"][:1]:
            if ("driver_name", e.raw) in have or not drivers:
                continue
            try:
                out.append(match_driver_name(self.sie, e.raw, list(drivers.values()), hub=None, trace_id=tid))
            except SIEFatal:
                raise
            except Exception as exc:  # noqa: BLE001
                log.warning("driver name match failed: %s", exc)
                ev.degraded.append("match.driver_name")
        # an extra, unrelated string that resembles nothing in the fleet is noise when another ID of that kind matched
        matched_labels = {m.entity_label for m in out if m.status == "matched"}
        out = [m for m in out if not (m.status == "no_match" and m.best is None and m.entity_label in matched_labels)]
        return out

    def _confirmation(self, iid: str, thread: dict, resumed: bool, new_msgs: list) -> list[MatchResult]:
        """'Did you mean X?' answered with 'haan': the earlier ambiguous match becomes matched (method user_confirmed)."""
        if not (resumed and thread.get("slot") == "confirm_entity" and new_msgs):
            return []
        text = (new_msgs[-1].text or "").strip()
        if not AFFIRM.match(text):
            return []
        prior = self.svc.load_output(iid, "MATCHED")
        return [self._confirmed(MatchResult.model_validate(m)) for m in (prior or []) if m.get("status") == "ambiguous"]

    @staticmethod
    def _confirmed(m: MatchResult) -> MatchResult:
        if m.best is not None:
            m.best = Candidate(id=m.best.id, display=m.best.display, confidence=1.0,
                               reasons=[*m.best.reasons, "confirmed by the sender"])
        m.status, m.method = "matched", "user_confirmed"
        return m

    @staticmethod
    def _entity_rows(entities: list[ExtractedEntity], matches: list[MatchResult]) -> list[dict]:
        best = {m.query: m.best.id for m in matches if m.status == "matched" and m.best}
        rows = []
        for e in entities:
            d = e.model_dump(mode="json")
            q = e.normalised or e.raw
            if q in best:
                d["normalised"] = best[q]
            rows.append(d)
        for m in matches:
            if m.status == "matched" and m.best and m.best.id not in {(r.get("normalised") or r.get("raw")) for r in rows}:
                rows.append({"label": m.entity_label, "raw": m.query, "normalised": m.best.id, "score": m.best.confidence,
                             "source": "user_reply", "origin_format": "text"})
        return rows

    # ---- portal ---------------------------------------------------------------------------------------------------
    def _portal(self, ev: Evidence, arm: str) -> dict:
        if arm == "no_portal_rules":
            return {"available": False, "note": "no_portal_rules ablation arm"}
        veh = next((m.best.id for m in ev.matches if m.entity_label == "vehicle_reg" and m.status == "matched" and m.best), None)
        dp = next((m.best.id for m in ev.matches if m.entity_label == "driver_partner_id" and m.status == "matched" and m.best), None)
        if dp is None:
            dp = next((m.best.id for m in ev.matches if m.entity_label == "driver_name" and m.status == "matched" and m.best), None)
        try:
            snap = self.portal.snapshot(vehicle=veh, dp_id=dp)
        except Exception as exc:  # noqa: BLE001
            log.warning("portal snapshot failed: %s", exc)
            return {"available": False}
        # the vehicle's current driver is useful context even if the report named only the vehicle
        return snap

    # ---- tickets: dedupe -------------------------------------------------------------------------------------------------
    def _dedupe_key(self, ev: Evidence, module: str) -> str:
        ent = next((m.best.id for m in ev.matches if m.status == "matched" and m.best), "-")
        code = ev.error_codes[0]["code"] if ev.error_codes else None
        return dedupe_key(module, ent, code)

    def _distinct_reporters(self, ev: Evidence, module: str, sender_id: str) -> int:
        """R15 signature: distinct senders whose tickets share the module AND the same error code in the window."""
        code = ev.error_codes[0]["code"] if ev.error_codes else None
        if not code:
            return 1
        since = (datetime.now(UTC) - timedelta(minutes=int(self.th.get("incident_window_min", 15)))).isoformat()
        rows = self.db.query(
            "SELECT DISTINCT i.sender_id AS s FROM ticket_links l JOIN incidents i ON i.incident_id=l.incident_id"
            " WHERE l.dedupe_key LIKE ? AND l.dedupe_key LIKE ? AND l.created_at >= ?",
            (f"{module}:%", f"%:{code.upper()}", since))
        senders = {r["s"] for r in rows}
        senders.add(sender_id)
        return len(senders)

    def _open_tickets(self, ev: Evidence, module: str, key: str, text: str, tid: str) -> list[dict]:
        try:
            tickets = self.ticketing.list(status="open") + self.ticketing.list(status="in_progress")
        except Exception as exc:  # noqa: BLE001
            log.warning("ticket list failed: %s", exc)
            ev.degraded.append("ticketing.list")
            return []
        entity = next((m.best.id for m in ev.matches if m.status == "matched" and m.best), None)
        code = ev.error_codes[0]["code"] if ev.error_codes else None
        rows: list[dict] = []
        want_vec: list[Ticket] = []
        for t in tickets:
            same_entity = bool(entity and entity in (t.entity_refs or []))
            exact = t.dedupe_key == key or (t.module == module and same_entity and (not code or t.error_code in (None, code)))
            row = {"ticket_id": t.ticket_id, "title": t.title, "module": t.module, "pod": t.pod, "exact": exact, "cosine": 1.0 if exact else 0.0,
                   "reporters": len(t.reporters or []), "entity_refs": t.entity_refs}
            clash = bool(entity and t.entity_refs and entity not in t.entity_refs)  # different vehicle: never merge by wording
            if not exact and t.module == module and not clash:
                want_vec.append(t)
            rows.append(row)
        if want_vec and text.strip():
            try:
                sims = self._ticket_cosines(module, text, want_vec[:8], tid)
                for r in rows:
                    if r["ticket_id"] in sims:
                        r["cosine"] = round(sims[r["ticket_id"]], 4)
            except SIEFatal:
                raise
            except Exception as exc:  # noqa: BLE001
                log.warning("ticket embedding failed: %s", exc)
                ev.degraded.append("dedupe.encode")
        rows = [r for r in rows if r["exact"] or r["cosine"] > 0.5]
        return sorted(rows, key=lambda r: (not r["exact"], -r["cosine"]))[:5]

    def _ticket_cosines(self, module: str, text: str, tickets: list[Ticket], tid: str) -> dict[str, float]:
        have = {r["ticket_id"]: np.frombuffer(r["vec"], dtype=np.float32)
                for r in self.db.query("SELECT ticket_id, vec FROM ticket_vectors")}
        todo = [t for t in tickets if t.ticket_id not in have]
        texts = [f"{module} {text}"[:500]] + [f"{t.title} {t.summary_masked}"[:500] for t in todo]
        vecs = encode_texts(self.sie, texts, trace_id=tid, step="sie.encode.dedupe")
        q = np.asarray(vecs[0][0], dtype=np.float32)
        for t, (dense, _sp) in zip(todo, vecs[1:]):
            v = np.asarray(dense, dtype=np.float32)
            have[t.ticket_id] = v
            self.db.execute("INSERT OR REPLACE INTO ticket_vectors(ticket_id, pod, module, vec, created_at) VALUES (?,?,?,?,?)",
                            (t.ticket_id, t.pod, t.module, v.tobytes(), _now()))
        out = {}
        for t in tickets:
            v = have[t.ticket_id]
            out[t.ticket_id] = float(q @ v / ((np.linalg.norm(q) * np.linalg.norm(v)) or 1.0))
        return out

    # ================================================================== delivery
    def _deliver(self, inc, msgs, ev, plan, decision, proposed, module, key, tools, tid):
        svc, tr = self.svc, self.tracer
        iid, last = inc["incident_id"], msgs[-1]
        lang = REPLY_LANG.get(ev.language, "en")
        ticket: Ticket | None = None
        pending: PendingAction | None = None
        guard: GuardResult | None = None
        reply: dict | None = None
        downgraded = False
        for _round in range(2):
            svc.set_state(iid, "ACT")
            # ---- side effects first (all idempotent) ----
            if decision.action == Action.raise_ticket and ticket is None:
                with tr.span(tid, "act", provider="ticketing", input_summary=decision.rule_id) as sp:
                    ticket, how = self._ticket(inc, msgs, ev, plan, decision, module, key)
                    sp.out(f"{how} {ticket.ticket_id if ticket else '-'}")
            elif decision.action == Action.hold_for_approval and pending is None and proposed is not None:
                with tr.span(tid, "hold", input_summary=f"{proposed.type} {proposed.target_id}") as sp:
                    pending = self.approvals.hold(iid, proposed, decision.rule_id, decision.explanation)
                    svc.mark_held(iid)
                    sp.out(f"{pending.action_id} {pending.status}", amount=pending.amount_inr)
            # ---- compose the reply ----
            text, source, cited, plan = self._compose(ev, decision, plan, ticket, pending, lang, tools, tid)
            if text is None:  # ignore: nothing to say
                svc.set_state(iid, "REPLIED")
                self._finish(iid, decision, None)
                return decision, ticket, pending, None, None
            # ---- guard ----
            svc.set_state(iid, "GUARDED")
            with tr.span(tid, "guard", input_summary=text[:200]) as sp:
                guard = self.guard.check(text, language=lang, ev=ev, action=decision.action, cited=cited, trace_id=tid,
                                         fixed_text=source != "planner")
                guard.used_template = source != "planner"
                guard.regenerated = downgraded
                sp.out("pass" if guard.passed else f"FAIL {guard.detail}", safety=guard.safety)
                if not guard.passed:
                    sp.degrade(guard.detail or "guard failed")
            if guard.passed:
                break
            infra_only = (guard.safety == "invalid_guard_verdict" and guard.language_ok and guard.pii_ok and guard.promise_ok
                          and guard.id_echo_ok and guard.grounding_ok)
            if infra_only and source != "planner":  # a fixed template, guard model unreachable: send, and say so
                ev.degraded.append("guard.unavailable_template_sent")
                break
            if downgraded:  # even the safe fallback failed: BLOCK, nothing is sent
                ev.degraded.append("guard.blocked")
                svc.set_state(iid, "BLOCK")
                log_audit(self.db, "agent", "reply.blocked", iid, {"detail": guard.detail})
                self._finish(iid, decision, None)
                return decision, ticket, pending, guard, None
            # planner text failed the guard: R13 for a promise, R12 otherwise, then hand to ops with the fixed text
            phrase = find_promise(text, " ".join(h.text for h in cited))
            decision = (self.rules.promise_fail(decision, phrase) if (phrase and not guard.promise_ok)
                        else self.rules.guard_fail(ev, next((p for p in ("safety", "language", "pii", "id_echo", "grounding")
                                                            if p in (guard.detail or "")), "guard"), guard.detail or ""))
            if decision.action in (Action.reply_sop, Action.ask_clarification):
                decision.action, decision.overrode_planner = Action.raise_ticket, True
            downgraded = True
        # ---- send ----
        wamid = None
        kind = "question" if decision.action == Action.ask_clarification else "reply"
        try:
            wamid = svc.send_reply(iid, text, quote_wamid=last.wamid, kind=kind)
        except Exception as exc:  # noqa: BLE001
            log.warning("send failed: %s", exc)
            ev.degraded.append("reply_failed")
        reply = {"text": text, "language": lang, "wamid": wamid, "quoted_wamid": last.wamid}
        svc.set_state(iid, "REPLIED")
        self._finish(iid, decision, wamid)
        return decision, ticket, pending, guard, reply

    def _finish(self, iid: str, decision: Decision, wamid: str | None) -> None:
        svc = self.svc
        if decision.action == Action.ask_clarification:
            slot = decision.clarifying_slot if decision.clarifying_slot not in ("none", "") else "description"
            svc.bump_attempts(iid)
            svc.mark_awaiting(iid, slot, wamid)
        elif decision.action == Action.hold_for_approval:
            svc.mark_held(iid)
        else:
            svc.close(iid)

    # ---- reply composition ---------------------------------------------------------------------------------------------
    def _compose(self, ev, d: Decision, plan, ticket, pending, lang, tools, tid):
        """-> (text | None, source 'planner'|'template', cited SOP hits, plan). Templates keep language and ids right."""
        if d.action == Action.ignore:
            return None, "none", [], plan
        hint = d.reply_hint
        if hint and hint.startswith("regenerate:"):
            want = hint.split(":", 1)[1]
            plan2 = self._replan(ev, want, tools, tid)
            if plan2 is not None and plan2.action.value == want:
                plan, hint = plan2, None
            else:
                hint = None  # fall through to the deterministic text for this action
        slots: dict[str, Any] = {}
        amb = next((m for m in ev.matches if m.status == "ambiguous" and m.best), None)
        nm = next((m for m in ev.matches if m.status == "no_match"), None)
        if amb:
            slots["best"] = amb.best.display
        if nm:
            slots["query"] = nm.query
        if ticket is not None:
            slots.update(ticket_id=ticket.ticket_id or "?", pod=ticket.pod)
        if d.action == Action.reply_sop and hint in (None, ""):
            cited = self._cited(ev, plan)
            if plan is not None and plan.action == Action.reply_sop and plan.reply_text.strip():
                return plan.reply_text.strip(), "planner", cited, plan
            if cited:  # rules answered without a usable draft: quote the passage itself (grounded, no new facts)
                return cited[0].text.strip()[:600], "template", cited, plan
            return templates.render("sop_missing", lang), "template", [], plan
        if d.action == Action.raise_ticket and hint in (None, ""):
            hint = "ticket_added" if d.rule_id == "R09_DEDUPE" else "ticket_raised"
        if d.action == Action.hold_for_approval:
            text = templates.render("held", lang)
            if pending is not None:
                amt = f" Rs {pending.amount_inr:,.0f}" if pending.amount_inr else ""
                text += f"\nRef {pending.action_id}: {pending.action_type.replace('_', ' ')} {pending.args.get('target_id', '')}{amt}".rstrip()
            return text, "template", [], plan
        if hint not in templates.kinds():
            hint = "safe_fallback"
        return templates.render(hint, lang, **slots), "template", [], plan

    def _cited(self, ev: Evidence, plan: Plan | None) -> list[SOPHit]:
        hits = list(ev.sop.hits) if ev.sop else []
        # an error code with a known SOP: make that SOP's best chunk available as the citation
        for ec in ev.error_codes:
            sid = ec.get("sop")
            if sid and not any(h.sop_id == sid for h in hits):
                c = next((c for c in getattr(self.kb, "chunks", []) if c.sop_id == sid), None)
                if c is not None:
                    h = self.kb.get_chunk(c.chunk_id)
                    if h:
                        hits.insert(0, h)
        if ev.sop is not None:
            ev.sop.hits = hits
        if plan and plan.sop_chunk_ids:
            chosen = [h for h in hits if h.chunk_id in plan.sop_chunk_ids]
            if chosen:
                if ev.sop is not None:
                    ev.sop.cited_chunk_ids = [h.chunk_id for h in chosen]
                return chosen
        code_sops = [h for h in hits if any(h.sop_id == ec.get("sop") for ec in ev.error_codes)]
        pick = code_sops[:1] or hits[:1]
        if ev.sop is not None and pick:
            ev.sop.cited_chunk_ids = [h.chunk_id for h in pick]
        return pick

    def _replan(self, ev: Evidence, want: str, tools, tid: str) -> Plan | None:
        try:
            plan, _prov, deg = self.planner(self.sie, ev, tools, trace_id=tid,
                                            rule_hint=f"The deterministic rules require action={want}. Draft accordingly.")
            ev.degraded += deg
            return plan
        except SIEFatal:
            raise
        except Exception:  # noqa: BLE001
            return None

    # ---- ticket ---------------------------------------------------------------------------------------------------------------
    def _ticket(self, inc, msgs, ev: Evidence, plan, d: Decision, module: str, key: str) -> tuple[Ticket | None, str]:
        iid = inc["incident_id"]
        mods = self.modules_cfg.get("modules", {})
        pod = mods.get(module, {}).get("pod", self.fallback_pod)
        ent = [m.best.id for m in ev.matches if m.status == "matched" and m.best]
        code = ev.error_codes[0]["code"] if ev.error_codes else None
        sev = "urgent" if d.rule_id == "R15_INCIDENT" else (plan.severity if plan else "normal")
        if sev == "normal" and ev.classification and (ev.classification.urgency or 0) >= 0.75:
            sev = "high"
        title = (plan.ticket_title.strip() if plan and plan.ticket_title.strip() else f"{module}: {ev.masked_text[:70]}").strip()
        if d.rule_id == "R15_INCIDENT":
            title = f"Incident: {module} {code or ''} reported by {ev.distinct_reporters_15m} agents".strip()
        if d.rule_id == "R07_HANDOFF":
            title = f"Needs a human: {title}"[:120]
        summary = mask((plan.ticket_summary.strip() if plan and plan.ticket_summary.strip() else ev.masked_text))[:600]
        evidence = []
        for m in msgs:
            fmt = FORMAT.get(m.type, m.type.value)
            blk = " ".join(b.text for b in ev.blocks if b.wamid == m.wamid)
            evidence.append({"kind": fmt, "wamid": m.wamid, "masked_excerpt": mask(blk)[:200],
                             "url": f"{self.s.agent_base_url}/media/{m.media.asset_id}" if m.media else None})
        reporter = _mask_id(msgs[-1].sender_id)
        if d.rule_id == "R09_DEDUPE":
            target = self.rules.dedupe_target(ev)
            if target:
                tid_existing = target[0]
                t = self.ticketing.comment(tid_existing, "gaadidesk", f"Another report: {summary}"[:600], evidence, reporter)
                self._link(iid, tid_existing, key, "attached")
                return t, "attached"
        t = Ticket(pod=pod, module=module, title=title[:120], summary_masked=summary, severity=sev, dedupe_key=key,
                   entity_refs=ent, error_code=code, evidence=evidence, reporters=[reporter],
                   portal_snapshot=_trim_portal(ev.portal), source_incident_ids=[iid])
        idem = hashlib.sha1(f"{iid}|{key}|{d.rule_id}".encode()).hexdigest()[:24]
        created, deduped = self.ticketing.create(t, idem)
        self._link(iid, created.ticket_id, key, "deduped" if deduped else "created")
        if not deduped and created.ticket_id:
            self._store_vector(created, module, ev, evidence)
        return created, "deduped" if deduped else "created"

    def _store_vector(self, t: Ticket, module: str, ev: Evidence, evidence) -> None:
        try:
            (dense, _sp), = encode_texts(self.sie, [f"{t.title} {t.summary_masked}"[:500]], trace_id=ev.incident_id,
                                         step="sie.encode.ticket")
            self.db.execute("INSERT OR REPLACE INTO ticket_vectors(ticket_id, pod, module, vec, created_at) VALUES (?,?,?,?,?)",
                            (t.ticket_id, t.pod, module, np.asarray(dense, dtype=np.float32).tobytes(), _now()))
        except SIEFatal:
            raise
        except Exception:  # noqa: BLE001  the vector is a cache; dedupe falls back to the key
            log.warning("could not store ticket vector for %s", t.ticket_id)

    def _link(self, iid: str, ticket_id: str | None, key: str, relation: str) -> None:
        if ticket_id:
            self.db.execute("INSERT OR REPLACE INTO ticket_links(incident_id, ticket_id, dedupe_key, relation, created_at) VALUES (?,?,?,?,?)",
                            (iid, ticket_id, key, relation, _now()))

    # ---- record ---------------------------------------------------------------------------------------------------------------------
    def _record(self, inc, msgs, ev: Evidence, decision: Decision, *, ticket=None, pending=None, guard=None, reply=None,
                total_ms: float | None = None) -> DecisionRecord:
        iid = inc["incident_id"]
        inputs = [{"wamid": m.wamid, "format": FORMAT.get(m.type, m.type.value),
                   "derived_by": (m.media.derived_by if m.media else None)} for m in msgs]
        timings = self.tracer.timings_for(iid)
        if total_ms is not None:
            timings["total"] = round(total_ms, 1)
        rec = DecisionRecord(
            incident_id=iid, trace_id=iid, chat_id=inc["chat_id"], message_ids=[m.wamid for m in msgs], sender=ev.sender,
            received_at=msgs[0].ts, inputs=inputs, language=ev.language, extraction=ev.entities, match=ev.matches,
            portal=_trim_portal(ev.portal), classification=ev.classification, sop=ev.sop, decision=decision, ticket=ticket,
            pending_action=pending, guard=guard, reply=reply, sie_calls=self.tracer.calls_for(iid), degraded=ev.degraded,
            timings_ms=timings)
        payload = rec.model_dump_json()
        self.db.execute("INSERT OR REPLACE INTO decision_records(incident_id, record_json, created_at) VALUES (?,?,?)",
                        (iid, payload, _now()))
        self.svc.save_output(iid, f"RECORD#{int(inc.get('attempts') or 0)}", rec.model_dump(mode="json"))
        log_audit(self.db, "agent", "decision", iid, {"rule": decision.rule_id, "action": decision.action.value,
                                                       "tier": decision.risk_tier.value})
        return rec


def _trim_portal(p: dict, n: int = 6000) -> dict:
    s = dumps(p)
    return p if len(s) <= n else {"available": p.get("available"), "note": "snapshot trimmed", "keys": list(p)}
