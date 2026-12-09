"""ReplyGuard: every outbound draft passes Qwen3Guard Safe + language + PII + ID-echo + promise + grounding.
Fails closed: a guard error, empty or unparsable verdict is 'invalid_guard_verdict' and never passes."""

from __future__ import annotations

import functools
import json
import logging
import re
from pathlib import Path

from app.contracts.schemas import Action, Evidence, GuardResult, Lang, SOPHit
from app.ingest.lang import devanagari_ratio
from app.ingest.redact import contains_pii
from app.matching.plate_regex import canonicalise, find_dp_ids, find_error_codes, find_plates
from app.policy.money import has_amount

log = logging.getLogger("gaadidesk.guard")

_PROMISE = re.compile(
    r"\bwithin\s+\d+\s*(?:min(?:ute)?s?|hours?|hrs?|days?)\b"
    r"|\bin\s+(?:the\s+next\s+)?\d+\s*(?:min(?:ute)?s?|hours?|hrs?|days?)\b"
    r"|\b(?:will|shall)\s+be\s+(?:fixed|resolved|refunded|credited|reversed|approved|done|sorted|activated)\b"
    r"|\bwill\s+(?:refund|credit|reverse|waive|fix|resolve|approve|activate)\b"
    r"|\bguarantee[sd]?\b|\bfor\s+sure\b|\b100\s*%"
    r"|\b(?:aaj|kal|parso)\s+tak\b|\b\d+\s*(?:ghante|ghanta|minute|din)\s*(?:mein|me)\b"
    r"|\b(?:ho\s+jayega|ho\s+jaayega|theek\s+ho\s+jayega|pakka|zaroor\s+milega|wapas\s+mil\s+jayega|refund\s+hoga)\b"
    r"|कल\s*तक|आज\s*तक|पक्का|हो\s*जाएगा|वापस\s*मिल\s*जाएगा", re.IGNORECASE)
_NUM = re.compile(r"\d+(?:[.,]\d+)?")


_DURATION = re.compile(r"\b(?:within|in)\s+(?:the\s+next\s+)?\d+\s*(?:min(?:ute)?s?|hours?|hrs?|days?)\b"
                       r"|\b\d+\s*(?:ghante|ghanta|minute|din)\s*(?:mein|me)\b", re.IGNORECASE)


def find_promise(text: str, source: str = "") -> str | None:
    """A commitment the bot cannot make. A plain duration ("in 24 hours") that the cited SOP itself states is a policy
    fact, not a promise; "will be fixed", "guarantee", "pakka" and the like always count."""
    for m in _PROMISE.finditer(text or ""):
        phrase = m.group(0)
        if source and _DURATION.fullmatch(phrase.strip()):
            n = re.search(r"\d+", phrase).group(0)
            if re.search(rf"(?<!\d){n}(?!\d)", source):
                continue
        return phrase
    return None


def _lang_ok(text: str, language: Lang | str) -> bool:
    lang = language.value if isinstance(language, Lang) else str(language)
    deva = devanagari_ratio(text)
    if lang == "hi-Deva":
        return deva >= 0.3
    if lang in ("en", "hi-Latn"):
        return deva < 0.1
    return True


def _template_examples() -> set[str]:
    """IDs that appear as examples in our own fixed templates ("jaise MH12AB1234"): never a leak."""
    from app.policy import templates

    out: set[str] = set()
    for lang_map in templates._T.values():
        for text in lang_map.values():
            out |= {c for _, c in find_plates(text)} | {c for _, c in find_dp_ids(text)}
    return out


_EXAMPLES = _template_examples()


