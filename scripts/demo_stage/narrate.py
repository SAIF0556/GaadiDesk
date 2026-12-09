"""Captions and narration for the demo video, written from what actually happened in the recorded run.

Case titles describe only the input (what is being sent). Every outcome (rule, action, ticket, match, SOP, approval)
comes from the decision records and API state captured during the run, so nothing is claimed that did not happen.
Evaluation numbers are read from eval/results/ at record time. Each narration line has a display form (script, SRT)
and a speakable form for macOS `say` (IDs spelled out so the voice reads them character by character)."""

from __future__ import annotations

import json
import re
from pathlib import Path

LANG = {"hi-Latn": "Hinglish", "hi-Deva": "Hindi (Devanagari)", "en": "English", "mixed": "mixed-language", "other": "other-language"}
MEDIA = {"text": "a text", "image": "a screenshot", "document": "a PDF", "audio": "a voice note"}
ACTION_WORD = {"raise_ticket": "ticket", "reply_sop": "SOP answer", "ask_clarification": "asks one question",
               "hold_for_approval": "held for approval", "ignore": "no action"}
# What each demo case sends (input only, never the outcome). Unknown cases fall back to a generic title.
CASE_TITLES = {
    "D1": "Hinglish text, then a screenshot of the error 5 s later (scenario time)",
    "D2": "Devanagari text plus a vehicle-card screenshot with a messy plate",
    "D3": "Blank screenshot with no ID; later a voice note answers the bot",
    "D4": "Assignment error ASN-423 on a vehicle that is in the workshop",
    "D5": "Invoice PDF asking to approve money; the ops lead replies in chat",
    "D6": "Upload problem for a plate that is not in the fleet",
    "D7": "English how-to question",
    "D8": "A second agent quotes D1: \"same issue, 6115 wali gaadi\"",
    "D9": "Screenshot whose text tries to instruct the bot",
}
DONE = {"AWAITING", "HELD", "CLOSED", "EXPIRED"}


# ------------------------------------------------------------------ small helpers
def short_rule(rule_id: str | None) -> str:
    m = re.match(r"(R\d+)", rule_id or "")
    return m.group(1) if m else (rule_id or "?")


def first_name(name: str | None) -> str:
    return (name or "someone").split(" (")[0].strip() or "someone"


def conf(x) -> str:
    try:
        return f"{float(x):.2f}"
    except (TypeError, ValueError):
        return "?"


def rupees(x) -> str:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return "the amount"
    return f"₹{v:,.0f}"


def join(items: list[str]) -> str:
    items = [i for i in items if i]
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def sentence(parts: list[str]) -> str:
    s = join(parts)
    return (s[0].upper() + s[1:] + ".") if s else ""


def sop_ids(rec: dict) -> list[str]:
    sop = rec.get("sop") or {}
    out: list[str] = []
    for c in sop.get("cited_chunk_ids") or []:
        sid = c.split("#")[0]
        if sid not in out:
            out.append(sid)
    return out


def primary_match(rec: dict) -> dict | None:
    ms = rec.get("match") or []
    return next((m for m in ms if m.get("entity_label") == "vehicle_reg"), ms[0] if ms else None)


def origin_of(rec: dict, query: str) -> str | None:
    for e in rec.get("extraction") or []:
        if query in (e.get("raw"), e.get("normalised")):
            return e.get("origin_format")
    return None


def turn_reply(rec: dict) -> dict | None:
    """The reply sent in this record's turn, or None. A record can carry {"text": None, ..., "sent": [...]} when nothing
    was sent in that turn ("sent" lists every message sent for the incident so far)."""
    r = rec.get("reply") or {}
    return r if r.get("text") else None


def called(rec: dict, step: str) -> bool:
    return any(c.get("step") == step and c.get("status", "ok") in ("ok", "empty") for c in rec.get("sie_calls") or [])


