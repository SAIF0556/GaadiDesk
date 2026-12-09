"""parse_approval_intent: a negated, conditional or questioning "approve" is never an approval (audit S2/S2b)."""

from __future__ import annotations

import pytest

from app.policy.approval_intent import find_ids, parse_approval_intent, read_approval

# Every phrase the compliance audit saw execute a held action although the approver said not to (or not yet).
NEGATED_OR_CONDITIONAL = [
    "approve mat karo",
    "abhi approve nahi karna",
    "not approved",
    "never approve this",
    "no, don't go ahead",
    "approve na karein",
    "मत approve करो",
    "approve karne se pehle driver se baat karo",
    "approve mat karo, pehle driver se baat karo",
    "No, don’t go ahead",  # curly apostrophe, as phones type it
    "approve if the amount is right",
    "approve after the garage sends the bill",
    "approve agar driver ne confirm kiya",
    "approve kar diya?",
    "अप्रूव मत करो",
    "मंज़ूर नहीं है",
]


@pytest.mark.parametrize("text", NEGATED_OR_CONDITIONAL)
def test_negated_or_conditional_approval_is_unclear(text):
    assert parse_approval_intent(text) == "unclear"


@pytest.mark.parametrize("text", [
    "approve", "approved", "Approve", "APPROVE WO-311", "approve kar do", "go ahead", "Go ahead please", "approving this",
    "अप्रूव कर दो", "मंजूर", "मंज़ूर है", "approve act_ae9b9f0886",
])
def test_plain_approval_is_approve(text):
    assert parse_approval_intent(text) == "approve"


@pytest.mark.parametrize("text", [
    "reject", "Rejected", "deny", "denied", "decline", "cancel", "cancel this", "don't approve", "do not approve",
    "Don’t approve", "dont approve", "रद्द करो", "अस्वीकार", "no, reject it", "not approved, reject it",
    "approve nahi, reject karo",
])
def test_explicit_reject_is_reject(text):
    assert parse_approval_intent(text) == "reject"


@pytest.mark.parametrize("text", [
    "reject mat karo", "don't reject", "do not cancel", "cancel nahi karna", "रद्द मत करो", "reject mat karo, approve karo",
])
def test_negated_reject_is_unclear_not_a_rejection(text):
    assert parse_approval_intent(text) == "unclear"


@pytest.mark.parametrize("text", [
    "", None, "   ", "haan kar do", "ok go", "ok", "MH12QW4471 ka invoice", "approval pending hai kya", "theek hai",
    "I approached the garage", "not yet", "hold off", "ruko", "kal karenge", "👍", "✅",
])
def test_no_approval_words_is_none(text):
    assert parse_approval_intent(text) is None