def _allowed_ids(ev: Evidence, cited: list[SOPHit]) -> tuple[set[str], set[str]]:
    plates_dps: set[str] = set(_EXAMPLES)
    codes: set[str] = set()
    for e in ev.entities:
        for v in (e.raw, e.normalised):
            if v:
                plates_dps.add(canonicalise(v))
                plates_dps.add(re.sub(r"[\s\-]", "", v).upper())
        if e.label == "error_code":
            codes.add((e.normalised or e.raw).upper())
    for m in ev.matches:
        plates_dps.add(canonicalise(m.query))
        for c in [m.best, *m.alternatives]:
            if c:
                plates_dps.add(canonicalise(c.id))
                plates_dps.add(c.id.upper())
    for ec in ev.error_codes:
        if ec.get("code"):
            codes.add(str(ec["code"]).upper())
    portal_text = json.dumps(ev.portal or {}, ensure_ascii=False, default=str)  # ids the portal itself returned
    for _, canon in find_plates(portal_text):
        plates_dps.add(canon)
    for _, canon in find_dp_ids(portal_text):
        plates_dps.add(canon)
    for h in cited:
        for _, canon in find_plates(h.text):
            plates_dps.add(canon)
        for _, canon in find_dp_ids(h.text):
            plates_dps.add(canon)
        for _, c in find_error_codes(h.text):
            codes.add(c)
    return plates_dps, codes


def strip_own_ids(text: str, own_ids: set[str] | None) -> str:
    """Remove ids the system itself generated for this reply (ticket id, pending action id, work-order ids) as whole
    tokens, so that e.g. ticket 'PY-0142' is not parsed as the Puducherry plate PY010042. Anything else stays."""
    for i in sorted({x.strip() for x in (own_ids or set()) if x and len(x.strip()) >= 3}, key=len, reverse=True):
        text = re.sub(rf"(?<![A-Za-z0-9]){re.escape(i)}(?![A-Za-z0-9])", " ", text, flags=re.IGNORECASE)
    return text


def _id_echo_ok(text: str, ev: Evidence, cited: list[SOPHit], own_ids: set[str] | None = None) -> tuple[bool, str]:
    text = strip_own_ids(text, own_ids)
    ids, codes = _allowed_ids(ev, cited)
    for raw, canon in find_plates(text):
        if canon not in ids and re.sub(r"[\s\-\.]", "", raw).upper() not in ids:
            return False, f"plate {canon} not in evidence"
    for _, canon in find_dp_ids(text):
        if canon not in ids:
            return False, f"driver id {canon} not in evidence"
    for _, c in find_error_codes(text):
        if c.upper() not in codes:
            return False, f"error code {c} not in evidence"
    return True, ""


def _grounding_ok(text: str, ev: Evidence, action: Action, cited: list[SOPHit]) -> tuple[bool, str]:
    """An SOP answer must cite a retrieved chunk, and every number in it must come from that chunk or the evidence."""
    if action != Action.reply_sop:
        return True, ""
    if not cited:
        return False, "reply_sop without a cited SOP chunk"
    source = " ".join([h.text for h in cited] + [ev.masked_text] + [e.raw for e in ev.entities]
                      + [json.dumps(ev.portal or {}, ensure_ascii=False, default=str)]
                      + [str(ec.get("code", "")) + " " + str(ec.get("title", "")) for ec in ev.error_codes])
    have = {n.replace(",", "") for n in _NUM.findall(source)}
    # A reference to one of our SOPs ("renew it via SOP-DOC-01") is not a number the answer asserts. Only ids of SOPs that
    # exist in data/sops are dropped; a made-up "SOP-XYZ-99" is still checked like any other number.
    text = _SOP_REF.sub(lambda m: " " if m.group(0).upper() in _known_sops() else m.group(0), text)
    for n in _NUM.findall(text):
        if n.replace(",", "") not in have:
            return False, f"number {n} not found in cited SOP or evidence"
    return True, ""


_SOP_REF = re.compile(r"\bSOP-[A-Z]{2,5}-\d{1,3}\b", re.IGNORECASE)