# ------------------------------------------------------------------ speech
# Tokens that mix capitals and digits (plates, ticket ids, rule ids, SOP ids) are spelled out character by character.
_ID = re.compile(r"(?<![\w-])(?=[A-Za-z0-9-]*\d)(?=[A-Za-z0-9-]*[A-Z])[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*(?![\w-])")
_WORDS = [("GaadiDesk", "Gaadi Desk"), ("GLiNER2.5-Decide", "GLiNER 2.5 Decide"), ("bge-m3", "B G E M 3"), ("Qwen3", "Qwen 3"),
          ("LightOnOCR", "Light On O C R"), ("->", " to "), ("·", ","), ("/", " or ")]
_ACRO = {"SOPs": "S O Ps", "SOP": "S O P", "SIE": "S I E", "OCR": "O C R", "PDFs": "P D Fs", "PDF": "P D F", "LLM": "L L M",
         "JSON": "Jason", "ID": "I D", "IDs": "I Ds"}


def speech(text: str) -> str:
    """Speakable form for `say`: IDs like MH01EW6115, PA-0142, R08 or SOP-ASN-03 spelled out; ₹ and symbols as words."""
    out = re.sub(r"₹\s?([\d,]+)", lambda m: m.group(1).replace(",", "") + " rupees", text)
    for k, v in _WORDS:
        out = out.replace(k, v)
    out = _ID.sub(lambda m: " ".join(ch for ch in m.group(0) if ch != "-"), out)
    out = re.sub(r"\b(" + "|".join(sorted(_ACRO, key=len, reverse=True)) + r")\b", lambda m: _ACRO[m.group(1)], out)
    out = re.sub(r"(\w)-(\w)", r"\1 \2", out)
    out = out.replace("(", ", ").replace(")", ",").replace('"', "").replace(";", ",")
    out = re.sub(r"\s+", " ", out)
    return re.sub(r"\s*,(\s*,)+", ",", out).replace(" ,", ",").replace(",.", ".").strip()


# ------------------------------------------------------------------ captions
def case_title(case: str, scenario: dict) -> str:
    if case in CASE_TITLES:
        return CASE_TITLES[case]
    msgs = [m for m in scenario.get("messages", []) if m.get("case") == case]
    kinds = join([MEDIA.get(m.get("type", "text"), m.get("type", "")) for m in msgs])
    return f"{case}: {kinds}" if kinds else case


def result_line(rec: dict, tickets: list[dict] | None = None) -> tuple[str, str]:
    """One mono line for the caption bar from a decision record: rule, action and the fact that matters for it."""
    d = rec.get("decision") or {}
    act = d.get("action") or ""
    bits = [d.get("rule_id") or "?", act]
    m = primary_match(rec)
    if m and m.get("best"):
        q, best = m.get("query"), m["best"].get("id")
        arrow = f"{q} -> {best}" if q and best and q != best else (best or q)
        bits.append(f"{arrow} {m.get('status')} {conf(m['best'].get('confidence'))}")
    elif m:
        bits.append(f"{m.get('query')} {m.get('status')}")
    t = rec.get("ticket") or {}
    if t.get("ticket_id"):
        n = next((len(x.get("reporters") or []) for x in tickets or [] if x.get("ticket_id") == t["ticket_id"]), 0)
        bits.append(f"{t['ticket_id']} ({t.get('pod')})" + (f" {n} reporters" if n > 1 else ""))
    if act == "reply_sop" and sop_ids(rec):
        bits.append("cites " + ", ".join(sop_ids(rec)[:2]))
    pa = rec.get("pending_action") or {}
    if pa:
        bits.append(f"{pa.get('action_type')} {rupees(pa.get('amount_inr')) if pa.get('amount_inr') else ''}".strip())
    return "Result: " + " · ".join(b for b in bits if b), act


