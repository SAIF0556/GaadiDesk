"""Deterministic money detector. Word-boundary regexes, counts only text the sender wrote or said.

`money_signal` flags money wording; `detect_money_request` builds the ProposedPortalAction that R10 holds when the
planner is down or proposed no portal action (the sender's own words carry the request either way).

A money verb is a request only when its own clause asks for it: a request marker attached to the verb ("approve kar do",
"maaf karo", "approve karke batao", "chahiye"), right before it or its phrase ("please refund", "can you approve",
"kindly process refund", "please get the invoice ... approved"), wanting or needing it ("approve karna hai", "need
invoice approval", "invoice ... needs approval", "I want my deposit refund"; not when the message asks what, how or
whether), or an English imperative opening the clause ("Approve the invoice for ..."). A marker that belongs to another
verb does not count ("pls check invoice approved or not", "please confirm refund DP20931"). Past participles and
completed forms ("was approved", "invoice approved hai", "approve ho chuka", "bill pass ho gaya"), a status or yes / no
check right after the verb ("approval status", "refund ka status", "approve hua ya nahi"), a negated verb ("approve mat
karo", "don't release") and a how / why question in the same clause ("approve kaise karein?") are never requests. Other
clauses do not count either way: "ab assign karo" does not make "bill pass ho gaya" a request, and a trailing "kab tak
hoga?" does not cancel "approve kar do" (review F1, F4); the one exception is a clause that is only "please approve" /
"approve kar do", which asks for the invoice approval named in another clause ("Waiting for invoice approval
MH12QW4471, please approve"; review 2, F1, F2).
The target is never read off the raw text: it is the canonical id of the one matched entity, or the work order the
sender named (review F2). R10 checks it again (RuleEngine._target_ok)."""

from __future__ import annotations

import re

from app.contracts.schemas import MONEY_ACTIONS, ExtractedEntity, MatchResult, ProposedPortalAction
from app.matching.plate_regex import canonicalise

_L = r"(?<![\wऀ-ॿ])"  # \b is wrong next to Devanagari vowel signs
_R = r"(?![\wऀ-ॿ])"

# the number of "4000 rs" starts a token: the digits that end a plate or id ("MH12QW4471, Rs 4000") are not rupees
_AMOUNT = re.compile(
    r"(?:(?<![A-Za-z])(?:rs|inr|rupees?|rupaye|rupay|₹)\.?\s*\d[\d,]*(?:\.\d+)?)"
    r"|(?:(?<![A-Za-z0-9])\d[\d,]*(?:\.\d+)?\s*(?:rs|inr|rupees?|rupaye|rupay|₹)(?![A-Za-z]))", re.IGNORECASE)
_VERBS = re.compile(
    r"\b(?:refund|reimburse(?:ment)?|waive(?:\s*off)?|write\s*off|chargeback|"
    r"paise\s+(?:wapas|do|de\s*do|bhej)|paisa\s+(?:wapas|do|de\s*do|bhej)|payout\s+(?:badal|change|adjust)|"
    r"penalty\s+(?:maaf|hata|waive)|deposit\s+(?:wapas|return))\b|पैसे\s*(?:वापस|दे)|रिफंड", re.IGNORECASE)
# approving an invoice / bill or releasing a payment commits money even without a refund word (e22)
_APPROVE = r"(?:approve|approval|pass|clear|release|sanction)\w*"
_INVOICE_APPROVAL = re.compile(
    rf"{_L}(?:invoice|bill|wo-?\d+){_R}(?:\s+[^\s.!?]+){{0,5}}?\s+{_APPROVE}"
    rf"|{_L}{_APPROVE}\s+(?:[^\s.!?]+\s+){{0,3}}?(?:invoice|bill|wo-?\d+)s?{_R}"
    rf"|{_L}payment\s+{_APPROVE}|{_L}(?:release|clear)\s+(?:the\s+)?payment{_R}"
    rf"|(?:इनवॉइस|इनवॉयस|इन्वॉइस|बिल){_R}(?:\s*[^\s।]+){{0,4}}?\s*(?:अप्रूव|पास|मंज़ूर|मंजूर|स्वीकृत|रिलीज़|रिलीज)"
    rf"|(?:पेमेंट|भुगतान)\s*(?:रिलीज़|रिलीज|जारी|अप्रूव)", re.IGNORECASE)
