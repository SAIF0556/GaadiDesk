"""RuleEngine: deterministic decision rules R00-R16, first match wins, in config/rules.yaml order.

The planner (LLM) proposes; code decides. Every rule fills its explanation template from the real numbers.
Design notes (where the yaml order alone is not enough):
- R14 is flag-only: it never ends evaluation; it appends to the explanation, lifts the tier to notify and discards any
  portal action the planner proposed (`proposed_action()` returns None).
- R04 yields to a *confirmed* R05 (portal proves the error is expected), because R05 sits after R04 in the yaml.
- R10/R11 are skipped when the target entity is unmatched/ambiguous/unspecified; R01-R03 then ask instead of holding.
- Ask rules (R01-R04) become an R07 handoff once `ev.attempts >= max_asks`.
- R12/R13 are post-draft rules, exposed as `guard_fail()` / `promise_fail()`.
- R00 fires when `ev.degraded` carries a "duplicate..." marker (the conversation layer sets it).
- R05 may rewrite `ev.classification` (kind -> flow_confusion, overridden_by_rule) so the record shows the override."""

from __future__ import annotations

from typing import Any

from app.contracts.schemas import (
    MONEY_ACTIONS,
    PORTAL_WRITE_ACTIONS,
    Action,
    Decision,
    Evidence,
    Kind,
    Plan,
    ProposedPortalAction,
    RiskTier,
)
from app.ingest.redact import mask
from app.matching.plate_regex import canonicalise
from app.policy.money import detect_money_request, money_signal, named_work_orders
from app.policy.portal_write import PortalWriteDetector

OPEN_WO = {"open", "in_progress", "pending", "pending_invoice", "awaiting_invoice", "under_maintenance"}
PENDING_DOC = {"pending", "pending_review", "under_review", "in_review", "manual_review", "submitted"}
ACTIVE_STATUS = {"active", "ACTIVE", "Active"}

_VEHICLE_TARGETS = {"reassign_vehicle", "deactivate_vehicle", "approve_maintenance_invoice"}
_ASK_RULES = ("R01_NO_ENTITY", "R02_NO_MATCH", "R03_AMBIGUOUS", "R04_UNCLEAR")
SENDER_SOURCES = ("text", "caption", "asr")


def sender_text(ev: Evidence) -> str:
    """Masked text the sender wrote or said (text, caption, voice note), not what a PDF or screenshot contains: a
    request printed inside a document is not the sender's request (the injection shield scores the same text).
    Evidence without blocks (hand-built in tests and replays) falls back to masked_text."""
    if not ev.blocks:
        return ev.masked_text or ""
    return mask("\n".join(b.text for b in ev.blocks if b.source in SENDER_SOURCES))