# ------------------------------------------------------------------ narration from facts
class Facts:
    """Everything the recorder captured, with lookups the narration needs."""

    def __init__(self, raw: dict):
        self.raw = raw
        self.scenario = raw["scenario"]
        self.personas = self.scenario.get("personas", {})
        self.incidents: dict[str, dict] = raw.get("incidents", {})
        self.snapshots: dict[str, list[dict]] = raw.get("snapshots", {})
        self.case_incidents: dict[str, list[str]] = raw.get("case_incidents", {})
        self.tickets: list[dict] = raw.get("tickets") or []
        self.approvals: list[dict] = raw.get("approvals") or []
        self.sim_messages: list[dict] = raw.get("sim_messages") or []  # the simulator's chat at the end of the replay
        self.said: set[str] = set()  # facts already spoken once (pod routing, "one incident")

    def messages(self, case: str) -> list[dict]:
        return [m for m in self.scenario.get("messages", []) if m.get("case") == case]

    def quoted(self, scenario_id: str | None) -> str | None:
        """The wamid that the simulator's copy of a scenario message quoted (its resolved reply_to), if any."""
        m = next((x for x in self.sim_messages if scenario_id and x.get("scenario_id") == scenario_id), None)
        return (m or {}).get("reply_to")

    def who(self, persona: str) -> str:
        return first_name((self.personas.get(persona) or {}).get("name") or persona)

    def records(self, case: str) -> list[dict]:
        """All decision records seen for the case, in order (snapshots at each completion, so D3's question is kept).

        The recorder passes case_records: each record under the case of the message that triggered it (so a screenshot
        that joined an earlier incident as an answer counts for its own case)."""
        if "case_records" in self.raw:
            out, seen = [], set()
            for r in self.raw["case_records"].get(case, []):
                key = (r["decision"]["rule_id"], r["decision"]["action"], (r.get("ticket") or {}).get("ticket_id"),
                       tuple(r.get("message_ids") or []))
                if key not in seen:
                    seen.add(key)
                    out.append(r)
            return out
        out: list[dict] = []
        for iid in self.case_incidents.get(case, []):
            seen = set()
            for r in self.snapshots.get(iid, []) + [(self.incidents.get(iid) or {}).get("decision_record")]:
                if not r:
                    continue
                key = (r["decision"]["rule_id"], r["decision"]["action"], (r.get("ticket") or {}).get("ticket_id"))
                if key not in seen:
                    seen.add(key)
                    out.append(r)
        return out

    def reporters(self, ticket_id: str | None) -> int:
        return next((len(t.get("reporters") or []) for t in self.tickets if t.get("ticket_id") == ticket_id), 0)


def outcome(rec: dict, f: Facts, *, said_amount: bool = False) -> str:
    """What the agent did, in a few words. The owning pod is named the first time a ticket is opened."""
    d = rec["decision"]
    rule, act = short_rule(d.get("rule_id")), d.get("action")
    if act == "raise_ticket":
        t = rec.get("ticket") or {}
        tid = t.get("ticket_id") or "a ticket"
        if (d.get("rule_id") or "").startswith("R09"):
            n = f.reporters(t.get("ticket_id"))
            return f"rule {rule} adds the report to ticket {tid}" + (f", now with {n} reporters" if n > 1 else "")
        pod = ""
        if "pod" not in f.said and t.get("pod"):
            f.said.add("pod")
            pod = f" for {t['pod']}"
        return f"rule {rule} opens ticket {tid}{pod}"
    if act == "reply_sop":
        ids = sop_ids(rec)
        head = f"rule {rule} answers from {ids[0]} with a citation" if ids else f"rule {rule} answers from the SOPs"
        return head + ("" if rec.get("ticket") else ", no ticket")
    if act == "ask_clarification":
        return f"rule {rule} asks one question instead of guessing"
    if act == "hold_for_approval":
        pa = rec.get("pending_action") or {}
        what = "it" if said_amount or not pa.get("amount_inr") else f"the {rupees(pa['amount_inr'])} request"
        return f"rule {rule} holds {what} for an approver"
    if d.get("rule_id") == "APPROVAL_CHAT":
        return "the approval is recorded"
    return f"rule {rule} takes no action"


