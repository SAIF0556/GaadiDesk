"""Fixed reply templates in en / hi-Latn / hi-Deva. Used when a planner draft is replaced or fails the guard.
No template promises an outcome or a time."""

from __future__ import annotations

from app.contracts.schemas import Lang

_T: dict[str, dict[str, str]] = {
    "ask_vehicle": {
        "en": "Please share the vehicle number (for example MH12AB1234) so I can check this.",
        "hi-Latn": "Kripya gaadi ka number bhejein (jaise MH12AB1234), taaki main check kar sakun.",
        "hi-Deva": "कृपया गाड़ी का नंबर भेजें (जैसे MH12AB1234), ताकि मैं चेक कर सकूँ।"},
    "ask_driver": {
        "en": "Please share the driver partner ID (like DP10452) or the driver's name.",
        "hi-Latn": "Kripya driver partner ID (jaise DP10452) ya driver ka naam bhejein.",
        "hi-Deva": "कृपया ड्राइवर पार्टनर ID (जैसे DP10452) या ड्राइवर का नाम भेजें।"},
    "ask_confirm": {
        "en": "Did you mean {best}? Please reply yes, or send the correct number.",
        "hi-Latn": "Kya aapka matlab {best} hai? Haan bolein, ya sahi number bhejein.",
        "hi-Deva": "क्या आपका मतलब {best} है? हाँ बोलें, या सही नंबर भेजें।"},
    "no_match": {
        "en": "I could not find {query} in the portal. Please check the number and send it again.",
        "hi-Latn": "{query} portal mein nahi mila. Kripya number check karke dobara bhejein.",
        "hi-Deva": "{query} पोर्टल में नहीं मिला। कृपया नंबर चेक करके दोबारा भेजें।"},
    "ask_description": {
        "en": "Could you describe what you were trying to do and what happened, or send a screenshot?",
        "hi-Latn": "Kya karna chah rahe the aur kya hua, bata sakte hain? Screenshot bhi bhej sakte hain.",
        "hi-Deva": "आप क्या करना चाह रहे थे और क्या हुआ, बता सकते हैं? स्क्रीनशॉट भी भेज सकते हैं।"},
    "held": {
        "en": "This request needs approval from the ops team. It has been sent to them; nothing has changed yet.",
        "hi-Latn": "Is request ke liye ops team ki approval chahiye. Unhe bhej diya gaya hai; abhi kuch change nahi hua hai.",
        "hi-Deva": "इस रिक्वेस्ट के लिए ऑप्स टीम की अप्रूवल चाहिए। उन्हें भेज दिया गया है; अभी कुछ बदला नहीं है।"},
    "rejected": {
        "en": "The ops team did not approve this request. No change was made.",
        "hi-Latn": "Ops team ne yeh request approve nahi ki. Koi change nahi kiya gaya.",
        "hi-Deva": "ऑप्स टीम ने यह रिक्वेस्ट अप्रूव नहीं की। कोई बदलाव नहीं किया गया।"},
    "approved": {
        "en": "The ops team approved this request and it has been processed.",
        "hi-Latn": "Ops team ne yeh request approve kar di aur process ho gayi hai.",
        "hi-Deva": "ऑप्स टीम ने यह रिक्वेस्ट अप्रूव कर दी और प्रोसेस हो गई है।"},
    "ticket_added": {
        "en": "Noted. This is linked to ticket {ticket_id}, which the team is already tracking.",
        "hi-Latn": "Note kar liya. Yeh ticket {ticket_id} se jod diya gaya hai, jis par team pehle se kaam kar rahi hai.",
        "hi-Deva": "नोट कर लिया। यह टिकट {ticket_id} से जोड़ दिया गया है, जिस पर टीम पहले से काम कर रही है।"},
    "ticket_raised": {
        "en": "I have raised ticket {ticket_id} with the {pod} team.",
        "hi-Latn": "Maine {pod} team ke paas ticket {ticket_id} bana diya hai.",
        "hi-Deva": "मैंने {pod} टीम के पास टिकट {ticket_id} बना दिया है।"},
    "safe_fallback": {
        "en": "Thanks for the details. I have passed this to the ops team to look at.",
        "hi-Latn": "Details ke liye shukriya. Maine yeh ops team ko dekhne ke liye bhej diya hai.",
        "hi-Deva": "डिटेल्स के लिए शुक्रिया। मैंने यह ऑप्स टीम को देखने के लिए भेज दिया है।"},
    "handoff": {
        "en": "I could not find a documented answer for this, so I have passed it to the ops team.",
        "hi-Latn": "Iska documented jawab mujhe nahi mila, isliye maine ise ops team ko bhej diya hai.",
        "hi-Deva": "इसका डॉक्यूमेंटेड जवाब मुझे नहीं मिला, इसलिए मैंने इसे ऑप्स टीम को भेज दिया है।"},
    "approval_failed": {
        "en": "The ops team approved this, but the portal update did not go through. Ops will look into it.",
        "hi-Latn": "Ops team ne approve kiya, lekin portal update nahi ho paya. Ops dekh legi.",
        "hi-Deva": "ऑप्स टीम ने अप्रूव किया, लेकिन पोर्टल अपडेट नहीं हो पाया। ऑप्स देख लेगी।"},
    "not_approver": {
        "en": "Only listed ops approvers can approve or reject this request.",
        "hi-Latn": "Is request ko sirf listed ops approvers hi approve ya reject kar sakte hain.",
        "hi-Deva": "इस रिक्वेस्ट को सिर्फ़ लिस्टेड ऑप्स अप्रूवर ही अप्रूव या रिजेक्ट कर सकते हैं।"},
    "already_decided": {
        "en": "This request was already decided; nothing was changed again.",
        "hi-Latn": "Is request par pehle hi decision ho chuka hai; dobara kuch change nahi kiya.",
        "hi-Deva": "इस रिक्वेस्ट पर पहले ही फ़ैसला हो चुका है; दोबारा कुछ नहीं बदला।"},
    "sop_missing": {
        "en": "I could not find this in the guides. The ops team will take a look.",
        "hi-Latn": "Yeh guide mein nahi mila. Ops team dekh legi.",
        "hi-Deva": "यह गाइड में नहीं मिला। ऑप्स टीम देख लेगी।"},
}


class _Safe(dict):
    def __missing__(self, key: str) -> str:  # a missing slot never crashes a reply
        return "-"


def _lang_key(lang: Lang | str) -> str:
    v = lang.value if isinstance(lang, Lang) else str(lang)
    if v in ("en", "hi-Latn", "hi-Deva"):
        return v
    return "hi-Latn" if v == "mixed" else "en"


def kinds() -> list[str]:
    return sorted(_T)


def render(kind: str, lang: Lang | str, **slots) -> str:
    return _T[kind][_lang_key(lang)].format_map(_Safe(slots))