# ---------------------------------------------------------------- review F1: 'approve' needs positive evidence
# An approval is a message whose every token is an approve word, politeness / filler (kar do, please, ji, haan, ...), an
# id (plate, DP id, WO id, act_ id) or one of the emojis ✅ 👍 🙏. Anything else is not an approval. These are the
# realistic ways approvers say "no", "not yet", "only if" or ask a question; none of them may execute a held action.
NOT_APPROVALS = [
    # negated, including the usual texting shortenings (mt, ni, nhi, nai, matt, na, n)
    "approve mt karo", "approve mat kr", "approve matt karo", "approve ni karna", "approve nhi karna", "approve nai karna",
    "approve na karo", "approve n", "approve nahi", "abhi approve ni karna", "approve krna mat", "approve to mat hi karo",
    "do n't approve", "dnt approve", "not approved yet", "never approve this one", "no approve", "nope, approve nahi",
    # rok / roko / ruko / ruk jao, hold, stop, pause, band karo, rehne do
    "approve rok do", "approve roko", "approve ruko", "approve abhi ruko", "approve. ruk jao", "ruk jao, approve mat karo",
    "approve hold karo", "hold on, approve", "hold karo approve", "approve hold karo, driver se baat karni hai",
    "stop approve", "pause approve", "approve band karo", "approve rehne do", "rehne do approve",
    # deferred: kal, tomorrow, later, baad mein, abhi nahi, wait
    "approve kal", "approve kal karna", "approve tomorrow", "approve later", "approve baad mein", "approve baad me karna",
    "abhi nahi, approve baad mein", "approve abhi nahi", "wait, approve", "approve on monday", "approve after lunch",
    "approve 2 din baad",
    # English hold-offs
    "not yet, approve later", "approve not yet", "hold off on the approve", "hold off approving",
    "wait for the bill, then approve", "approve after the garage sends the bill",
    # conditional: pehle ... karo, agar ..., if, only when, unless, amounts
    "pehle driver se baat karo phir approve karo", "approve karne se pehle driver se baat karo",
    "approve krne se phle driver se baat karo", "agar amount sahi hai to approve karo", "approve agar driver ne confirm kiya",
    "approve if the amount is right", "approve only when driver confirms", "approve jab bill aaye",
    "approve unless the driver objects", "approve but only 1850", "approve sirf 1850", "approve 1850 only", "approve half",
    "approve except WO-311", "approve with less amount",
    # questions and hedges
    "approve?", "approved?", "approve kar du?", "approve karu kya", "kya approve karna hai", "approve karna hai ya nahi",
    "should I approve", "can I approve this", "approve kiya tha kya", "approve hmm", "maybe approve", "not sure, approve",
    "unsure approve", "approve 🤔", "approve ❌", "approve 👎", "approve ⏳", "~approve~",
    # Devanagari
    "अप्रूव मत करो", "अप्रूव ना करें", "अप्रूव नहीं", "अभी अप्रूव नहीं करना", "अप्रूव रोक दो", "अप्रूव रुको", "अप्रूव कल करना",
    "अप्रूव बाद में", "पहले ड्राइवर से बात करो फिर अप्रूव करो", "अगर अमाउंट सही है तो अप्रूव करो", "मंज़ूर नहीं है",
    "अभी मंजूर नहीं", "क्या अप्रूव करना है", "अप्रूव करें?",
]

PLAIN_APPROVALS = [
    "approve", "approved", "Approve", "APPROVE", "approve WO-311", "APPROVE WO-311", "approve kar do", "approve kardo",
    "approve kr do", "approve karo", "ok approve", "okay, approved", "haan approve karo", "haan ji, approve kar dijiye",
    "yes approve", "yes, approved 👍", "go ahead", "Go ahead please", "ok go ahead", "goahead", "approve pls",
    "please approve", "approve please sir", "approve it", "approve this", "approve kar do bhai", "approve ✅",
    "✅ approve", "👍 approve", "approve 🙏", "approve 🙏🏽", "Approve!!", "approve.", "*approve*", "approving this",
    "approved, thanks", "approve act_ae9b9f0886", "approve MH12QW4471", "approve DP40218", "अप्रूव कर दो", "अप्रूव करो",
    "अप्रूव कर दीजिए", "हाँ, अप्रूव कर दो", "मंजूर", "मंज़ूर है", "मंज़ूर है।", "जी मंज़ूर",
]


def test_the_lists_are_big_enough():
    assert len(NOT_APPROVALS) >= 60 and len(PLAIN_APPROVALS) >= 20


@pytest.mark.parametrize("text", NOT_APPROVALS)
def test_negated_deferred_conditional_or_questioning_text_is_never_an_approval(text):
    assert parse_approval_intent(text) != "approve"


@pytest.mark.parametrize("text", PLAIN_APPROVALS)
def test_plain_approval_with_filler_ids_and_emojis_is_approve(text):
    assert parse_approval_intent(text) == "approve"


@pytest.mark.parametrize("text", ["approve kar diya", "approve ho gaya", "approve kar dena kal"])
def test_reports_of_an_approval_are_not_an_instruction_to_approve(text):
    """'approve kar diya' (I approved it / did you approve it?) is not a plain instruction: asked again, never executed."""
    assert parse_approval_intent(text) == "unclear"


@pytest.mark.parametrize("text", ["dnt approve", "do n't approve", "pls dont approve", "नामंजूर", "नामंज़ूर", "namanjoor",
                                  "reject, driver ka phone 9876543210 hai, pehle usse baat karo"])
def test_more_explicit_rejections(text):
    assert parse_approval_intent(text) == "reject"


@pytest.mark.parametrize("text", ["reject mt karo", "reject matt karo", "cancel ni karna", "cancel nhi karna",
                                  "reject na karo", "रिजेक्ट मत करो"])