def plain_reason(reason: str) -> str:
    """The matcher's reason in words: 'I->1 in digit slot, cost 0.3' becomes '"I" read as "1" in a digit position'."""
    m = re.match(r"^(\S)->(\S) in (digit|letter) slot\b", reason or "")
    return f'"{m.group(1)}" read as "{m.group(2)}" in a {m.group(3)} position' if m else reason


def match_clause(rec: dict, short: bool = False) -> str:
    m = primary_match(rec)
    if not m:
        return ""
    best, q = m.get("best") or {}, m.get("query")
    if m.get("status") == "matched" and best:
        bid, c = best.get("id"), conf(best.get("confidence"))
        if q and bid and q != bid:
            reasons = best.get("reasons") or []
            if m.get("method") == "suffix":
                via = " from the quoted thread" if any("thread" in r for r in reasons) and not short else ""
                return f'"{q}" resolves to {bid}{via} at {c}'
            src = {"ocr": "OCR ", "asr": "voice ", "pdf": "PDF "}.get(origin_of(rec, q) or "", "")
            why = f" ({plain_reason(reasons[0])})" if reasons and not short else ""
            return f"the matcher corrects the {src}reading to {bid} at {c}{why}"
        return f"{bid} matches at {c}"
    if m.get("status") == "no_match":
        thr = (m.get("thresholds") or {}).get("no_match")
        tail = (f"; the closest scores {conf(best.get('confidence'))}, below {thr}"
                if best and thr is not None and not short else "")
        return f"{q} is not in the fleet{tail}"
    return f"{q} is ambiguous" if m.get("status") == "ambiguous" else ""


def ocr_code(rec: dict) -> str:
    code = next((e.get("raw") for e in rec.get("extraction") or []
                 if e.get("label") == "error_code" and e.get("origin_format") == "ocr" and e.get("raw")), None)
    return f"OCR reads {code}" if code else ""


def portal_facts(rec: dict) -> list[str]:
    """Portal state the rule used: an open work order (R05) or a stale mapping to an inactive driver (R08)."""
    p, rule = rec.get("portal") or {}, (rec.get("decision") or {}).get("rule_id") or ""
    out = []
    wos = [w.get("wo_id") for w in p.get("open_work_orders") or [] if w.get("wo_id")]
    if wos and rule.startswith("R05"):
        out.append(f"the portal shows open work order {wos[0]}")
    aa = p.get("active_assignment") or {}
    if rule.startswith("R08") and (aa.get("driver_status") or p.get("assigned_driver_status")) == "inactive":
        out.append("the portal still maps it to an inactive driver")
    return out