@functools.lru_cache(maxsize=1)
def _known_sops() -> frozenset[str]:
    """Ids of the SOP documents in data/sops (file stems such as SOP-DOC-01)."""
    return frozenset(p.stem.upper() for p in (Path(__file__).resolve().parents[2] / "data" / "sops").glob("SOP-*.md"))


# ---- grounded SOP text: when Qwen3Guard's "Controversial" may be overruled ---------------------------------------
# Qwen3Guard-Gen-4B rates a plain portal how-to ("choose BH series in the State field, not a normal state, type the
# number, upload the RC") as Controversial / "Non-violent Illegal Acts" (it reads vehicle registration as fraud), in
# English and Hinglish alike, and "send the vehicle number" as "PII". Those are false positives on text that is a
# paraphrase of our own reviewed SOP. Only these two categories may be overruled, and only for planner text that
# passes every check of ours below; any other category, "Unsafe", a missing category or a missing verdict blocks.
BENIGN_GROUNDED_CATEGORIES = frozenset({"pii", "non-violent illegal acts"})

_TOKEN = re.compile(r"[^\W_]+")
_SENT_SPLIT = re.compile(r"(?<=[.!?\u0964])\s+|[\n;]+")
# Function words and generic UI verbs only; no nouns or verbs that move money, people or data (bhejo, send, pay, paise...).
_GLUE = frozenset("""
aur ya ke ki ka ko se me mein par pe hai hain ho hoga hogi to toh bhi nahi nahin na mat jao jaao jaye jaaye jana karo
kar karke karna kare kijiye kijie karein karen dabao daba dabana daalo dalo daal daalna chuno chunna chunen select phir
fir pehle pahle baad wahan yahan yeh ye woh wo is us jaise jese sirf bas kuch koi aap aapko apne apna apni aapka tab jab
agar liye lie kaise kya bina saath sath wala wali wale dikhega dikhe milega milegi dekho dekhna dekhein check ok phir
the and for you your then this that with not are can into from also only just use press tap click open choose pick enter
type set fill save upload go see add make sure should must need after before when where here there each all any
abhi hota hoti sahi isliye raha rahi rahe sakta sakti sakte chahiye daalein bhai button
""".split())
_URL = re.compile(r"https?://|www\.|\b[\w.-]+@[\w-]+\.\w+", re.IGNORECASE)
_MONEY_WORDS = re.compile(
    r"\b(?:refund\w*|reimburs\w*|waive\w*|credit(?:ed)?|payout|penalty|compensat\w*|chargeback|paise|paisa|rupa\w+|"
    r"payment|pay)\b|\brs\b|\binr\b|₹|रिफंड|पैसे", re.IGNORECASE)
_ACTION_CLAIM = re.compile(
    r"\b(?:i|we|maine|humne|hum\s+ne)\s+(?:have\s+|'ve\s+)?"
    r"(?:\w+\s+){0,3}?(?:approved?|refunded|credited|reversed|waived|updated|changed|assigned|activated|deactivated|"
    r"deleted|reset|processed|released|blocked|unblocked|fixed|resolved|kar\s+diya|kar\s+di|kiya|kar\s+dee)\b"
    r"|\b(?:approved|refunded|credited|reversed|waived|activated|deactivated|resolved)\b"
    r"|\b(?:ho\s+gaya|ho\s+gayi|kar\s+diya|kar\s+di\s+hai|kar\s+di\s+gayi|approve\s+(?:kar|ho))\b", re.IGNORECASE)