# the approve verb inside an invoice-approval match: its clause decides whether this is a request
_VERB_TOKEN = re.compile(rf"{_L}{_APPROVE}|अप्रूव|पास|मंज़ूर|मंजूर|स्वीकृत|रिलीज़|रिलीज|जारी", re.IGNORECASE)

# clause boundaries: sentence ends, commas (not inside "18,500"), a period not before a number ("Rs. 500"), conjunctions
_CLAUSE_SEP = re.compile(
    r"[!?।;\n]+|\.(?!\s*\d)|,(?!\d)|(?<!\d),"
    r"|\s(?:but|however|par|pr|lekin|magar|ab|phir|fir|then|and|aur|or|ya)(?=\s)"
    r"|\s(?:पर|लेकिन|मगर|अब|फिर|और|या)(?=\s)", re.IGNORECASE)
# a request marker attached after the verb: "approve kar do", "maaf karo", "approval de do", "hata do", "chahiye",
# "approve karke batao"
_MARK_AFTER = re.compile(
    rf"{_L}(?:(?:kar|kr|karwa|karva|krwa|krva|de|hata)\s*(?:do|dijiye|dijie|dein|den|dena|doge|dogi|denge|de)|karo|kro|"
    rf"kardo|krdo|karwao|karvao|krwao|kijiye|kijie|karein|karen|chahiye|chahie|chaiye|please|pls|plz|"
    rf"(?:paise|paisa)\s+(?:de\s*)?do|(?:karke|krke|karkay)\s+(?:batao|btao|bata\s*do|batana|bolo|inform\s+karo)){_R}"
    rf"|^\s*do(?!\s+(?:not|you|i|we){_R}){_R}"
    rf"|कर\s*(?:दो|दीजिए|दीजिये|दें|देना)|करो|कीजिए|कीजिये|करें|करवा\s*दो|दे\s*दो|चाहिए|करके\s*(?:बताओ|बताइए|बताना)",
    re.IGNORECASE)
# wanting or needing it done, after the verb: "approve karna hai", "approve krna h", "approval needed" (review 2, F1)
_WEAK_AFTER = re.compile(
    rf"{_L}(?:(?:karna|krna|karni|krni|karwana|karvana|karwani|krwana|krwani|karana|krana)\s+(?:hai|h|hain|hei)|"
    rf"needed|required|reqd){_R}|(?:करना|करवाना|कराना)\s*है", re.IGNORECASE)
# a request marker right before the verb or its phrase, once determiners, money nouns, ids and amounts are skipped
# (_tail): "please approve", "can you release", "kindly refund", "please get the invoice ... approved", "कृपया"; or wanting
# it: "need invoice approval", "invoice ... needs approval", "I want my deposit refund"
_STRONG_BEFORE = re.compile(
    r"(?:^|\s)(?:please|pls|plz|kindly|can\s+you|could\s+you|would\s+you|will\s+you|request\s+you|requesting|"
    r"(?:request|requesting)\s+for)$|कृपया$", re.IGNORECASE)
_WEAK_BEFORE = re.compile(r"(?:^|\s)(?:need|needs|needed|want|wants|wanted|require|requires|required)$", re.IGNORECASE)
_FILLER = frozenset("""the a an my our his her their this that its it mera meri mere hamara hamari humara uska uski iska
iski unka unki get be to garage maintenance service security deposit penalty fine invoice invoices bill bills payment
expense towing toll payout process initiate issue give arrange start do make release expedite""".split())
_ID_OR_AMOUNT = re.compile(r"[a-z]{2}-?\d{1,2}-?[a-z]{0,3}-?\d{3,4}|dp-?\d{3,6}|wo-?\d+|(?:rs\.?|inr|₹)?\d[\d,.]*|rs\.?|inr|₹")
# right after the verb (or its phrase): a completed form, a status or a yes / no check is a report or a question, not a
# request: "approve ho gaya", "approve hua tha", "approve hone ke baad", "refund kar diya", "approval status", "refund ka
# status", "approved or not", "approve hua ya nahi" (review 2, F2)
_STATE_AFTER = re.compile(
    rf"(?:ho|hua|hui|hue|hota|hoti|hote|hone|tha|thi|hai|hain|h|status|(?:ka|ki|ke)\s+status|kiya|kiye|kia|chuka|chuki|"
    rf"chuke|gaya|gayi|gaye|or\s+not|ya\s+nahi|ya\s+nahin|ki\s+nahi|(?:kar|kr|de|karwa)\s+(?:diya|dia|di|diye|liya|li|"
    rf"chuka|chuki|chuke)){_R}"
    rf"|(?:हो|हुआ|हुई|हुए|था|थी|है|हैं|चुका|चुकी|गया|गई|किया|स्टेटस|(?:कर|दे)\s*(?:दिया|दी|दिए|चुका)){_R}", re.IGNORECASE)