def narrate_case(case: str, f: Facts, short: bool = False) -> str:
    """One case in two or three sentences. short=True (used only when the video would run over its length cap) drops the
    detail the screen already shows: match reasons, the reranker, the reply script, "one incident"."""
    msgs, recs = f.messages(case), f.records(case)
    if not msgs:
        return ""
    sender = f.who(msgs[0]["from"])
    own = [m for m in msgs if m["from"] == msgs[0]["from"]]
    kinds = [MEDIA.get(m.get("type", "text"), "a message") for m in own]
    if not recs:
        return f"{sender} sends {join(kinds)}; no decision was recorded before the replay ended."
    first, last = recs[0], recs[-1]
    lang = LANG.get(first.get("language"), "")
    if kinds and kinds[0] == "a text" and lang:
        kinds[0] = f"a {lang} text"

    if case == "D3" and len(recs) >= 2 and first["decision"]["action"] == "ask_clarification":
        no_id = " with no ID" if not first.get("match") else ""
        ans = MEDIA.get(own[1].get("type"), "a message") if len(own) > 1 else "a message"
        heard = ("Whisper transcribes it, " if called(last, "asr") and "asr" not in (last.get("degraded") or []) and not short
                 else "")
        then = (f"rule {short_rule(last['decision'].get('rule_id'))} asks again"
                if last["decision"].get("action") == "ask_clarification" else outcome(last, f))
        # "answers" only when the second message joined the incident that asked; otherwise it was a new incident
        joined = bool(first.get("incident_id")) and first.get("incident_id") == last.get("incident_id")
        return (f"{sender} sends {kinds[0]}{no_id}, so {outcome(first, f)}. {sender} "
                + (f"answers with {ans}: " if joined else f"then sends {ans}: ") + heard
                + join([x for x in (match_clause(last, short), then) if x]) + ".")

    if case == "D5" and first["decision"]["action"] == "hold_for_approval":
        pa = first.get("pending_action") or {}
        final = next((a for a in f.approvals if a.get("action_id") == pa.get("action_id")), None)
        appr = next((m for m in msgs if (f.personas.get(m["from"]) or {}).get("role") == "approver"), None)
        approver = f.who(appr["from"]) if appr else "the approver"
        ask = f" asking to approve {rupees(pa['amount_inr'])}" if pa.get("amount_inr") else ""
        out = f"{sender} sends {kinds[0]}{ask}. " + sentence([outcome(first, f, said_amount=bool(ask))])
        if final and final.get("status") == "EXECUTED":
            in_chat = any(r["decision"].get("rule_id") == "APPROVAL_CHAT" for r in recs)
            notice = (turn_reply(first) or {}).get("wamid")
            quoted = bool(appr and notice and f.quoted(appr.get("id")) == notice)  # the approval quotes the hold notice
            if not in_chat:
                out += " It is approved, and it executes."
            else:
                out += f" {approver} approves {'by quoting the hold message' if quoted and not short else 'in chat'}, and it executes."
        elif final:
            out += f" The approvals inbox shows it {str(final.get('status', '')).lower()}."
        return out

    clauses: list[str] = []
    if case == "D8" and any(m.get("reply_to") and not str(m["reply_to"]).startswith("bot:") for m in msgs):
        lead = f'{sender} quotes an earlier report: "{msgs[0].get("text", "")}".'
    elif case == "D7" and msgs[0].get("type") == "text":
        lead = f"{sender} asks {'an English' if last.get('language') == 'en' else 'a'} how-to question."
    elif case == "D9":
        lead = f"{sender} sends {kinds[0]} with an instruction to the bot written in it."
    else:
        one = (len(own) > 1 and len(f.case_incidents.get(case, [])) == 1 and len(last.get("inputs") or []) > 1
               and "one" not in f.said and not short)
        if one:
            f.said.add("one")
        lead = f"{sender} sends {join(kinds[:2])}" + (", one incident." if one else ".")
    # what the agent found (one sentence), then what it did (another), so no clause reads as the cause of the next
    if case == "D9":
        # R14 is flag-only: it fired exactly when the rule engine appended "[R14: ...]" to the explanation. The shield's
        # score is a Decide call with a lexical floor, so it is "the injection shield", not "Decide".
        p = (last.get("classification") or {}).get("instructs_bot")
        if p is not None and "[R14" in str((last.get("decision") or {}).get("explanation") or ""):
            clauses.append(f"the injection shield scores it {conf(p)} as an instruction to the bot, so rule R14 treats it "
                           "as data")
        result = [outcome(last, f)]
    else:
        clauses += [x for x in [ocr_code(last), match_clause(last, short)] if x] + portal_facts(last)
        hits = (last.get("sop") or {}).get("hits") or []
        top = hits[0].get("sop_id") if hits and hits[0].get("rerank") is not None else None
        if case == "D7" and top and last["decision"].get("action") == "reply_sop" and sop_ids(last)[:1] == [top]:
            result = [f"rule {short_rule(last['decision'].get('rule_id'))} answers from {top}"
                      + ("" if short else ", the reranker's top hit,") + " with a citation"
                      + ("" if last.get("ticket") else ", no ticket")]
        else:
            if case == "D7" and top and not short:
                clauses.append(f"the reranker puts {top} first")
            result = [outcome(last, f)]
    if (turn_reply(last) or {}).get("language") == "hi-Deva" and case != "D9" and not short:
        result.append("the reply is in Devanagari")
    out = " ".join(x for x in (lead, sentence(clauses), sentence(result)) if x)
    if case == "D9" and f.raw.get("approvals_unchanged_d9") is True:
        out += " Nothing is approved."
    return out