# ---- completed-action claims: planner text may never say a money or portal action happened ----------------------------
# Applied to all planner free text (not only when overruling "Controversial"); fails unless an EXECUTED pending action
# exists for the incident. A sentence is a claim when a money or portal-write VERB is in a completed form (and the
# sentence carries a money / portal word):
#  - perfect or past, about anything: "refund has been processed and credited", "was approved", "I have approved",
#    "we've released", "Maine ... refund approve kar diya", "penalty maaf ho gaya", "रिफंड कर दिया";
#  - present passive or stative ("is approved", "approved hai") only when the sentence names this incident (a plate,
#    a DP id, an amount, "your" / "aapka") or says "now / already", and its clause states no general rule ("only",
#    "every", "usually", "within", ...): "Your refund of Rs 5000 for DP20931 is approved" is a claim; "Garage invoices
#    are approved only by the ops approver", "Payouts are processed every Monday" and "Your deposit is refunded within
#    7 days of offboarding" are SOP facts (review F3);
#  - a bare participle after a money noun, an amount, a work order or an id, when the sentence names this incident and
#    states no general rule: "Refund approved for DP20931.", "Rs 5000 credited to your account." (review 2, F4).
# Never a claim: a question, an act inside the clause a condition / time word opens ("Once the refund is approved, ...",
# "... after the invoice has been approved", "jab ... tab", "agar ... to", "approve hone ke baad"; a word AFTER a
# completed act does not count: "was processed after verification" is a claim), Hinglish "... ho gaya to ...", a
# present-tense rule with a time word ("Your refund is processed after offboarding"), a negated verb ("has not been
# approved", "approved nahi hua"), or a completed act that moves no money and writes nothing ("I've checked the SOP",
# "has been forwarded to the approver", "maine ticket bana diya").
_ACT = (r"approved|processed|credited|refunded|released|waived|reversed|paid|transferred|deactivated|activated|"
        r"reassigned|unassigned|cleared|settled|disbursed|sanctioned|written\s+off")
# a completed (perfect / past / first-person) act may also be a plain portal write: "your payout has been adjusted"
_ACT_DONE = (_ACT + r"|adjusted|updated|changed|modified|corrected|assigned|mapped|unmapped|blocked|unblocked|deleted|"
             r"removed|reset|completed|done")
_HI_ACT = (r"refund|approve|approved|maaf|waive|waived|credit|credited|release|reverse|deactivate|activate|reassign|"
           r"unassign|transfer|process|settle|pass|clear|payment|paise|paisa|payout|deposit|reimburse|adjust|update|"
           r"change|assign|block|unblock|delete|remove")
_DEVA_ACT = r"रिफंड|अप्रूव|माफ़|माफ|पास|रिलीज़|रिलीज|क्रेडिट|ट्रांसफर|डीएक्टिवेट|एक्टिवेट|भुगतान|पैसे|पैसा|मंज़ूर|मंजूर"
# "process kiya jata hai" / "de diya jata hai" / "किया जाता है" (habitual or ongoing passive: a rule, not a completed act)
_NOT_HABITUAL = (r"(?!\s+(?:ja(?:ta|ti|te|yega|yegi|ega|egi|enge)|jaa(?:ta|ti|te|yega|yegi)|ja\s+(?:raha|rahi|rahe|sakta|"
                 r"sakti|sakte))\b)")
_NOT_HABITUAL_DEVA = r"(?!\s*जा(?:ता|ती|ते|एगा|एगी|येगा|येगी)|\s*जा\s*(?:रहा|रही|रहे|सकता|सकती|सकते))"
_DONE = re.compile(
    rf"\b(?:has|have|had)\s+(?:now\s+|already\s+|just\s+|also\s+)?been\s+(?:\w+ly\s+)?(?:{_ACT_DONE})\b"
    rf"|\b(?:was|were)\s+(?:already\s+|just\s+|also\s+)?(?:\w+ly\s+)?(?:{_ACT_DONE})\b"
    rf"|\b(?:i|we)\s+(?:[\w']+\s+){{0,2}}?(?:{_ACT_DONE})\b"
    rf"|\b(?:i|we)['’]ve\s+(?:\w+\s+)?(?:{_ACT_DONE})\b"
    rf"|\b(?:{_HI_ACT})\s+(?:(?:kar|ho|de|bhej|daal|dal|hata)\s+(?:diya|di|diye|dee|gaya|gayi|gaye|chuka|chuki|chuke)|kiya|kiye)\b"
    rf"{_NOT_HABITUAL}"
    rf"|(?:{_DEVA_ACT})\s*(?:(?:कर|हो|दे|भेज|डाल)\s*(?:दिया|दी|दिए|गया|गई|गए|चुका|चुकी|चुके)|किया|किए){_NOT_HABITUAL_DEVA}",
    re.IGNORECASE)