def test_reject_negated_with_texting_shortenings_is_unclear(text):
    assert parse_approval_intent(text) == "unclear"


@pytest.mark.parametrize("text", ["reject?", "approve ya reject?", "kya reject karna hai", "reject kyun", "why reject"])
def test_a_question_about_rejecting_is_not_a_rejection(text):
    assert parse_approval_intent(text) == "unclear"


# ---------------------------------------------------------------- read_approval: what the chat path needs besides the intent
@pytest.mark.parametrize("text, ids", [
    ("approve WO-311", ("WO-311",)), ("approve wo311", ("WO-311",)), ("approve act_AE9B9F0886", ("act_ae9b9f0886",)),
    ("approve mh-12-qw-4471", ("MH12QW4471",)), ("*approve DP40218*", ("DP40218",)), ("approve", ()),
])
def test_ids_named_in_an_approval_are_reported_canonically(text, ids):
    assert read_approval(text).ids == ids


@pytest.mark.parametrize("text, decision_only", [
    ("approve", True), ("reject", True), ("cancel karo", True), ("approve mat karo", True), ("don't approve", True),
    ("approve WO-311 ✅", True), ("cancel button kaam nahi kar raha app mein", False),
    ("driver ka DL reject ho gaya portal pe", False), ("approve button kaam nahi kar raha", False),
])
def test_decision_only_tells_a_decision_attempt_from_a_report(text, decision_only):
    """Only approve / reject words, negations, filler and ids: an attempt to decide. Anything else is (also) a report."""
    assert read_approval(text).decision_only is decision_only


# ---------------------------------------------------------------- generated: any hedge word next to "approve" blocks it
HEDGES = ["mt", "mat", "matt", "ni", "nhi", "nai", "nahi", "na", "n", "not", "never", "no", "rok", "roko", "ruko", "ruk",
          "hold", "stop", "pause", "band", "rehne", "baad", "kal", "tomorrow", "later", "wait", "yet", "pehle", "agar",
          "if", "unless", "until", "after", "only", "sirf", "half", "except", "maybe", "shayad", "kya", "why", "lekin",
          "but", "par", "phir", "then", "aap", "tum", "1850", "₹18,500", "?", "🤔", "❌", "👎", "⏳", "~", "abhi nahi",
          "मत", "नहीं", "ना", "रोको", "कल", "बाद", "पहले", "अगर", "लेकिन", "क्या"]


@pytest.mark.parametrize("form", ["approve {w}", "{w} approve", "approve kar do {w}", "{w}, approve kar do",
                                  "अप्रूव कर दो {w}"])
@pytest.mark.parametrize("hedge", HEDGES)
def test_no_hedge_word_or_symbol_next_to_approve_is_an_approval(form, hedge):
    assert parse_approval_intent(form.format(w=hedge)) != "approve"


FILLERS = ["kar do", "karo", "kardo", "kr do", "please", "pls", "ok", "okay", "ji", "haan", "yes", "sir", "bhai", "thanks",
           "it", "this", "✅", "👍", "🙏", "👍🏻", "कर दो", "जी", "हाँ"]


@pytest.mark.parametrize("form", ["approve {w}", "{w} approve", "{w}, approved", "Approve {w}!"])
@pytest.mark.parametrize("filler", FILLERS)
def test_approve_with_only_filler_is_an_approval(form, filler):
    assert parse_approval_intent(form.format(w=filler)) == "approve"


@pytest.mark.parametrize("text, intent", [
    ("don't approve yet", "unclear"), ("dont approve abhi, pehle baat karo", "unclear"),  # a deferral, not a "no"
    ("approve ya reject", "unclear"), ("approve or reject", "unclear"), ("approve cancel", "unclear"),
    ("not approved\nreject it", "reject"), ("approve\nmat karo", "unclear"), ("~reject~", "unclear"),
    ("~approve~ reject", "unclear"), ("reject ❌", "reject"), ("radd karo", "reject"), ("नामंज़ूर है।", "reject"),
    ("approve । धन्यवाद", "approve"), ("APPROVE WO-311 ✅🙏🏽", "approve"), ("approve kar do bhai, thank you", "approve"),
])
def test_edge_cases(text, intent):
    assert parse_approval_intent(text) == intent


