"""Slot-aware weighted edit distance for Indian plates (spec 10.1).

Costs (units of "one full edit" = 1.0):
- OCR/speech-confusable character in the WRONG slot type (letter slot gets a digit look-alike, digit slot gets a
  letter look-alike): 0.3
- same-type substitution: 1.0, insertion / deletion: 1.0
- legacy state swap (TS<->TG, OR<->OD, UA<->UK): 0.1 for the whole 2-letter code
- look-alike state pair (MH<->MN, KA<->KL, UP<->UK, DL<->DI): 0.5 for the whole 2-letter code
confidence = 1 - cost / len(target canonical).   `slot_aware=False` is plain Levenshtein (ablation arm no_ocr_fix).
"""

from __future__ import annotations

from app.matching.plate_regex import PLATE

# digit -> letters that OCR / speech commonly confuse with it
DIGIT_LOOKALIKES: dict[str, str] = {"0": "ODQ", "1": "ILJ", "5": "S", "8": "B", "2": "Z", "6": "G", "4": "A", "7": "T"}
LEGACY_STATE_PAIRS = {frozenset(p) for p in (("TS", "TG"), ("OR", "OD"), ("UA", "UK"))}
LOOKALIKE_STATE_PAIRS = {frozenset(p) for p in (("MH", "MN"), ("KA", "KL"), ("UP", "UK"), ("DL", "DI"))}
EPS = 1e-9


def slot_types(target: str) -> list[str]:
    """'L' (letter slot) or 'D' (digit slot) per character of a canonical plate. Falls back to the char's own type."""
    m = PLATE.match(target)
    if not m:
        return ["D" if ch.isdigit() else "L" for ch in target]
    types = ["?"] * len(target)
    letter_groups = ("state", "series", "bhser", "tstate", "tser")
    for name, (a, b) in ((n, m.span(n)) for n in m.groupdict()):
        if a < 0:
            continue
        for i in range(a, b):
            types[i] = "L" if name in letter_groups else "D"  # every other group is digits
    for i, ch in enumerate(target):  # literal 'BH' and 'T' are letters; anything left unassigned follows the char
        if types[i] == "?":
            types[i] = "D" if ch.isdigit() else "L"
    return types


def _sub_cost(q: str, t: str, slot: str, slot_aware: bool) -> tuple[float, str]:
    if q == t:
        return 0.0, ""
    if slot_aware:
        if slot == "D" and q.isalpha() and q in DIGIT_LOOKALIKES.get(t, ""):
            return 0.3, f"{q}->{t} in digit slot, cost 0.3"
        if slot == "L" and q.isdigit() and t in DIGIT_LOOKALIKES.get(q, ""):
            return 0.3, f"{q}->{t} in letter slot, cost 0.3"
    kind = "digit" if slot == "D" else "letter"
    return 1.0, f"{q}->{t} {kind} substitution, cost 1.0"


def _dp(q: str, t: str, slots: list[str], slot_aware: bool) -> tuple[float, list[str]]:
    n, m = len(q), len(t)
    dp = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        dp[i][0] = float(i)
    for j in range(1, m + 1):
        dp[0][j] = float(j)
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            sub, _ = _sub_cost(q[i - 1], t[j - 1], slots[j - 1], slot_aware)
            dp[i][j] = min(dp[i - 1][j - 1] + sub, dp[i - 1][j] + 1.0, dp[i][j - 1] + 1.0)
    reasons: list[str] = []
    i, j = n, m
    while i > 0 or j > 0:
        if i > 0 and j > 0:
            sub, why = _sub_cost(q[i - 1], t[j - 1], slots[j - 1], slot_aware)
            if abs(dp[i][j] - (dp[i - 1][j - 1] + sub)) < EPS:
                if why:
                    reasons.append(why)
                i, j = i - 1, j - 1
                continue
        if i > 0 and abs(dp[i][j] - (dp[i - 1][j] + 1.0)) < EPS:
            reasons.append(f"extra {q[i - 1]}, cost 1.0")
            i -= 1
        else:
            reasons.append(f"missing {t[j - 1]}, cost 1.0")
            j -= 1
    reasons.reverse()
    return dp[n][m], reasons


def weighted_distance(query: str, target: str, *, slot_aware: bool = True) -> tuple[float, list[str]]:
    """Cost and human-readable reasons to turn `query` into `target` (both canonical: upper case, no separators)."""
    slots = slot_types(target)
    prefix_cost, prefix_reasons = 0.0, []
    q, t = query, target
    if slot_aware and len(q) >= 2 and len(t) >= 2 and q[:2] != t[:2] and t[:2].isalpha() and q[:2].isalpha():
        pair = frozenset((q[:2], t[:2]))
        if pair in LEGACY_STATE_PAIRS:
            prefix_cost, prefix_reasons = 0.1, [f"legacy state code {q[:2]}->{t[:2]}, cost 0.1"]
        elif pair in LOOKALIKE_STATE_PAIRS:
            prefix_cost, prefix_reasons = 0.5, [f"look-alike state code {q[:2]}->{t[:2]}, cost 0.5"]
        if prefix_reasons:
            q, t, slots = q[2:], t[2:], slots[2:]
    cost, reasons = _dp(q, t, slots, slot_aware)
    return round(cost + prefix_cost, 6), prefix_reasons + reasons
