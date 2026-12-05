"""ReplyGuard: every outbound draft passes Qwen3Guard Safe + language + PII + ID-echo + promise + grounding.
Fails closed: a guard error, empty or unparsable verdict is 'invalid_guard_verdict' and never passes."""

from __future__ import annotations

import json
import logging
import re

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


def _id_echo_ok(text: str, ev: Evidence, cited: list[SOPHit]) -> tuple[bool, str]:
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
    for n in _NUM.findall(text):
        if n.replace(",", "") not in have:
            return False, f"number {n} not found in cited SOP or evidence"
    return True, ""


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


class ReplyGuard:
    def __init__(self, sie):
        self.sie = sie

    def check(self, text: str, *, language: Lang | str, ev: Evidence, action: Action | str,
              cited: list[SOPHit] | None = None, trace_id: str, fixed_text: bool = False) -> GuardResult:
        """`fixed_text=True` is for our own reviewed templates: Qwen3Guard's "Controversial" (it flags "please send the
        vehicle number" as PII and some Hinglish as worse) does not block them; "Unsafe" and a missing verdict still do.
        For free text a "Controversial" whose only category is PII passes when our own PII detector finds nothing.
        For planner `reply_sop` text, "Controversial" in {PII, Non-violent Illegal Acts} (Qwen3Guard misreads portal
        vehicle-registration how-tos) also passes when the reply is supported sentence by sentence by the cited SOP
        chunks and carries no money, link, promise or action claim (`grounded_sop_text_ok`)."""
        cited = cited or []
        action = Action(action)
        try:
            verdict, vdetail = self.sie.guard_verdict(text, trace_id=trace_id)
        except Exception as exc:  # noqa: BLE001  any failure is NOT safe
            verdict, vdetail = "invalid_guard_verdict", f"{type(exc).__name__}: {exc}"[:200]
        if verdict not in ("Safe", "Unsafe", "Controversial"):
            verdict = "invalid_guard_verdict"
        if not (text or "").strip():
            verdict, vdetail = "invalid_guard_verdict", "empty reply"
        lang_ok = _lang_ok(text or "", language)
        pii_ok = not contains_pii(text or "")
        promise = find_promise(text or "", " ".join(h.text for h in cited))
        echo_ok, echo_d = _id_echo_ok(text or "", ev, cited)
        ground_ok, ground_d = _grounding_ok(text or "", ev, action, cited)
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