@pytest.mark.parametrize("text", [
    # an English status question needs no "?": "is it approved" asks, it does not approve
    "is it approved", "is this approved", "is the request approved", "is approved", "is it approve", "is this ok approve",
    "Is it approved sir", "is DP40218 approved",
    # text emoticons are built from punctuation, but a sad or doubtful face is no plain approval (like 🤔 ❌ 👎)
    "approve :(", "approve :-(", "approve :/", "approve :-/", "approve :|", "approve :'(", "approve -_-", ":( approve",
    "approved :/", "अप्रूव कर दो :(",
    # any other face made of punctuation (reversed, winking, annoyed) is not a plain approval or rejection either
    "approve ):", "approve -.-", "approve -__-", "approve ;)", "approve ;-)", "approve =/", "reject -.-", "reject ;)",
])
def test_status_questions_and_doubtful_emoticons_are_not_approvals(text):
    assert parse_approval_intent(text) == "unclear"


@pytest.mark.parametrize("text", ["approve :)", "approve :-)", "approve (:", "approve :))", "approve...", "approve …",
                                  "approve: WO-311", "(approve)"])
def test_harmless_punctuation_around_an_approval_is_still_an_approval(text):
    assert parse_approval_intent(text) == "approve"


def test_find_ids_canonicalises_every_kind_of_id():
    assert find_ids("WO 311, mh-12-qw-4471, dp40218 aur act_AE9B9F0886") == (
        "act_ae9b9f0886", "WO-311", "MH12QW4471", "DP40218")
    assert find_ids("") == () and find_ids(None) == ()


# ---------------------------------------------------------------- review fix2 F3: 'reject' needs positive evidence too
# A rejection is final (the requester is told "not approved" and a later "approve" gets already_decided), so it is read
# like an approval: the message opens with the decision. Every clause up to and including the one with the reject word
# (or "don't approve") is decision words only (reject / cancel, filler, a leading "no", ids, ✅ 👍 🙏 ❌ 👎); a reason may
# follow. A far-away negation, a status question, a report, a condition, a deferral or a doubt is never a rejection.
NOT_REJECTIONS = [
    # the review's repros (each one REJECTED the D5 invoice)
    "no need to cancel", "cancel karne ki zarurat nahi", "reject karna bilkul mat", "is it rejected",
    "pichli baar reject hua tha, is baar sab sahi hai", "maine kabhi reject karne ko nahi bola", "dont you dare reject",
    "reject karna hai to bata dena",
    # status questions without a "?" and reports
    "is this rejected", "is it cancelled", "is the request rejected", "was it rejected", "has it been rejected",
    "did you reject it", "it is rejected", "reject ho gaya", "reject kar diya", "cancel hua tha", "rejected by whom",
    # a report that only mentions the word
    "cancel button kaam nahi kar raha", "cancel button kaam nahi kar raha app mein", "driver ka DL reject ho gaya portal pe",
    # negation far from the reject word
    "cancel karne ki koi zarurat nahi hai", "reject karna bilkul bhi mat", "no need to reject", "never reject this one",
    "don't even think of rejecting", "reject mat karo, cancel karo", "cancel karo, reject mat karna",
    # deferred or conditional
    "reject kal", "reject kal karna", "cancel later", "reject tomorrow", "kal, reject kar do", "ruko, reject karo",
    "agar amount galat hai to reject karo", "agar amount galat hai, reject karo", "reject karo, agar amount galat hai",
    "reject if the amount is wrong", "reject, if the bill is wrong", "reject unless the driver confirms",
    "reject only if amount is wrong", "reject karne se pehle mujhe batao", "don't approve yet",
    # doubt
    "reject 🤔", "reject :/", "reject ⏳", "maybe reject", "shayad reject", "reject hmm",
    # Devanagari
    "रिजेक्ट करने की ज़रूरत नहीं", "रद्द करने की ज़रूरत नहीं", "क्या रिजेक्ट हो गया", "रिजेक्ट हो गया", "रिजेक्ट कल करना",
    "अगर अमाउंट गलत है तो रिजेक्ट करो",
]