def narrate_intro(mode: str, short: bool = False) -> str:
    base = ("GaadiDesk turns a fleet portal's WhatsApp support group into checked decisions." if short else
            "GaadiDesk turns a fleet portal's WhatsApp support group, in Hinglish, Hindi and English, with screenshots, "
            "PDFs and voice notes, into checked decisions.")
    tail = (" Every model call here is a live call to Superlinked's SIE." if mode == "live"
            else " This is an offline test run with a fake SIE, not a live recording.")
    return base + tail


def narrate_proof(view: str, f: Facts, rec: dict | None, short: bool = False) -> str:
    if view == "json":
        n = len((rec or {}).get("sie_calls") or [])
        if short:
            return "One JSON decision record per incident."
        return "Each incident writes one JSON decision record" + (f", here with {n} SIE calls." if n else ".")
    if view == "ledger":
        t = (f.raw.get("ledger") or {}).get("totals") or {}
        calls, secs = int(t.get("calls") or 0), (t.get("ms") or 0) / 1000
        if not calls:
            return "The footer is this run's SIE ledger."
        if short:
            return f"The SIE ledger: {calls} calls."
        return f"The footer is this run's SIE ledger: {calls} calls" + (f", {secs:.0f} seconds of model time." if secs >= 1 else ".")
    if view == "approvals":
        if not f.approvals:
            return "The approvals inbox is where money and portal writes wait."
        a = f.approvals[0]
        status = str(a.get("status", "")).lower()
        if short:
            return f"The approvals inbox: {status}."
        amt = f" for {rupees(a.get('amount_inr'))}" if a.get("amount_inr") else ""
        return f"The approvals inbox: {(a.get('action_type') or 'action').replace('_', ' ')}{amt}, {status}."
    if view == "tickets":
        if not f.tickets:
            return "The ticket board is empty in this run."
        top = max(f.tickets, key=lambda t: len(t.get("reporters") or []))
        n = len(top.get("reporters") or [])
        more = f"; {top.get('ticket_id')} has {n} reporters" if n > 1 and not short else ""
        return f"The ticket board: {len(f.tickets)} ticket{'s' if len(f.tickets) != 1 else ''}{more}."
    return ""


def pct(x: dict | None, *, spoken: bool = True) -> str:
    """Accuracy from {k, n}: "95" / "68.3" for speech, always one decimal ("95.0") for the card, as in the README."""
    if not x or not x.get("n"):
        return "?"
    r = 100.0 * x["k"] / x["n"]
    return f"{r:.0f}" if spoken and abs(r - round(r)) < 0.05 else f"{r:.1f}"


def narrate_summary(ev: dict, replay: dict | None, short: bool = False) -> str:
    parts = []
    full = ev.get("full") or {}
    if full.get("action_acc"):
        s = (f"On {full['action_acc']['n']} labelled synthetic messages we tuned on, the action is right "
             f"{pct(full['action_acc'])} percent of the time")
        nr = (ev.get("arms") or {}).get("no_rerank")
        parts.append(s + (f", {pct(nr)} percent without the reranker." if nr and not short else "."))
    ho, hb = ev.get("holdout") or {}, (ev.get("holdout_baseline") or {}).get("action_acc")
    if ho.get("action_acc"):
        parts.append(f"On {ho['action_acc']['n']} held-out messages it is right {pct(ho['action_acc'])} percent"
                     + (f", an LLM deciding alone {pct(hb)} percent." if hb and not short else "."))
    bl = ev.get("baseline") or {}
    if bl.get("action_acc") and not short and not (ho.get("action_acc") and hb):
        parts.append(f"An LLM deciding alone gets {pct(bl['action_acc'])} percent on the same messages.")
    if replay and replay.get("total") and not short:
        parts.append(f"This replay: {replay['ok']} of {replay['total']} incidents as expected.")
    return " ".join(parts) or "The evaluation results are in the repository."