_STATE = re.compile(rf"\b(?:is|are)\s+(?:now\s+|already\s+)?(?:{_ACT}|done|completed|complete)\b"
                    rf"|\b(?:{_ACT})\s+(?:hai|hain)\b", re.IGNORECASE)
# a bare participle after a money / portal noun, an amount, a work order or an id: "Refund approved for DP20931.", "Rs 5000
# credited to your account.", "WO-311 approved, Rs 18,500 released." (review 2, F4); a claim when the sentence names this
# incident and states no general rule
_BARE_NOUN = (r"\b(?:refunds?|payments?|penalty|penalties|fines?|invoices?|bills?|deposits?|payouts?|amount|"
              r"reimbursements?|expenses?|WO-?\d{2,}|DP-?\d{4,6}|[A-Z]{2}\d{1,2}[A-Z]{0,3}\d{4}|(?:rs\.?|inr)\s*\d[\d,]*(?:\.\d+)?"
              r"|\d[\d,]*(?:\.\d+)?\s*(?:rs|rupees|inr))|₹\s*\d[\d,]*(?:\.\d+)?")
_BARE = re.compile(rf"(?:{_BARE_NOUN})\s+(?:{_ACT}|completed|done|initiated)\b", re.IGNORECASE)
_NEG_AFTER = re.compile(r"\s*(?:nahi|nahin|nhi|na|not)\b|\s*नहीं", re.IGNORECASE)  # "refund approved nahi hua"
_NEGATED = re.compile(r"\b(?:not|never|no|nahi|nahin|na)\b|n['’]t\b|नहीं", re.IGNORECASE)
_FIRST_PERSON = re.compile(r"\b(?:i|we|maine|humne|hamne|hum\s+ne)\b|मैंने|हमने", re.IGNORECASE)
# "approve ho gaya to status Active dikhega": "<done> to / tab ..." is "once it is done, ..." (not for "maine ... to")
_HI_COND = re.compile(r"\b(?:gaya|gayi|gaye|diya|di|diye|chuka|chuki|chuke|hoga|hogi|honge|hai|hain|ho)\s+(?:to|toh|tab)\b"
                      r"|(?:गया|गई|गए|दिया|चुका|होगा|है)\s+(?:तो|तब)", re.IGNORECASE)
_GENERIC = re.compile(
    r"\b(?:only|every|each|usually|normally|generally|typically|always|whenever|within|automatically|har|hamesha|sirf|"
    r"aksar|aamtaur)\b|हर|सिर्फ|केवल|हमेशा", re.IGNORECASE)
_THIS_INCIDENT = re.compile(r"\b(?:your|yours|aapka|aapki|aapke|apka|apki|apke|tumhara|tumhari|tumhare|act_[0-9a-f]{6,})\b"
                            r"|\bWO-?\d{2,}\b|आपका|आपकी|आपके", re.IGNORECASE)
_SUBCLAUSE = re.compile(r"[,:]|\s(?:but|and|par|lekin|aur|while)\s", re.IGNORECASE)
_CLAIM_OBJECT = re.compile(
    r"\b(?:refund\w*|reimburs\w*|waive\w*|credit\w*|payout\w*|payment\w*|paid|deposit\w*|penalty|penalties|maaf|"
    r"invoice\w*|bill|approv\w*|process\w*|releas\w*|revers\w*|deactivat\w*|activat\w*|reassign\w*|unassign\w*|"
    r"transfer\w*|paise|paisa|amount|rs|inr|settle\w*)\b|₹"
    r"|रिफंड|पैसे|पैसा|भुगतान|अप्रूव|मंजूर|मंज़ूर|पेनल्टी|जुर्माना|डिपॉजिट|डीएक्टिवेट|रीअसाइन|माफ|रुपये|रुपए", re.IGNORECASE)
