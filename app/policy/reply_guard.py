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


class ReplyGuard:
    def __init__(self, sie):
        self.sie = sie

    def check(self, text: str, *, language: Lang | str, ev: Evidence, action: Action | str,
              cited: list[SOPHit] | None = None, trace_id: str, fixed_text: bool = False) -> GuardResult:
        """`fixed_text=True` is for our own reviewed templates: Qwen3Guard's "Controversial" (it flags "please send the
        vehicle number" as PII and some Hinglish as worse) does not block them; "Unsafe" and a missing verdict still do.
        For free text a "Controversial" whose only category is PII passes when our own PII detector finds nothing."""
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
        if verdict == "Controversial" and pii_ok:
            m = re.search(r"Categories:\s*(.*)", vdetail or "")
            cats = [c.strip() for c in m.group(1).split(",")] if m else []
            if fixed_text or cats == ["PII"]:
                vdetail = f"[Controversial accepted: {'fixed template' if fixed_text else 'PII category only, own PII check clean'}] {vdetail}"
                verdict = "Safe"
        promise = find_promise(text or "", " ".join(h.text for h in cited))
        echo_ok, echo_d = _id_echo_ok(text or "", ev, cited)
        ground_ok, ground_d = _grounding_ok(text or "", ev, action, cited)
        failed = []
        if verdict != "Safe":
            failed.append(f"safety={verdict}")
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