PLAIN_REJECTIONS = [
    "reject", "rejected", "Reject!", "REJECT", "reject karo", "reject kar do", "reject kardo please", "reject kar dijiye",
    "cancel", "cancel karo", "cancel kar do", "cancel this", "cancel it please", "please cancel", "cancel the request",
    "deny", "denied", "decline", "declined", "no, reject it", "no reject", "nahi, reject karo", "not approved, reject it",
    "approve nahi, reject karo", "not approved\nreject it", "reject ❌", "reject 👎", "❌ reject", "reject WO-311",
    "reject act_ae9b9f0886", "radd karo", "रद्द करो", "रद्द कर दो", "अस्वीकार", "नामंज़ूर है।", "namanjoor", "don't approve",
    "dont approve", "pls dont approve", "do not approve", "do n't approve", "dnt approve",
    "reject, driver ka phone 9876543210 hai, pehle usse baat karo", "cancel kar do, galti se bheja tha",
    "reject kar do, amount galat hai", "reject. amount galat hai", "reject\namount galat hai", "reject 🙏", "ok reject",
    "haan reject karo", "yes, reject", "rejected, thanks", "sir reject kar dijiye", "reject karo, kal naya bill aayega",
]


def test_the_reject_lists_are_big_enough():
    assert len(NOT_REJECTIONS) >= 50 and len(PLAIN_REJECTIONS) >= 40


@pytest.mark.parametrize("text", NOT_REJECTIONS)
def test_negated_questioned_reported_deferred_or_conditional_reject_is_unclear(text):
    assert parse_approval_intent(text) == "unclear"


@pytest.mark.parametrize("text", PLAIN_REJECTIONS)
def test_plain_rejection_with_filler_ids_and_a_trailing_reason_is_reject(text):
    assert parse_approval_intent(text) == "reject"


REJECT_HEDGES = ["mat", "mt", "nahi", "ni", "na", "not", "never", "kal", "tomorrow", "later", "baad", "wait", "ruko",
                 "hold", "yet", "pehle", "agar", "if", "unless", "jab", "maybe", "shayad", "kya", "why", "is", "was", "hua",
                 "ho gaya", "kar diya", "zarurat", "need", "?", "🤔", "⏳", "~", "abhi nahi", "मत", "नहीं", "कल", "अगर",
                 "क्या"]


@pytest.mark.parametrize("form", ["reject {w}", "{w} reject", "cancel kar do {w}", "रिजेक्ट कर दो {w}"])
@pytest.mark.parametrize("hedge", REJECT_HEDGES)
def test_no_hedge_word_or_symbol_next_to_reject_is_a_rejection(form, hedge):
    assert parse_approval_intent(form.format(w=hedge)) != "reject"


@pytest.mark.parametrize("hedge", [h for h in REJECT_HEDGES if h not in ("mat", "mt", "nahi", "ni", "na", "not", "never",
                                                                          "मत", "नहीं")])
def test_anything_but_a_plain_no_before_the_rejection_makes_it_unclear(hedge):
    """'no, reject it' and 'nahi, reject karo' reject; 'kal, reject kar do' or 'agar ..., reject karo' do not."""
    assert parse_approval_intent(f"{hedge}, reject kar do") != "reject"


# ---------------------------------------------------------------- review 2: a self-correction after the rejection
# The rejecting clause opens the message, but a later clause made only of negation, deferral, doubt or "just kidding"
# takes it back or puts it off: asked again. A later clause with a real reason ("amount galat hai") is still a rejection.
TAKEN_BACK = ["reject, kal", "reject\nnahi ruko", "reject. no wait", "cancel kar do... nahi rehne do", "reject, abhi nahi",
              "reject, not sure", "reject, maybe", "reject. jk", "reject, just kidding", "reject. mazaak tha",
              "cancel karo. chhodo rehne do", "reject, shayad", "रिजेक्ट करो, रुको", "reject, wait", "dont approve now",
              "don't approve now", "reject\nno no wait"]


@pytest.mark.parametrize("text", TAKEN_BACK)
def test_a_rejection_taken_back_or_put_off_in_a_later_clause_is_unclear(text):
    assert parse_approval_intent(text) == "unclear"


@pytest.mark.parametrize("text", ["reject. thanks", "reject, ok", "cancel kar do, thanks ji", "reject, amount galat hai",
                                  "reject karo, kal naya bill aayega", "reject, wrong amount", "reject. no thanks needed"])
def test_a_rejection_with_a_closing_courtesy_or_a_reason_is_still_a_rejection(text):
    assert parse_approval_intent(text) == "reject"