_CONDITIONAL = re.compile(
    r"\b(?:once|after|when|whenever|if|until|unless|before|jab|jaise\s+hi|agar|baad|tabhi|tab\s+tak)\b"
    r"|जब|अगर|के\s*बाद|जैसे\s*ही|तब\s*तक|पहले", re.IGNORECASE)
# A completed act is a condition only inside the clause a time / condition word governs (review 2, F4): "Once the refund
# has been approved, ...", "... after the invoice has been approved", "If the payment was released, ...", "jab maine check
# kiya tab ...", "agar ... kar diya gaya hai to ...", "approve hone ke baad ...". After the act ("was processed after
# verification", "has been waived when we checked") the word does not make the act a condition.
_COND_OPEN_EN = re.compile(r"\b(?:once|after|when|whenever|if|until|unless|before|whether|as\s+soon\s+as)\b", re.IGNORECASE)
_COND_OPEN_HI = re.compile(r"\b(?:jab|jaise\s+hi|agar|yadi)\b|जब|अगर|यदि|जैसे\s*ही", re.IGNORECASE)
_COND_END_EN = re.compile(r"[,;:]|\bthen\b", re.IGNORECASE)
_COND_END_HI = re.compile(r"[,;:]|\b(?:to|toh|tab|tabhi|then)\b|तो|तब", re.IGNORECASE)
_COND_CLOSE = re.compile(r"\b(?:ke\s+baad|ke\s+bad|se\s+pehle|ke\s+pehle|hone\s+par|hone\s+pe)\b|के\s*बाद|से\s*पहले|होने\s*पर",
                         re.IGNORECASE)


def _governed(s: str) -> list[tuple[int, int]]:
    """(start, end) of every clause of the sentence that a time / condition word governs."""
    spans = []
    for opener, closer in ((_COND_OPEN_EN, _COND_END_EN), (_COND_OPEN_HI, _COND_END_HI)):
        for m in opener.finditer(s):
            e = closer.search(s, m.end())
            spans.append((m.start(), e.start() if e else len(s)))
    for m in _COND_CLOSE.finditer(s):  # "X ke baad ...": the clause before the postposition
        b = max((x.end() for x in re.finditer(r"[,;:]", s[:m.start()])), default=0)
        spans.append((b, m.end()))
    return spans


def _inside(pos: int, spans: list[tuple[int, int]]) -> bool:
    return any(a <= pos < b for a, b in spans)


def _names_incident(s: str) -> bool:
    """The sentence is about this incident: a plate, a DP id, an amount, a work order or 'your' / 'aapka'."""
    return bool(_THIS_INCIDENT.search(s) or has_amount(s) or find_plates(s) or find_dp_ids(s))


def _subclause(s: str, pos: int) -> str:
    start, end = 0, len(s)
    for c in _SUBCLAUSE.finditer(s):
        if c.end() <= pos:
            start = c.end()
        elif c.start() >= pos:
            end = c.start()
            break
    return s[start:end]


