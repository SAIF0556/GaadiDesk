"""What an approver's chat message decides about a held action: read_approval(text) -> ApprovalReading.

Fail-safe by construction (AGENTS.md rule 4: money and portal writes wait for a person). 'approve' needs POSITIVE
evidence: the message holds an approve word and EVERY other token is politeness or filler (FILLER: kar do, please,
ji, haan, ok, sir, bhai, thanks, it, this, ...), an id (plate, DP id, WO id, act_ id) or one of the emojis ✅ 👍 🙏.
Anything else is not an approval: "approve mt karo", "approve kal", "approve rok do", "approve 1850 only",
"approve?", "is it approved", "approve 🤔", "approve :(", "~approve~", "approve kar diya" (a report, not an instruction).

'reject' needs positive evidence too (a rejection is final: the request is closed and a later "approve" changes
nothing). The message must OPEN with the decision: every clause up to and including the one holding the reject word
(reject, deny, decline, cancel, disapprove, radd, namanjoor, रद्द, अस्वीकार, नामंज़ूर, ...) or "don't approve" /
"do not approve" / "dnt approve" is decision words only (reject words, filler, ids, ✅ 👍 🙏 ❌ 👎, a leading "no";
before the rejection also "no", "nahi", "not approved", "approve nahi"). A free reason may follow ("reject, amount galat
hai", "cancel kar do, galti se bheja tha"). Never a rejection: a negated reject word ("reject mat karo", "don't cancel"),
a far-away negation ("cancel karne ki zarurat nahi", "no need to cancel"), a status question or report ("is it
rejected", "reject ho gaya", "pichli baar reject hua tha"), a deferral or condition ("reject kal", "kal, reject kar do",
"reject karo, agar amount galat hai", "don't approve yet"), a doubt ("reject 🤔", "reject :/"), a question ("reject?",
"kya reject karna hai"), a strikethrough ("~reject~"), or approve and reject together ("approve ya reject").

ApprovalReading.intent:
- None: no approve or reject word at all; the message is an ordinary report for the normal pipeline.
- 'reject' / 'approve': as above. Rejecting writes nothing to the portal.
- 'unclear': everything else that mentions approving or rejecting. The caller changes nothing and asks again.
ApprovalReading.decision_only: every word is a decision word, a negation, a deferral, a question word or filler (ids
and emojis are fine): an attempt to decide ("approve", "approve mat karo", "reject kal"), not (also) a report ("cancel
button kaam nahi kar raha").
ApprovalReading.ids: canonical ids named in the message (act_ ids lower-case, WO-311, MH12QW4471, DP40218), so the
caller can check that they belong to the held action.
Words are matched as whole tokens, so "approval", "approached" and "karna" match nothing."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Literal

from app.matching.plate_regex import find_dp_ids, find_plates

Intent = Literal["approve", "reject", "unclear"]


def _norm(s: str) -> str:
    return unicodedata.normalize("NFC", s).lower()


def _words(s: str) -> frozenset[str]:
    return frozenset(_norm(w) for w in s.split())


APPROVE = _words("approve approved approves approving goahead manjoor manzoor manjur manzur"
                 " अप्रूव अप्रूव्ड मंजूर मंज़ूर")
REJECT = _words("reject rejected rejects rejecting deny denied denies decline declined declines cancel cancels cancelled"
                " canceled cancelling canceling disapprove disapproved radd namanjoor namanzoor namanjur namanzur"
                " रद्द अस्वीकार रिजेक्ट कैंसल नामंजूर नामंज़ूर")
NEGATION = _words("not no never dont dnt nt didnt doesnt isnt wont cant cannot shouldnt without nope nah"
                  " nahi nahin nhi nai ni na naa n mat mt matt मत नहीं नही नहि ना न")
# Hindi puts the negation after the verb: "reject mat karo", "approve nahi"
_NEG_AFTER = _words("mat mt matt nahi nahin nhi nai ni na naa n मत नहीं नही नहि ना न")
# "no, reject it" / "no reject" is a rejection: a bare "no" before a reject word does not negate it
_NO = _words("no nope nah")
_NEG_BEFORE_REJECT = NEGATION - _NO
QUESTION = _words("kya kyaa kyun kyu kyon kyo why should kab क्या क्यों कब")
DEFER = _words("yet abhi later kal tomorrow baad wait ruko ruk hold pehle phle pahle until till tak before after"
               " अभी कल बाद रुको रुक पहले तक")
# Words that take a decision back or leave it in doubt when they follow it in a later clause: "reject, maybe",
# "reject. jk", "cancel kar do... nahi rehne do" (leave it), "reject. mazaak tha" (it was a joke).
TAKE_BACK = _words("maybe perhaps shayad shaayad probably jk kidding joke mazaak mazak mazaq rehne rehene chhodo chodo"
                   " शायद मज़ाक मजाक रहने छोड़ो")
_TAIL_FILLER = _words("just bas tha thi hai")  # "just kidding", "mazaak tha": carry no reason of their own
# A condition anywhere, even in the reason after a rejection ("reject karo, agar amount galat hai"), is no rejection.
CONDITION = _words("if agar agr unless jab provided अगर जब यदि")
# The only words that may stand next to an approve word in a plain approval. Not "is": "is it approved" is a question.
FILLER = _words(
    "kar karo kro kr kardo krdo do de dijiye dijie kijiye kijie please pls plz plzz ok okay okk okey ji jee haan han haa"
    " haanji hanji yes yeah yep yup sure sir madam mam maam bhai bhaiya thanks thank thx shukriya dhanyavaad"
    " dhanyawad it this the request ise isko ye yeh ko hai now jaldi turant asap"
    " कर करो करदो दो दे दीजिए दीजिये कीजिए कीजिये प्लीज़ प्लीज ओके जी हाँ हां सर मैडम भाई धन्यवाद शुक्रिया इसे इसको"
    " यह ये को है रिक्वेस्ट जल्दी तुरंत")
OK_EMOJI = frozenset("✅\U0001F44D\U0001F64F")  # ✅ 👍 🙏 (skin tones and variation selectors are dropped first)
REJECT_EMOJI = frozenset("❌\U0001F44E\U0001F6AB⛔✖")  # ❌ 👎 🚫 ⛔ ✖: fit a rejection, never an approval
DOUBT_EMOJI = frozenset("\U0001F914⏳⌛\U0001F9D0\U0001F937")  # 🤔 ⏳ ⌛ 🧐 🤷 anywhere: not a decision
_CLAUSE_END = frozenset(",.;:!?？।॥\n…")
_DECOR = frozenset(" \t\r\f\v*_-'\"`()[]/|‘’“”") | _CLAUSE_END  # formatting and punctuation: skipped
_QUESTION_MARKS = frozenset("?？")
_STRIKE = "~"  # WhatsApp strikethrough: "~approve~" takes it back
# Text emoticons are made of punctuation that is otherwise skipped; a sad or doubtful face (":(", ":/", "-_-") is no
# plain approval or rejection, like 🤔 ❌ 👎 next to "approve". ":)" and ":-)" stay harmless.
_DOUBTFUL = re.compile(r"[:;=]['’]?-?[(\[/|\\]|-_-|\._\.|;_;")
# Only a smile stays harmless (":)", ":-)", ":))", "=)", "(:"). Any other run of two or more face characters (reversed,
# winking or annoyed: "):", ";)", "-.-", "-__-") is doubtful too. Dots alone are an ellipsis ("approve..."), not a face.
_HARMLESS_FACE = re.compile(r"[:=]-?\)+|\(+-?[:=]")
_FACE_RUN = re.compile(r"[:;=\-_.()/\\|]{2,}")

_DROP = re.compile("[\U0001F3FB-\U0001F3FF︎️‌‍]")
_APOSTROPHE = re.compile(r"(?<=\w)['’`](?=\w)")  # don't / don’t -> dont, n't -> nt
_GO_AHEAD = re.compile(r"\bgo[\s-]+ahead\b")
_THANK_YOU = re.compile(r"\bthank\s*(?:you|u)\b")
_ACT = re.compile(r"(?<![0-9a-z])act_[0-9a-f]{10}(?![0-9a-z])", re.IGNORECASE)
_WO = re.compile(r"(?<![0-9a-z])wo[\s-]?(\d{2,6})(?![0-9a-z])", re.IGNORECASE)
_PIECE = re.compile(r"[0-9a-zऀ-ॣ०-ॿ]+|\S")  # a word (Latin, digits, Devanagari) or one symbol


@dataclass(frozen=True)
class ApprovalReading:
    intent: Intent | None
    decision_only: bool
    ids: tuple[str, ...]


@dataclass
class _Clause:
    words: list[str] = field(default_factory=list)  # words and the emojis ✅ 👍 🙏
    marks: list[str] = field(default_factory=list)  # every other symbol in it (❌, ₹, ~, ?, 🤔, ...)


def find_ids(text: str | None) -> tuple[str, ...]:
    """Canonical ids in a text: act_ ids (lower-case), WO ids (WO-311), plates (MH12QW4471), DP ids (DP40218)."""
    return _cut_ids(_norm(text or ""))[1]


def _cut_ids(t: str) -> tuple[str, tuple[str, ...]]:
    """-> (text with every id replaced by a space, the ids in canonical form, in this order: act_, WO, plate, DP)."""
    ids: list[str] = []

    def cut(pattern: re.Pattern, canon) -> None:
        nonlocal t
        for m in list(pattern.finditer(t)):
            ids.append(canon(m))
        t = pattern.sub(" ", t)

    cut(_ACT, lambda m: m.group(0).lower())
    cut(_WO, lambda m: f"WO-{m.group(1)}")
    for finder in (find_plates, find_dp_ids):
        for raw, canon in finder(t):
            ids.append(canon)
            t = t.replace(raw, " ")
    return t, tuple(dict.fromkeys(ids))


def _clauses(t: str) -> tuple[list[_Clause], list[str]]:
    """-> (the clauses that hold a word, every symbol that is neither formatting nor ✅ 👍 🙏, in the whole text)."""
    clauses = [_Clause()]
    foreign: list[str] = []
    for piece in _PIECE.findall(t.replace("\n", " . ")):
        if piece in OK_EMOJI:
            clauses[-1].words.append(piece)
        elif piece in _DECOR:
            if piece in _QUESTION_MARKS:
                foreign.append(piece)
                clauses[-1].marks.append(piece)
            if piece in _CLAUSE_END:
                clauses.append(_Clause())
        elif len(piece) > 1 or piece.isalnum() or "ऀ" <= piece <= "ॿ":
            clauses[-1].words.append(piece)
        else:
            foreign.append(piece)
            clauses[-1].marks.append(piece)
    return [c for c in clauses if c.words], foreign


def _negated(clause: list[str], i: int, before: frozenset[str]) -> bool:
    return any(w in before for w in clause[max(0, i - 2):i]) or any(w in _NEG_AFTER for w in clause[i + 1:i + 3])


def _dont_span(clause: list[str], i: int) -> range | None:
    """Word positions of "dont approve" / "dnt approve" / "do not approve" / "do n't approve" ending at `i`, else None."""
    if clause[i] != "approve":
        return None
    prev = clause[max(0, i - 2):i]
    if prev[-1:] in (["dont"], ["dnt"]):
        return range(i - 1, i + 1)
    if prev in (["do", "not"], ["do", "nt"], ["don", "t"]):
        return range(i - 2, i + 1)
    return None


def read_approval(text: str | None) -> ApprovalReading:
    if not text or not text.strip():
        return ApprovalReading(None, False, ())
    t, ids = _cut_ids(_DROP.sub("", _norm(text)))
    t = _THANK_YOU.sub("thanks", _GO_AHEAD.sub("goahead", _APOSTROPHE.sub("", t)))
    clauses, foreign = _clauses(t)
    doubtful = _DOUBTFUL.findall(t) + [r for r in _FACE_RUN.findall(_HARMLESS_FACE.sub(" ", t)) if set(r) - {"."}]
    words = [w for c in clauses for w in c.words if w not in OK_EMOJI]
    decision_only = all(w in APPROVE or w in REJECT or w in NEGATION or w in DEFER or w in QUESTION or w in FILLER
                        for w in words)
    approves = [(ci, i) for ci, c in enumerate(clauses) for i, w in enumerate(c.words) if w in APPROVE]
    rejects = [(ci, i) for ci, c in enumerate(clauses) for i, w in enumerate(c.words) if w in REJECT]
    if not approves and not rejects:
        return ApprovalReading(None, decision_only, ids)
    return ApprovalReading(_intent(clauses, foreign, doubtful, approves, rejects), decision_only, ids)


def _intent(clauses: list[_Clause], foreign: list[str], doubtful: list[str], approves: list[tuple[int, int]],
            rejects: list[tuple[int, int]]) -> Intent:
    tokens = [w for c in clauses for w in c.words]
    asked = any(s in _QUESTION_MARKS for s in foreign) or any(w in QUESTION for w in tokens)
    if asked or _STRIKE in foreign:
        return "unclear"
    dont = {(ci, i): span for ci, i in approves if (span := _dont_span(clauses[ci].words, i)) is not None}
    if dont or rejects:
        return _rejection(clauses, foreign, doubtful, approves, rejects, dont)
    plain = not foreign and not doubtful and all(w in APPROVE or w in FILLER or w in OK_EMOJI for w in tokens)
    return "approve" if plain else "unclear"


def _rejection(clauses: list[_Clause], foreign: list[str], doubtful: list[str], approves: list[tuple[int, int]],
               rejects: list[tuple[int, int]], dont: dict[tuple[int, int], range]) -> Intent:
    """'reject' or 'unclear' for a message with a reject word or "don't approve" (see the module docstring)."""
    words = [w for c in clauses for w in c.words]
    if any(_negated(clauses[ci].words, i, _NEG_BEFORE_REJECT) for ci, i in rejects):
        return "unclear"  # "reject mat karo", "don't cancel", also next to another reject word
    if any(not _negated(clauses[ci].words, i, NEGATION) for ci, i in approves if (ci, i) not in dont):
        return "unclear"  # "approve ya reject": both, neither negated
    if dont and any(w in DEFER or w == "now" for w in words):
        return "unclear"  # "don't approve yet" / "don't approve now": not now, not no
    if doubtful or DOUBT_EMOJI.intersection(foreign) or any(w in CONDITION for w in words):
        return "unclear"  # "reject :/", "reject 🤔", "reject karo, agar amount galat hai"
    heads = {ci for ci, _ in rejects} | {ci for ci, _ in dont}
    for ci, c in enumerate(clauses):
        if ci in heads:
            spans = [span for (cj, _), span in dont.items() if cj == ci]
            if not _rejecting_clause(c, spans):
                return "unclear"
            if any(_takes_back(t) for t in clauses[ci + 1:]):
                return "unclear"  # "reject. no wait", "reject, kal", "reject, maybe", "reject. jk": taken back or put off
            return "reject"
        if not _leading_clause(c):
            return "unclear"  # something else comes before the rejection: "kal, reject kar do", "agar ..., reject"
    return "unclear"


def _takes_back(c: _Clause) -> bool:
    """A clause after the rejection made only of negation, deferral, doubt or retraction words (plus filler), with at
    least one of them: "no wait", "kal", "abhi nahi", "not sure", "maybe", "jk", "nahi rehne do". A clause with a reason
    of its own ("amount galat hai", "kal naya bill aayega") or only a courtesy ("thanks", "ok") does not."""
    hedges = NEGATION | DEFER | TAKE_BACK
    words = [w for w in c.words if w not in OK_EMOJI]
    return (any(w in hedges for w in words)
            and all(w in hedges or w in FILLER or w in _TAIL_FILLER for w in words))


def _rejecting_clause(c: _Clause, dont_spans: list[range]) -> bool:
    """The clause that rejects: reject words, filler, ✅ 👍 🙏 ❌ 👎 🚫 ⛔ ✖, a leading "no" ("no reject") and the words of
    "don't approve". "is it rejected", "reject kal", "cancel button kaam nahi kar raha" and "no need to cancel" fail."""
    in_dont = {j for span in dont_spans for j in span}
    for j, w in enumerate(c.words):
        if not (j in in_dont or w in REJECT or w in FILLER or w in OK_EMOJI or (j == 0 and w in _NO)):
            return False
    return set(c.marks) <= REJECT_EMOJI


def _leading_clause(c: _Clause) -> bool:
    """A clause before the rejecting one: decision words only ("no", "nahi", "not approved", "approve nahi", "ok")."""
    return (all(w in APPROVE or w in REJECT or w in NEGATION or w in FILLER or w in OK_EMOJI for w in c.words)
            and set(c.marks) <= REJECT_EMOJI)


def parse_approval_intent(text: str | None) -> Intent | None:
    """'approve' | 'reject' | 'unclear' | None (see the module docstring)."""
    return read_approval(text).intent