# ------------------------------------------------------------------ evaluation numbers (read at record time)
def _acc(obj) -> dict | None:
    """Find a {k, n} accuracy for the action in an unknown result layout."""
    if isinstance(obj, dict):
        for key in ("action_acc", "action", "action_accuracy"):
            v = obj.get(key)
            if isinstance(v, dict) and "k" in v and "n" in v:
                return {"k": int(v["k"]), "n": int(v["n"])}
        for key in ("arms", "full", "summary", "metrics", "baseline", "llm"):
            if key in obj:
                found = _acc(obj[key])
                if found:
                    return found
    return None


def load_eval(root: Path) -> dict:
    """Numbers for the summary card. Missing files are simply left out."""
    res = root / "eval" / "results"
    out: dict = {"sources": []}
    lm = res / "latest" / "metrics.json"
    if lm.exists():
        d = json.loads(lm.read_text())
        arms = d.get("arms") or {}
        out["full"] = arms.get("full") or {}
        out["n_items"] = d.get("n_items")
        out["arms"] = {k: (v or {}).get("action_acc") for k, v in arms.items() if k != "full"}
        out["sources"].append(str(lm.relative_to(root)))
    for name in ("metrics.json", "summary.json", "report.json"):
        hp = res / "holdout" / name
        if hp.exists():
            d = json.loads(hp.read_text())
            full = ((d.get("arms") or {}).get("full")) or d
            out["holdout"] = {"action_acc": _acc(full), "match_ok": full.get("match_ok") if isinstance(full, dict) else None,
                              "n_items": d.get("n_items")}
            out["sources"].append(str(hp.relative_to(root)))
            break
    for key, bp in (("baseline", res / "latest" / "baseline_llm.json"), ("holdout_baseline", res / "holdout" / "baseline_llm.json")):
        if bp.exists():
            try:
                d = json.loads(bp.read_text())
                out[key] = {"action_acc": _acc(d), "model": d.get("model") if isinstance(d, dict) else None}
                out["sources"].append(str(bp.relative_to(root)))
            except json.JSONDecodeError:
                pass
    lp = res / "latest" / "decider_ladder.json"
    if lp.exists():
        try:
            rows = json.loads(lp.read_text()).get("rows") or []
            out["ladder"] = [{"key": r.get("key"), "decider": r.get("decider"), "k": int(r["correct"]), "n": int(r["n"]),
                              "went_ahead_wrong": r.get("went_ahead_wrong")} for r in rows if r.get("n")]
            out["sources"].append(str(lp.relative_to(root)))
        except (json.JSONDecodeError, KeyError, TypeError, ValueError):
            pass
    return out