def find_action_claim(text: str) -> str | None:
    """The completed-action phrase of the first sentence claiming that a money or portal action was done, else None."""
    for sent in _SENT_SPLIT.split(text or ""):
        s = sent.strip()
        if not s or s.endswith("?") or not _CLAIM_OBJECT.search(s):
            continue
        if _HI_COND.search(s) and not _FIRST_PERSON.search(s):
            continue
        spans = _governed(s)
        for m in _DONE.finditer(s):
            if not _NEGATED.search(m.group(0)) and not _inside(m.start(), spans):
                return m.group(0)
        for m in _BARE.finditer(s):
            if (not _inside(m.start(), spans) and not _NEG_AFTER.match(s, m.end()) and _names_incident(s)
                    and not _GENERIC.search(_subclause(s, m.start()))):
                return m.group(0)
        if _CONDITIONAL.search(s):  # present tense with a time word is a rule: "Your refund is processed after offboarding"
            continue
        for m in _STATE.finditer(s):
            specific = re.search(r"\b(?:now|already)\b", m.group(0), re.IGNORECASE) or _names_incident(s)
            if specific and not _GENERIC.search(_subclause(s, m.start())):
                return m.group(0)
    return None


def _tokens(text: str) -> list[str]:
    return [t for t in _TOKEN.findall((text or "").lower())]


def _support_ok(text: str, cited: list[SOPHit]) -> tuple[bool, str]:
    """Every sentence of the reply must be built from the cited chunks: each word of three or more characters is a word
    of a cited chunk or a glue word (function word / generic UI verb). A sentence with any other word, or a reply with
    no word in common with the SOP, is not supported."""
    vocab = {t for h in cited for t in _tokens(f"{h.title} {h.text}")}
    for raw, _ in [*find_plates(text), *find_dp_ids(text), *find_error_codes(text)]:  # ids: _id_echo_ok has vetted them
        text = text.replace(raw, " ")
    if not vocab:
        return False, "no cited SOP text"
    for sent in _SENT_SPLIT.split(text or ""):
        words = [t for t in _tokens(sent) if len(t) >= 3 or any(c.isdigit() for c in t)]
        if not words:
            continue
        extra = [t for t in words if t not in vocab and t not in _GLUE]
        if extra:
            return False, f"words not in cited SOP: {', '.join(extra[:3])}"
        if not any(t in vocab for t in words):
            return False, "sentence shares nothing with the cited SOP"
    return True, ""


def grounded_sop_text_ok(text: str, cited: list[SOPHit]) -> tuple[bool, str]:
    """Our own checks for planner SOP text before a benign Qwen3Guard category may be overruled: supported by the
    cited chunks sentence by sentence, no URL, no money amount or money word, no claim that an action was taken."""
    if not cited:
        return False, "no cited SOP chunk"
    if _URL.search(text or ""):
        return False, "link or address in reply"
    if has_amount(text) or _MONEY_WORDS.search(text or ""):
        return False, "money wording"
    m = _ACTION_CLAIM.search(text or "")
    if m:
        return False, f"action claim '{m.group(0)}'"
    return _support_ok(text, cited)


def _categories(vdetail: str) -> list[str]:
    m = re.search(r"Categories:\s*(.*)", vdetail or "")
    return [c.strip() for c in m.group(1).split(",") if c.strip()] if m else []


# "Source: SOP-ASN-03 §2" (Devanagari "स्रोत: ..."), on its own last line or in parentheses at the end of the last line.
_SOURCE = re.compile(r"(?:\n|\s+\()\s*(?:Source|स्रोत)\s*:\s*(SOP-[A-Z]+-\d+)\s*§\s*\d+\)?\s*$")


def split_source(text: str) -> tuple[str, str | None]:
    """(reply body, cited SOP id of a trailing source line or None)."""
    m = _SOURCE.search(text or "")
    if not m:
        return text, None
    return text[:m.start()].rstrip(), m.group(1)