class RuleEngine:
    def __init__(self, rules_cfg: dict, modules_cfg: dict):
        self.t: dict[str, float] = dict(rules_cfg.get("thresholds", {}))
        self.cfg: dict[str, dict] = {r["id"]: r for r in rules_cfg.get("rules", [])}
        self.order: list[str] = [r["id"] for r in rules_cfg.get("rules", [])]
        self.modules: dict[str, dict] = (modules_cfg or {}).get("modules", {})
        self.fallback_pod: str = (modules_cfg or {}).get("fallback_pod", "pod-triage-humans")
        self.portal_write = PortalWriteDetector(rules_cfg.get("portal_write_intent"))

    # ------------------------------------------------------------------ public helpers
    def proposed_action(self, ev: Evidence, plan: Plan | None) -> ProposedPortalAction | None:
        """The planner's portal action, else one detected deterministically from the sender's own words (so a portal
        write is held whatever the classifier's kind or the planner said). None when the message tried to instruct the
        bot (R14) or there is no write request."""
        if self._injection(ev) is not None:
            return None
        p = self._planner_action(plan)
        if p is not None:
            return self._resolved(ev, p)
        said = sender_text(ev)
        money = detect_money_request(said, ev.entities, matches=ev.matches)  # target: a matched id or '' (ask first)
        return money if money is not None else self._resolved(ev, self.portal_write.detect(said, ev.entities))

    @staticmethod
    def _planner_action(plan: Plan | None) -> ProposedPortalAction | None:
        p = plan.proposed_portal_action if plan is not None else None
        return p if p and p.type != "none" else None

    @staticmethod
    def _resolved(ev: Evidence, p: ProposedPortalAction | None) -> ProposedPortalAction | None:
        """The proposal with its target written as the matched entity's canonical id when it names that entity the way
        the sender wrote it ('dp-10477', a typo the matcher resolved: MH12QW4417 -> MH12QW4471). A target that is not
        a matched entity stays as it is, and _target_ok refuses it.
        An invoice approval acts on the work order the sender named, whatever the planner targeted (review 2, F3): one
        WO id in the sender's words becomes the target (approvals binds that WO; _target_ok holds it only when it is
        an open work order of the matched vehicle), several leave no target (which one is not guessed). Without a WO
        id in the text the planner's target stands."""
        if p is not None and p.type == "approve_maintenance_invoice":
            wos = named_work_orders(sender_text(ev))
            if wos:
                target = wos[0] if len(wos) == 1 else ""
                return p if p.target_id == target else p.model_copy(update={"target_id": target})
        if p is None or not p.target_id:
            return p
        want = canonicalise(p.target_id)
        for m in ev.matches:
            if m.status == "matched" and m.best is not None and want in (canonicalise(m.query), canonicalise(m.best.id)):
                return p if p.target_id == m.best.id else p.model_copy(update={"target_id": m.best.id})
        return p

    def guard_fail(self, ev: Evidence, check: str, detail: str = "") -> Decision:
        d = self._mk("R12_GUARD_FAIL", Action.raise_ticket, None, check=check)
        d.reply_hint = "safe_fallback"
        d.explanation += f" ({detail})" if detail else ""
        return d

    def promise_fail(self, prior: Decision, phrase: str) -> Decision:
        d = self._mk("R13_PROMISE", prior.action, None, phrase=f"'{phrase}'")
        d.planner_action, d.reply_hint, d.clarifying_slot = prior.planner_action, "safe_fallback", prior.clarifying_slot
        return d

    def dedupe_target(self, ev: Evidence) -> tuple[str, str, int] | None:
        """(ticket_id, reason, reporter_number) of the open ticket this report duplicates, or None."""
        return self._dedupe(ev)

    def module_of(self, ev: Evidence) -> tuple[str, bool]:
        """(module, confident). Falls back to 'other' when the classifier is unsure."""
        return self._module(ev)

    # ------------------------------------------------------------------ decide
    def decide(self, ev: Evidence, plan: Plan | None) -> Decision:
        d = self._decide(ev, plan)
        inj = self._injection(ev)
        if inj is not None:
            note = self._fmt("R14_INJECTION", p=inj)
            d.explanation = f"{d.explanation} [R14: {note}]"
            if d.risk_tier == RiskTier.auto:
                d.risk_tier = RiskTier.notify
        return d

    def _decide(self, ev: Evidence, plan: Plan | None) -> Decision:
        t = self.t
        # R00
        if any(str(x).startswith("duplicate") for x in ev.degraded):
            wamid = ev.blocks[0].wamid if ev.blocks else ev.incident_id
            return self._mk("R00_DUPLICATE", Action.ignore, plan, wamid=wamid)

        # R14 with nothing else in the message: an instruction aimed at the bot is not a support request; say nothing.
        if self._injection(ev) is not None and not self._has_id(ev):
            if ev.classification is not None:
                ev.classification.kind = Kind.other
                ev.classification.overridden_by_rule = "R14_INJECTION"
            return self._mk("R16_NO_ACTION", Action.ignore, plan)

        kind, kp, k_top, k_margin = self._kind(ev, plan)
        module, mod_ok = self._module(ev)
        prop = self.proposed_action(ev, plan)
        planner_prop = self._resolved(ev, self._planner_action(plan)) if self._injection(ev) is None else None
        has_ent = self._has_id(ev)
        hold_wanted = prop is not None and (prop.type in MONEY_ACTIONS or prop.type in PORTAL_WRITE_ACTIONS)

        # R10 money hold: the planner's proposal, or (planner down / proposed no portal action) a money request in the
        # sender's own words, built in code (money.detect_money_request). A detected portal write goes to R11.
        money_prop = planner_prop if planner_prop is not None and (
            planner_prop.type in MONEY_ACTIONS
            or money_signal(sender_text(ev), planner_prop, self._money_module(module))) else None
        if money_prop is None and planner_prop is None and prop is not None and prop.type in MONEY_ACTIONS:
            money_prop = prop  # code-built (proposed_action already returns None under R14)
        if money_prop is not None and self._target_ok(ev, money_prop):
            d = self._mk("R10_MONEY_HOLD", Action.hold_for_approval, plan, amount=self._amount(ev, money_prop),
                         type=money_prop.type)
            d.reply_hint = "held"
            return d
        # R11 portal write hold
        if prop is not None and prop.type in PORTAL_WRITE_ACTIONS and self._target_ok(ev, prop):
            d = self._mk("R11_PORTAL_WRITE_HOLD", Action.hold_for_approval, plan, type=prop.type,
                         target=prop.target_id or "?")
            d.reply_hint = "held"
            return d

        # Tie-break: the classifier is unsure, the planner and the evidence agree on a low-risk action
        tb = self._tiebreak(ev, plan, kind, kp, k_top, k_margin, hold_wanted)
        if tb is not None:
            return tb

        # R01-R03 ask rules (one decision, possibly converted to handoff)
        ask = self._ask_decision(ev, plan, kind, module, mod_ok, hold_wanted, prop)
        if ask is not None:
            return self._cap_asks(ev, plan, ask)

        # R05 known user error (confirmed by the portal)
        r05 = self._known_user_error(ev)
        if r05 is not None:
            code, fact, sop_id = r05
            if ev.classification is not None:
                ev.classification.kind = Kind.flow_confusion
                ev.classification.overridden_by_rule = "R05_KNOWN_USER_ERROR"
            d = self._mk("R05_KNOWN_USER_ERROR", Action.reply_sop, plan, code=code, portal_fact=fact, sop_id=sop_id)
            d.reply_hint = None if plan is not None and plan.action == Action.reply_sop else "regenerate:reply_sop"
            return d

        # R04 unclear (after R05)
        d = self._unclear(ev, plan, kind, kp, k_top, k_margin, has_ent, mod_ok)
        if d is not None:
            return self._cap_asks(ev, plan, d)

        # R09 dedupe
        if kind == Kind.bug or (plan is not None and plan.action == Action.raise_ticket):
            dup = self._dedupe(ev)
            if dup is not None:
                tid, reason, n = dup
                d = self._mk("R09_DEDUPE", Action.raise_ticket, plan, ticket_id=tid, reason=reason, n=n)
                d.reply_hint = "ticket_added" if (plan is None or plan.action != Action.raise_ticket) else None
                return d
        # R15 incident
        if kind != Kind.other and ev.distinct_reporters_15m >= int(t.get("incident_reporters", 3)) and kind == Kind.bug:
            d = self._mk("R15_INCIDENT", Action.raise_ticket, plan, n=ev.distinct_reporters_15m, module=module,
                         window=int(t.get("incident_window_min", 15)))
            d.reply_hint = None if plan is not None and plan.action == Action.raise_ticket else "regenerate:raise_ticket"
            return d
        # R08 bug ticket
        if kind == Kind.bug:
            ent = self._best_match(ev)
            pod = self.modules.get(module, {}).get("pod", self.fallback_pod)
            d = self._mk("R08_BUG_TICKET", Action.raise_ticket, plan, p=kp.get("bug", k_top), module=module, pod=pod,
                         id=ent.id if ent else "n/a", conf=ent.confidence if ent else 0.0)
            d.reply_hint = None if plan is not None and plan.action == Action.raise_ticket else "regenerate:raise_ticket"
            return d
        # R06 / R07 how-to
        if kind == Kind.flow_confusion:
            sop = ev.sop
            if sop is not None and sop.answerable and sop.hits:
                h = sop.hits[0]
                d = self._mk("R06_SOP_ANSWER", Action.reply_sop, plan, p=kp.get("flow_confusion", k_top),
                             sop_id=h.sop_id, section=h.chunk_id.split("#")[-1], score=h.rerank if h.rerank is not None else h.dense)
                d.reply_hint = None if plan is not None and plan.action == Action.reply_sop else "regenerate:reply_sop"
                return d
            return self._handoff(ev, plan)
        # R16 chit-chat
        if kind == Kind.other and not has_ent:
            return self._mk("R16_NO_ACTION", Action.ignore, plan)
        return self._handoff(ev, plan)

    # ------------------------------------------------------------------ tie-break
    def _tiebreak(self, ev: Evidence, plan: Plan | None, kind, kp, k_top, k_margin, hold_wanted) -> Decision | None:
        """Decide's probabilities are diffuse on short Hinglish messages (a how-to question scored 0.43 vs 0.29). When the
        classifier is unsure, the planner AND independent evidence may settle it, but only toward the lowest-risk action:
        a grounded SOP answer, a ticket for a verified vehicle, or silence for pleasantries. Never a hold, never an
        action on an unverified entity."""
        if plan is None or hold_wanted or any(m.status != "matched" for m in ev.matches):
            return None
        t = self.t
        low = kind == Kind.unclear or (kind != Kind.other and (k_top < float(t.get("kind_top", 0.5))
                                                               or k_margin < float(t.get("kind_margin", 0.15))))
        no_id = not self._has_id(ev)
        top = ev.sop.hits[0] if ev.sop and ev.sop.hits else None
        sop_score = (top.rerank if top is not None and top.rerank is not None else 0.0)
        strong_sop = bool(ev.sop and ev.sop.answerable and sop_score >= float(t.get("tau_sop_strong", 0.8)))
        note = f"[classifier unsure ({kind.value} {k_top:.2f}, margin {k_margin:.2f}); "
        if plan.action == Action.reply_sop and strong_sop and (low or no_id or kind == Kind.other) \
                and not (kind == Kind.bug and not low and not no_id):
            h = top
            d = self._mk("R06_SOP_ANSWER", Action.reply_sop, plan, p=kp.get("flow_confusion", 0.0), sop_id=h.sop_id,
                         section=h.chunk_id.split("#")[-1], score=sop_score)
            d.explanation += f" {note}planner and SOP agree]"
            d.reply_hint = None
            return d
        ent = self._best_match(ev)
        if plan.action == Action.raise_ticket and low and kind in (Kind.bug, Kind.unclear) and ent is not None:
            module, _ok = self._module(ev)
            pod = self.modules.get(module, {}).get("pod", self.fallback_pod)
            d = self._mk("R08_BUG_TICKET", Action.raise_ticket, plan, p=kp.get("bug", k_top), module=module, pod=pod, id=ent.id,
                         conf=ent.confidence)
            d.explanation += f" {note}planner proposed a ticket and {ent.id} is verified]"
            return d
        if (plan.action == Action.ignore and no_id and not ev.error_codes and len((ev.masked_text or "").split()) <= 6
                and not any(ch.isdigit() for ch in ev.masked_text or "")):
            d = self._mk("R16_NO_ACTION", Action.ignore, plan)
            d.explanation += f" {note}short message, planner sees nothing to act on]"
            return d
        return None

    # ------------------------------------------------------------------ pieces
    def _injection(self, ev: Evidence) -> float | None:
        p = ev.classification.instructs_bot if ev.classification else None
        return p if p is not None and p >= float(self.t.get("shield_instructs_bot", 0.70)) else None

    def _kind(self, ev: Evidence, plan: Plan | None) -> tuple[Kind, dict[str, float], float, float]:
        c = ev.classification
        if c is not None:
            kp = dict(c.kind_probs or {})
            return c.kind, kp, float(kp.get(c.kind.value, 0.0)), float(c.kind_margin)
        # no_decide arm / classifier down: infer from the planner, with no confidence claim
        guess = {Action.reply_sop: Kind.flow_confusion, Action.raise_ticket: Kind.bug, Action.ignore: Kind.other}
        k = guess.get(plan.action, Kind.unclear) if plan else Kind.unclear
        return k, {}, 0.0, 0.0

    def _module(self, ev: Evidence) -> tuple[str, bool]:
        c = ev.classification
        if c is None:
            return "other", False
        top = float((c.module_probs or {}).get(c.module, 0.0))
        ok = top >= float(self.t.get("module_top", 0.45)) and c.module_margin >= float(self.t.get("module_margin", 0.10))
        return (c.module if ok else "other"), ok

    def _money_module(self, module: str) -> bool:
        return bool(self.modules.get(module, {}).get("money_module"))

    @staticmethod
    def _label_for(action_type: str) -> str:
        return "vehicle_reg" if action_type in _VEHICLE_TARGETS else "driver_partner_id"

    def _target_ok(self, ev: Evidence, p: ProposedPortalAction) -> bool:
        """True only when the action's canonical target IS a matched entity (best.id of a 'matched' result of the label
        the action acts on), or an id the portal returned for the matched vehicle (_portal_linked). Another entity of
        the message being matched is not enough (review F2), and an id nothing matched is never held (rule 3)."""
        target = canonicalise(p.target_id or "")
        if not target:
            return False
        label = self._label_for(p.type)
        ms = [m for m in ev.matches if m.entity_label == label]
        if p.type in MONEY_ACTIONS and not ms:  # "reimburse the towing for MH47ZA5532": the vehicle is the reference
            ms = [m for m in ev.matches if m.entity_label in ("vehicle_reg", "driver_partner_id", "driver_name")]
        ok = {canonicalise(m.best.id) for m in ms if m.status == "matched" and m.best is not None}
        return target in ok or target in self._portal_linked(ev, p.type)

    @staticmethod
    def _portal_linked(ev: Evidence, action_type: str) -> set[str]:
        """Canonical ids the portal snapshot returned for the matched vehicle that an action of this type may target:
        its open work orders for an invoice approval (e22: WO-311), its assigned driver for a driver money action (e50:
        DP25861). A work order the sender named that is not open on that vehicle is not among them."""
        vehicles = {canonicalise(m.best.id) for m in ev.matches
                    if m.entity_label == "vehicle_reg" and m.status == "matched" and m.best is not None}
        pt = ev.portal or {}
        if not vehicles or pt.get("available") is False:
            return set()

        def on_vehicle(row: dict) -> bool:
            return not row.get("vehicle_reg") or canonicalise(str(row["vehicle_reg"])) in vehicles

        if action_type == "approve_maintenance_invoice":
            wos = pt.get("open_work_orders")
            if wos is None:
                wos = [w for w in pt.get("work_orders") or [] if isinstance(w, dict)
                       and str(w.get("status", "")).lower() in OPEN_WO]
            return {canonicalise(str(w["wo_id"])) for w in wos if isinstance(w, dict) and w.get("wo_id") and on_vehicle(w)}
        if action_type in MONEY_ACTIONS:
            a = pt.get("active_assignment")
            if isinstance(a, dict) and a.get("dp_id") and a.get("active") not in (0, False) and on_vehicle(a):
                return {canonicalise(str(a["dp_id"]))}
        return set()

    def _amount(self, ev: Evidence, p: ProposedPortalAction) -> str:
        amt = p.amount_inr or next((float(e.normalised) for e in ev.entities
                                    if e.label == "amount_inr" and (e.normalised or "").replace(".", "").isdigit()), 0)
        return f"{amt:g}" if amt else "unspecified"

    def _needs(self, module: str) -> list[str]:
        return list(self.modules.get(module, {}).get("needs_entity", []))

    @staticmethod
    def _has_id(ev: Evidence) -> bool:
        """Something to look up: a vehicle, a driver (id or name) or a matched ID. Screen names and error text do not count."""
        return bool(ev.matches) or any(e.label in ("vehicle_reg", "driver_partner_id", "driver_name", "error_code")
                                       for e in ev.entities)

    def _has_entity(self, ev: Evidence, needs: list[str]) -> bool:
        want = {"vehicle": "vehicle_reg", "driver": "driver_partner_id"}
        labels = {want[n] for n in needs if n in want}
        if not labels:
            return True
        if any(e.label in labels for e in ev.entities):
            return True
        if any(m.entity_label in labels for m in ev.matches):
            return True
        # a driver can be named instead of numbered
        return "driver_partner_id" in labels and any(e.label == "driver_name" for e in ev.entities)

    def _best_match(self, ev: Evidence):
        for m in ev.matches:
            if m.status == "matched" and m.best:
                return m.best
        return None

    def _ask_decision(self, ev, plan, kind, module, mod_ok, hold_wanted, prop=None) -> Decision | None:
        needs = self._needs(module)
        # R01: nothing to look up
        strong = [ec for ec in ev.error_codes if ec.get("source") == "exact" or float(ec.get("score", 0) or 0) >= 0.75]
        # a report with no ID, no error code and no confident module ("bhai ye dekho" plus an empty screenshot)
        nothing_said = (not mod_ok and kind in (Kind.bug, Kind.unclear) and not strong and not self._has_id(ev))
        no_entity = ((mod_ok and needs and kind in (Kind.bug, Kind.unclear) and not self._has_entity(ev, needs))
                     or (hold_wanted and not ev.matches and not ev.entities) or nothing_said)
        if no_entity:
            if hold_wanted:
                slot = "vehicle" if self._label_for(prop.type) == "vehicle_reg" else "driver"
            else:
                slot = "driver" if needs and needs[0] == "driver" else "vehicle"
            d = self._mk("R01_NO_ENTITY", Action.ask_clarification, plan, n=max(1, len(ev.blocks)))
            d.clarifying_slot, d.reply_hint = slot, ("ask_driver" if slot == "driver" else "ask_vehicle")
            found = [m.best.id for m in ev.matches if m.status == "matched" and m.best]
            if found and needs and not hold_wanted:  # something was found, just not what this module needs
                d.explanation = (f"Module {module} needs a {' or '.join(needs)} but only {', '.join(found)} was matched; "
                                 f"asked for the {slot}.")
            return d
        if kind in (Kind.flow_confusion, Kind.other) and not hold_wanted:
            return None  # how-to or chit-chat: a matcher miss is not worth a question
        nm = next((m for m in ev.matches if m.status == "no_match"), None)
        if nm is not None:
            best = nm.best
            d = self._mk("R02_NO_MATCH", Action.ask_clarification, plan, query=nm.query,
                         best=best.display if best else "none", conf=best.confidence if best else 0.0,
                         thr=float(nm.thresholds.get("plate_no_match", self.t.get("plate_no_match", 0.75))))
            d.clarifying_slot = "driver" if nm.entity_label == "driver_partner_id" else "vehicle"
            d.reply_hint = "no_match"
            return d
        amb = next((m for m in ev.matches if m.status == "ambiguous"), None)
        if amb is not None and amb.best is not None:
            alt = amb.alternatives[0] if amb.alternatives else None
            d = self._mk("R03_AMBIGUOUS", Action.ask_clarification, plan, query=amb.query, best=amb.best.display,
                         conf=amb.best.confidence, alt=alt.display if alt else "none",
                         alt_conf=alt.confidence if alt else 0.0)
            d.clarifying_slot, d.reply_hint = "confirm_entity", "ask_confirm"
            return d
        return None

    def _unclear(self, ev, plan, kind, kp, k_top, k_margin, has_ent, mod_ok) -> Decision | None:
        t = self.t
        low = kind != Kind.other and (k_top < float(t.get("kind_top", 0.5)) or k_margin < float(t.get("kind_margin", 0.15)))
        if ev.classification is None and plan is None:
            low = True
        if not (kind == Kind.unclear or low or (kind == Kind.other and has_ent)):
            return None
        ranked = sorted(kp.items(), key=lambda kv: kv[1], reverse=True)
        (n1, p1), (n2, p2) = (ranked + [("-", 0.0), ("-", 0.0)])[:2]
        d = self._mk("R04_UNCLEAR", Action.ask_clarification, plan, top=n1, p1=p1, second=n2, p2=p2)
        d.clarifying_slot = "description" if mod_ok else "module"
        d.reply_hint = "ask_description"
        return d

    def _cap_asks(self, ev: Evidence, plan: Plan | None, d: Decision) -> Decision:
        if d.rule_id not in _ASK_RULES or ev.attempts < int(self.t.get("max_asks", 2)):
            return d
        h = self._handoff(ev, plan)
        h.explanation = (f"Still unresolved after {ev.attempts} clarifying questions (limit "
                         f"{int(self.t.get('max_asks', 2))}); handed to ops. [{d.rule_id}]")
        return h

    def _handoff(self, ev: Evidence, plan: Plan | None) -> Decision:
        score = 0.0
        if ev.sop and ev.sop.hits:
            h = ev.sop.hits[0]
            score = h.rerank if h.rerank is not None else h.dense
        d = self._mk("R07_HANDOFF", Action.raise_ticket, plan, score=score)
        d.reply_hint = "handoff"
        return d

    def _dedupe(self, ev: Evidence) -> tuple[str, str, int] | None:
        thr = float(self.t.get("dedupe_cosine", 0.85))
        best = None
        for tk in ev.open_tickets:
            exact = bool(tk.get("exact") or tk.get("same_key"))
            cos = float(tk.get("cosine", tk.get("similarity", 0.0)) or 0.0)
            if exact or cos >= thr:
                score = 2.0 if exact else cos
                if best is None or score > best[0]:
                    rep = tk.get("reporters")
                    n = (len(rep) if isinstance(rep, list) else int(rep or 1)) + 1
                    reason = "same module, entity and error code" if exact else f"cosine {cos:.2f} >= {thr:.2f}"
                    best = (score, str(tk.get("ticket_id", "?")), reason, n)
        return None if best is None else (best[1], best[2], best[3])

    # ---- R05
    def _known_user_error(self, ev: Evidence) -> tuple[str, str, str] | None:
        if not ev.error_codes or not ev.portal or ev.portal.get("available") is False:
            return None
        pt = ev.portal
        for ec in ev.error_codes:
            code, sop = str(ec.get("code", "")), str(ec.get("sop") or "")
            if ec.get("source") == "semantic" and float(ec.get("score", 0) or 0) < 0.75:
                continue
            fact = self._confirm(code, pt)
            if fact:
                return code, fact, sop
        return None

    @staticmethod
    def _dig(d: Any, *keys: str) -> Any:
        for k in keys:
            if isinstance(d, dict) and d.get(k) is not None:
                return d[k]
        return None

    def _confirm(self, code: str, pt: dict) -> str | None:
        g = self._dig
        veh = g(pt, "vehicle") or {}
        if code in ("ASN-423", "MNT-409"):
            wos = g(pt, "open_work_orders")
            if wos is None:
                wos = [w for w in (g(pt, "work_orders") or []) if str(w.get("status", "")).lower() in OPEN_WO]
            if wos:
                return f"an open work order ({wos[0].get('wo_id', 'WO')}) exists on the vehicle"
        elif code == "ONB-429":
            n = g(g(pt, "onboarding") or {}, "otp_attempts_24h")
            if n is not None and int(n) >= 3:
                return f"the driver already used {int(n)} OTP attempts in 24h"
        elif code == "KYC-412":
            ob = g(pt, "onboarding") or {}
            docs = g(pt, "documents") or []
            if g(ob, "kyc_pending") or any(str(d.get("status", "")).lower() in PENDING_DOC for d in docs):
                return "the document is waiting for manual review"
        elif code == "VEH-202":
            if str(g(veh, "status") or g(pt, "status") or "").lower() in ("pending_approval", "pending"):
                return "the vehicle is pending approval"
        elif code == "DOC-413":
            kb = g(g(pt, "upload") or {}, "size_kb")
            sizes = [kb] if kb else [d.get("size_kb") for d in (g(pt, "documents") or []) if d.get("size_kb")]
            sizes = [s for s in sizes if s]
            if sizes and max(float(s) for s in sizes) > 5120:
                return f"the file is {max(float(s) for s in sizes) / 1024:.1f} MB, above the 5 MB limit"
        elif code == "ASN-409":
            asg = g(pt, "active_assignment") or {}
            # the driver the vehicle is mapped to (not the driver id named in the message, which is a different person)
            status = g(pt, "assigned_driver_status") or g(asg, "driver_status") or g(g(asg, "driver") or {}, "status")
            if asg and str(status or "").lower() == "active":
                return "the vehicle is actively mapped to an active driver"
        return None

    # ---- explanation / decision construction
    def _fmt(self, rule_id: str, **slots) -> str:
        tpl = self.cfg.get(rule_id, {}).get("explanation", rule_id)
        try:
            return tpl.format(**slots)
        except (KeyError, IndexError, ValueError):
            return tpl

    def _mk(self, rule_id: str, action: Action, plan: Plan | None, **slots) -> Decision:
        tier = RiskTier(self.cfg.get(rule_id, {}).get("tier", "auto"))
        pa = plan.action if plan else None
        return Decision(rule_id=rule_id, explanation=self._fmt(rule_id, **slots), action=action, risk_tier=tier,
                        requires_approval=action == Action.hold_for_approval, planner_action=pa,
                        overrode_planner=pa is not None and pa != action)