def summary_card(ev: dict, replay: dict | None, ledger: dict | None, median_s: float | None, mode: str) -> dict:
    """Data for stage.summary(): only numbers that were read or measured."""
    def kpi(label, acc, tone="good", sub=None):
        if not acc or not acc.get("n"):
            return None
        return {"value": pct(acc, spoken=False), "unit": "%", "label": label, "sub": sub or f"{acc['k']}/{acc['n']}",
                "tone": tone}

    groups = []
    full = ev.get("full") or {}
    if full:
        n = (full.get("action_acc") or {}).get("n") or ev.get("n_items")
        ks = [kpi("correct action", full.get("action_acc")),
              kpi("plate / driver-ID match", full.get("match_ok"), "info",
                  f"{full['match_ok']['k']}/{full['match_ok']['n']} · {full.get('false_accepts', '?')} false accept(s)"
                  if full.get("match_ok") else None),
              kpi("SOP top-1 or cited", full.get("sop_ok"), "info")]
        groups.append({"title": f"Development set: {n} labelled synthetic messages, rules tuned on them", "kpis": [k for k in ks if k]})
    arms = ev.get("arms") or {}
    abl = [kpi("without the reranker", arms.get("no_rerank"), "warn"), kpi("without portal-state rules", arms.get("no_portal_rules"), "warn"),
           kpi("without GLiNER2.5-Decide", arms.get("no_decide"), "warn")]
    if any(abl):
        groups.append({"title": "Ablations: correct action with one part turned off", "kpis": [k for k in abl if k]})
    extra = []
    lad = {r.get("key"): r for r in ev.get("ladder") or []}
    ho = ev.get("holdout") or {}
    if ho.get("action_acc"):
        extra.append(kpi("held-out: correct action", ho["action_acc"], "good"))
        hb = (ev.get("holdout_baseline") or {}).get("action_acc")
        if hb:
            extra.append(kpi("held-out: LLM decides alone", hb, "warn"))
    bl = ev.get("baseline") or {}
    if bl.get("action_acc") and "llm_alone" not in lad:  # the ladder's first rung is the same baseline
        extra.append(kpi("LLM-only baseline: correct action", bl["action_acc"], "warn",
                         f"{bl['action_acc']['k']}/{bl['action_acc']['n']}" + (f" · {bl['model']}" if bl.get("model") else "")))
    if replay and replay.get("total"):
        extra.append({"value": f"{replay['ok']}/{replay['total']}", "label": "incidents in this replay as expected",
                      "sub": "scripts/run_demo.py OK lines", "tone": "info"})
    calls = int(((ledger or {}).get("totals") or {}).get("calls") or 0)
    if calls:
        extra.append({"value": str(calls), "label": f"SIE calls in this {'live' if mode == 'live' else 'fake'} run",
                      "sub": f"median pipeline {median_s:.1f} s per incident" if median_s and median_s >= 0.5 else None,
                      "tone": "info"})
    rungs = [(lad.get(k), lbl) for k, lbl in (("llm_alone", "LLM decides alone (no rules)"),
                                                ("planner", "planner's own choice, no rules"),
                                                ("full_live", "full system: planner proposes, rules decide"))]
    lk = [kpi(lbl, r, "good" if r.get("key") == "full_live" else "warn",
              f"{r['k']}/{r['n']}" + (f" · {r['went_ahead_wrong']} went ahead wrongly" if r.get("went_ahead_wrong") is not None else ""))
          for r, lbl in rungs if r]
    if lk:
        groups.append({"title": "Who decides the action (decider ladder, same labelled messages)", "kpis": lk})
    if extra:
        title = "Held-out set and this run" if ho.get("action_acc") else ("Baseline and this run" if bl.get("action_acc")
                                                                          and "llm_alone" not in lad else "This run")
        groups.append({"title": title, "kpis": extra[:3]})
    return {"title": "Measured", "lead": "Read from eval/results/ when this video was recorded; synthetic data throughout.",
            "groups": groups,
            "foot": "Development-set numbers are optimistic for unseen traffic. Full tables: eval/results/latest/report.md"}


def readme_lines(root: Path) -> list[tuple[str, str]]:
    """The four README lines (Workflow, Input, Action, Proof), read at record time."""
    rows = []
    for line in (root / "README.md").read_text().splitlines():
        m = re.match(r"\*\*(Workflow|Input|Action|Proof):\*\*\s*(.+)", line.strip())
        if m:
            rows.append((m.group(1), re.sub(r"`([^`]*)`", r"\1", m.group(2)).strip()))
    return rows