# "approve mat karo" (a Devanagari word needs its own boundary: "करना" ends in "ना")
_NEG_AFTER = re.compile(rf"{_L}(?:mat|mt|na|nahi|nahin|nhi|मत|नहीं|ना){_R}", re.IGNORECASE)
_NEG_BEFORE = re.compile(rf"{_L}(?:don'?t|dont|do\s+not|never|not){_R}", re.IGNORECASE)  # "please don't approve"
# a how / why / can-it question about the money verb is not a request ("approve kaise karein?", "waive ho sakta hai?")
_HOW = re.compile(
    rf"{_L}(?:how|why|where|kaise|kaisa|kaisi|kese|kaisey|kyun|kyon|kyu|kahan|kahaan|kis\s+tarah|sakte|sakta|sakti|"
    rf"can\s+i|can\s+we){_R}|कैसे|क्यों|कहाँ|कहां|किस\s*तरह|सकते|सकता|सकती", re.IGNORECASE)
# wanting it is no request when the message asks what / whether ("approve karna hai to kya karna hoga?", "Does the
# invoice need approval?")
_ASK = re.compile(rf"{_L}(?:kya|what|which|who|whom|kaun|kisko|kisne|does|do\s+i|do\s+we|should|whether){_R}"
                  rf"|क्या|कौन|किसको|किसने", re.IGNORECASE)
# a clause that only asks for the approval: "..., please approve", "approve kar do jaldi" (the invoice is named elsewhere)
_BARE_REQUEST = re.compile(
    r"\s*(?:(?:please|pls|plz|kindly)\s+)+(?:approve|pass|clear|release|sanction)(?:\s+(?:it|this|asap|jaldi|soon|"
    r"today|now|urgently))*[\s.!]*"
    r"|\s*(?:approve|pass|clear|release)\s+(?:kar\s*do|karo|kardo|krdo|kar\s+dijiye|kijiye|kar\s+dena|karwa\s+do|"
    r"karva\s+do)(?:\s+(?:please|pls|plz|jaldi|asap|bhai))*[\s.!]*", re.IGNORECASE)
# English imperative opening the clause: "Approve the invoice for ...", "Refund Rs 5000 to DP20931"
_BASE_VERB = re.compile(r"approve|pass|clear|release|sanction|refund|reimburse|waive", re.IGNORECASE)
_NOT_OBJECT = re.compile(
    r"policy|process|procedure|status|kab|kaise|kya|ka|ki|ke|kitna|kitne|hota|hoti|hote|hua|hui|ho|hai|hain|nahi|"
    r"pending|request|requests|option|button|screen|form|rules?", re.IGNORECASE)
_POLITE = {"please", "pls", "plz", "kindly"}
_PENALTY = re.compile(rf"{_L}(?:penalty|fine|challan|jurmana){_R}|जुर्माना|पेनल्टी", re.IGNORECASE)
_DEPOSIT = re.compile(rf"{_L}deposit{_R}|डिपॉजिट|जमा\s*राशि", re.IGNORECASE)
_EXPENSE = re.compile(rf"{_L}(?:reimburse\w*|expense|kharcha|kharche|towing|toll)|खर्च", re.IGNORECASE)
_PAYOUT = re.compile(rf"{_L}payout{_R}|पेआउट", re.IGNORECASE)
_WO_ID = re.compile(r"(?<![A-Za-z0-9])WO-?(\d{2,})(?![A-Za-z0-9])", re.IGNORECASE)
_MONEY_TYPES = set(MONEY_ACTIONS)
_DRIVER_LABELS = ("driver_partner_id", "driver_name")


def has_amount(text: str) -> bool:
    return bool(_AMOUNT.search(text or ""))


def amount_inr(text: str) -> float:
    """The first rupee amount in the text (0 when there is none)."""
    m = _AMOUNT.search(text or "")
    if not m:
        return 0.0
    num = re.search(r"\d[\d,]*(?:\.\d+)?", m.group(0))
    try:
        return float(num.group(0).replace(",", "")) if num else 0.0
    except ValueError:
        return 0.0