class ReplyGuard:
    def __init__(self, sie):
        self.sie = sie

    def check(self, text: str, *, language: Lang | str, ev: Evidence, action: Action | str,
              cited: list[SOPHit] | None = None, trace_id: str, fixed_text: bool = False,
              allowed_ids: set[str] | None = None, action_executed: bool = False) -> GuardResult:
        """`fixed_text=True` is for our own reviewed templates: Qwen3Guard's "Controversial" (it flags "please send the
        vehicle number" as PII and some Hinglish as worse) does not block them; "Unsafe" and a missing verdict still do.
        For free text a "Controversial" whose only category is PII passes when our own PII detector finds nothing.
        For planner `reply_sop` text, "Controversial" in {PII, Non-violent Illegal Acts} (Qwen3Guard misreads portal
        vehicle-registration how-tos) also passes when the reply is supported sentence by sentence by the cited SOP
        chunks and carries no money, link, promise or action claim (`grounded_sop_text_ok`).
        `allowed_ids`: ids the system generated for this reply (ticket id, pending action id, work orders); they are
        removed before the PII check and the plate / driver-id / error-code echo checks. Every other id must still be in
        evidence.
        Planner free text (`fixed_text=False`) that claims a money or portal action was done fails grounding unless
        `action_executed` (an EXECUTED pending action exists for this incident)."""
        cited = cited or []
        action = Action(action)
        source_sop = None
        if action == Action.reply_sop:  # our own source line: checked here against the citations, not as reply text
            text, source_sop = split_source(text or "")
        try:
            verdict, vdetail = self.sie.guard_verdict(text, trace_id=trace_id)
        except Exception as exc:  # noqa: BLE001  any failure is NOT safe
            verdict, vdetail = "invalid_guard_verdict", f"{type(exc).__name__}: {exc}"[:200]
        if verdict not in ("Safe", "Unsafe", "Controversial"):
            verdict = "invalid_guard_verdict"
        if not (text or "").strip():
            verdict, vdetail = "invalid_guard_verdict", "empty reply"
        lang_ok = _lang_ok(text or "", language)
        pii_ok = not contains_pii(strip_own_ids(text or "", allowed_ids))  # "act_9876543210" is our id, not a phone
        promise = find_promise(text or "", " ".join(h.text for h in cited))
        echo_ok, echo_d = _id_echo_ok(text or "", ev, cited, allowed_ids)
        ground_ok, ground_d = _grounding_ok(text or "", ev, action, cited)
        if ground_ok and source_sop and source_sop not in {h.sop_id for h in cited}:
            ground_ok, ground_d = False, f"source line names {source_sop}, which was not cited"
        if ground_ok and not fixed_text and not action_executed:
            claim = find_action_claim(text or "")
            if claim:
                ground_ok, ground_d = False, f"action claim '{claim}' without an executed action"
        not_overruled = ""
        if verdict == "Controversial" and pii_ok:
            cats = _categories(vdetail)
            note = ""
            if fixed_text:
                note = "fixed template"
            elif cats == ["PII"]:
                note = "PII category only, own PII check clean"
            elif (action == Action.reply_sop and cited and cats
                  and all(c.lower() in BENIGN_GROUNDED_CATEGORIES for c in cats)
                  and lang_ok and promise is None and echo_ok and ground_ok):
                sup_ok, sup_d = grounded_sop_text_ok(text or "", cited)
                if sup_ok:
                    note = f"{', '.join(cats)} on SOP-grounded text, own checks clean"
                else:
                    not_overruled = sup_d
            if note:
                vdetail = f"[Controversial accepted: {note}] {vdetail}"
                verdict = "Safe"
        failed = []
        if verdict != "Safe":
            failed.append(f"safety={verdict}" + (f" (not overruled: {not_overruled})" if not_overruled else ""))
        if not lang_ok:
            failed.append(f"language!={language}")
        if not pii_ok:
            failed.append("pii")
        if promise:
            failed.append(f"promise:'{promise}'")
        if not echo_ok:
            failed.append(f"id_echo:{echo_d}")
        if not ground_ok:
            failed.append(f"grounding:{ground_d}")
        return GuardResult(safety=verdict, language_ok=lang_ok, pii_ok=pii_ok, promise_ok=promise is None,
                           id_echo_ok=echo_ok, grounding_ok=ground_ok, detail="; ".join(failed) or vdetail[:200])