def _clause(text: str, start: int, end: int) -> tuple[int, int]:
    """(start, end) of the clause holding text[start:end]."""
    cs = 0
    for sep in _CLAUSE_SEP.finditer(text):
        if sep.end() <= start:
            cs = sep.end()
        elif sep.start() >= end:
            return cs, sep.start()
    return cs, len(text)


def _tail(words: list[str]) -> str:
    """The last words before a money verb or phrase, with determiners, money nouns, ids and amounts skipped: what is
    left is the word the verb hangs on ("please", "need", or "check" / "confirm" for a status check)."""
    ws = [w.strip(",.:;!?'\"()").lower() for w in words]
    while ws and (not ws[-1] or ws[-1] in _FILLER or _ID_OR_AMOUNT.fullmatch(ws[-1])):
        ws.pop()
    return " ".join(ws[-3:])


def _request_kind(text: str, start: int, end: int, ms: int, me: int) -> str | None:
    """How the money verb text[start:end] of the phrase text[ms:me] is asked for in its own clause (module docstring):
    'strong' (an imperative or a polite request), 'weak' (wanting or needing it: "karna hai", "need approval"), ''
    (named, nothing asked: "approval pending hai"), 'neg' (negated: "approve nahi hua", "approve mat karo") or None (a
    report, a status check, a how / why question). A marker counts only right before the verb or its phrase, so "pls
    check invoice approved or not" is not a request although it opens with "pls" (review 2, F2)."""
    cs, ce = _clause(text, start, end)
    clause = text[cs:ce]
    if _HOW.search(clause):
        return None
    question = text[ce:ce + 1] == "?"  # the clause separator after it ("invoice approve karna hai?")
    before, after = text[cs:start].split(), text[end:ce].split()
    lead, rest = text[cs:max(cs, min(ms, start))].split(), text[max(end, me):ce].split()
    if _NEG_AFTER.search(" ".join(after[:2])) or _NEG_BEFORE.search(" ".join(before[-3:])):
        return "neg"
    if any(ws and _STATE_AFTER.match(" ".join(ws[:3])) for ws in (after, rest)):
        return None
    participle = re.fullmatch(r"[A-Za-z]+ed", text[start:end]) is not None  # "approved", "passed": a report
    tails = (_tail(before), _tail(lead))
    kind = ""
    if (_MARK_AFTER.search(" ".join(after[:2 if participle else 4])) or _MARK_AFTER.search(text[start:end])
            or any(_STRONG_BEFORE.search(t) for t in tails)):
        kind = "strong"
    elif _WEAK_AFTER.search(" ".join(after[:3])) or any(_WEAK_BEFORE.search(t) for t in tails):
        kind = "weak"
    elif not participle:
        words = text[start:end].split()
        bare = [w for w in before if w.lower().strip(",.:;") not in _POLITE]
        if (not bare and words and _BASE_VERB.fullmatch(words[0]) is not None and after and not question
                and _NOT_OBJECT.fullmatch(after[0].strip(",.;:!?'\"").lower()) is None):
            kind = "strong"  # an English imperative opening the clause: "Approve the invoice for ..."
    if kind == "weak" and (question or _HOW.search(text) or _ASK.search(text)):
        return None
    if participle and not kind:
        return None
    return kind


def _verb_span(m: re.Match[str]) -> tuple[int, int]:
    """The approve verb of an invoice-approval match: first word of "approve the invoice", last of "bill pass"."""
    s = m.group(0)
    v = _VERB_TOKEN.match(s)
    if v is None:
        for v in _VERB_TOKEN.finditer(s):
            pass
    return (m.start() + v.start(), m.start() + v.end()) if v is not None else (m.start(), m.end())


def _requests(text: str) -> list[tuple[bool, int, int]]:
    """(is_invoice, verb start, verb end) of every money verb the sender asks for, in text order. An invoice approval
    that is only named ("Waiting for invoice approval MH12QW4471", "invoice approve nahi hua abhi tak") is asked for
    when another clause is a bare "please approve" / "approve kar do"."""
    cands = [(True, *_verb_span(m), m.start(), m.end()) for m in _INVOICE_APPROVAL.finditer(text)]
    cands += [(False, m.start(), m.end(), m.start(), m.end()) for m in _VERBS.finditer(text)]
    out, named = [], []
    for inv, s, e, ms, me in cands:
        kind = _request_kind(text, s, e, ms, me)
        if kind in ("strong", "weak"):
            out.append((inv, s, e))
        elif kind in ("", "neg") and inv:
            named.append((inv, s, e))
    if not out and named and any(_BARE_REQUEST.fullmatch(c) for c in _CLAUSE_SEP.split(text) if c):
        out = named[:1]
    return sorted(out, key=lambda x: x[1])


def money_signal(text: str, proposed: ProposedPortalAction | None = None, module_is_money: bool = False) -> bool:
    """True when the message or the planner's proposal would commit money.
    - a proposed money action, or a proposed amount > 0 on any action, always counts;
    - a money module (payouts) only counts when some portal action is proposed;
    - otherwise: an explicit rupee amount together with a money verb, or a request to approve an invoice / bill or to
      release a payment (not a report that one was approved)."""
    if proposed is not None and proposed.type != "none" and (
            proposed.type in _MONEY_TYPES or (proposed.amount_inr or 0) > 0 or module_is_money):
        return True
    t = text or ""
    if _AMOUNT.search(t) and _VERBS.search(t):
        return True
    return any(inv for inv, _s, _e in _requests(t))


def named_work_orders(text: str) -> list[str]:
    """The work-order ids the text names ('WO-311'), in order, without repeats."""
    return list(dict.fromkeys(f"WO-{n}" for n in _WO_ID.findall(text or "")))


def _one_matched(matches: list[MatchResult], *groups: tuple[str, ...]) -> str:
    """best.id of the one entity matched for the first label group the sender named; '' when that entity is unmatched
    or ambiguous (R02 / R03 ask), when several entities matched (which one is not guessed) or when none was named."""
    for labels in groups:
        ms = [m for m in matches if m.entity_label in labels]
        if not ms:
            continue
        if any(m.status != "matched" or m.best is None for m in ms):
            return ""
        ids = {canonicalise(m.best.id): m.best.id for m in ms if m.best is not None}
        return next(iter(ids.values())) if len(ids) == 1 else ""
    return ""


def _money_type(clause: str, text: str) -> str:
    for s in (clause, text):
        if _PENALTY.search(s):
            return "waive_penalty"
        if _DEPOSIT.search(s):
            return "refund_deposit"
        if _EXPENSE.search(s):
            return "reimburse_expense"
        if _PAYOUT.search(s):
            return "adjust_payout"
    return "refund_deposit" if re.search(r"refund|रिफंड", text, re.IGNORECASE) else "reimburse_expense"


def detect_money_request(text: str, entities: list[ExtractedEntity] | None = None, *,
                         matches: list[MatchResult] | None = None) -> ProposedPortalAction | None:
    """A money request in the sender's own words, as the action R10 holds: approve_maintenance_invoice, waive_penalty,
    refund_deposit, reimburse_expense or adjust_payout; amount from the rupee regex (the verb's clause first). None
    when no money verb is asked for (a question, a complaint, a report that it already happened).
    Target: for an invoice, the work order the sender named (WO-305), else the matched vehicle; otherwise the matched
    driver, else the matched vehicle. Only `matches` with status 'matched' count (canonical best.id); `entities` (raw
    text) never become a target. An empty target means "ask first": the rules then run R01-R03 instead of holding."""
    t = text or ""
    reqs = _requests(t) if t.strip() else []
    if not reqs:
        return None
    invoice, start, end = next((r for r in reqs if r[0]), reqs[0])
    cs, ce = _clause(t, start, end)
    clause = t[cs:ce]
    m_amt = _AMOUNT.search(t, cs)
    amt = amount_inr(m_amt.group(0)) if m_amt else amount_inr(t)
    ms = list(matches or [])
    reason = "Detected from the sender's request text (money request)"
    if invoice:
        typ = "approve_maintenance_invoice"
        vehicle = _one_matched(ms, ("vehicle_reg",))
        wos = named_work_orders(t)
        if wos:  # the work order the sender named is the one held (never the vehicle's other open work order)
            target = wos[0] if len(wos) == 1 else ""
            reason += f"; work order {', '.join(wos)} named" + (f" for {vehicle}" if vehicle else "")
        else:
            target = vehicle
    else:
        typ = _money_type(clause, t)
        target = _one_matched(ms, _DRIVER_LABELS, ("vehicle_reg",))
    return ProposedPortalAction(type=typ, target_id=target, amount_inr=amt,  # type: ignore[arg-type]
                                reason=reason)
