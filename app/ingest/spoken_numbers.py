"""Turn spelled-out IDs from voice notes into characters.

  "em ech zero one ee double-u six one one five" -> "MH01EW6115"
  "DL one C A B double two three four, assign page pe" -> "DL1CAB2234, assign page pe"

Words like "do", "one", "see" are ordinary words too, so a conversion only happens inside a *run* of at least four
consecutive spoken-ID tokens that contains at least two digits.
"""

from __future__ import annotations

import re

from app.matching.plate_regex import STATE, parse_plate

DIGITS = {
    "zero": "0", "shunya": "0", "sifar": "0", "shoonya": "0",
    "one": "1", "ek": "1", "two": "2", "do": "2", "three": "3", "teen": "3", "tin": "3", "four": "4",
    "chaar": "4", "char": "4", "five": "5", "paanch": "5", "panch": "5", "pach": "5", "six": "6", "chhe": "6",
    "chhah": "6", "chah": "6", "cheh": "6", "che": "6", "seven": "7", "saat": "7", "sat": "7", "eight": "8",
    "aath": "8", "ath": "8", "nine": "9", "nau": "9", "nao": "9",
    "शून्य": "0", "ज़ीरो": "0", "जीरो": "0", "एक": "1", "वन": "1", "दो": "2", "टू": "2", "तीन": "3", "थ्री": "3",
    "चार": "4", "फोर": "4", "पांच": "5", "पाँच": "5", "फाइव": "5", "छह": "6", "छः": "6", "छे": "6", "सिक्स": "6",
    "सात": "7", "सेवन": "7", "आठ": "8", "एट": "8", "नौ": "9", "नाइन": "9",
}

LETTERS = {
    "ay": "A", "ei": "A", "bee": "B", "bi": "B", "see": "C", "si": "C", "dee": "D", "di": "D", "ee": "E", "ef": "F",
    "eff": "F", "gee": "G", "ji": "G", "aitch": "H", "ech": "H", "ai": "I", "jay": "J", "je": "J", "kay": "K",
    "ke": "K", "el": "L", "em": "M", "en": "N", "oh": "O", "o": "O", "pee": "P", "pi": "P", "cue": "Q", "kyu": "Q",
    "queue": "Q", "ar": "R", "es": "S", "ess": "S", "tee": "T", "ti": "T", "you": "U", "yu": "U", "vee": "V",
    "vi": "V", "ex": "X", "eks": "X", "wai": "Y", "why": "Y", "zed": "Z", "zee": "Z", "jed": "Z",
    "ए": "A", "बी": "B", "सी": "C", "डी": "D", "ई": "E", "एफ": "F", "जी": "G", "एच": "H", "आई": "I", "जे": "J",
    "के": "K", "एल": "L", "एम": "M", "एन": "N", "ओ": "O", "पी": "P", "क्यू": "Q", "आर": "R", "एस": "S", "टी": "T",
    "यू": "U", "वी": "V", "डब्ल्यू": "W", "डब्लू": "W", "एक्स": "X", "वाई": "Y", "ज़ेड": "Z", "जेड": "Z",
}
MULTIPLIERS = {"double": 2, "dabal": 2, "dubal": 2, "डबल": 2, "triple": 3, "tripal": 3, "ट्रिपल": 3}

_TOKEN = re.compile(r"[A-Za-z0-9ऀ-ॿ]+")
_GAP = re.compile(r"^[\s,.\-]*$")
_DOUBLE_U = re.compile(r"(?i)\bdouble[\s\-]?(?:u|you)\b")
STATE_MARK = "\0"  # marks a 2-letter state code, only legal as the first unit of a run


def _convert(tok: str) -> tuple[str, bool] | None:
    """Token -> (characters, is_digit) or None when it is not part of a spoken ID."""
    low = tok.lower()
    if low in DIGITS or tok in DIGITS:
        return DIGITS.get(low) or DIGITS[tok], True
    if low in LETTERS or tok in LETTERS:
        return LETTERS.get(low) or LETTERS[tok], False
    if tok.isdigit() and len(tok) <= 4:
        return tok, True
    if len(tok) == 1 and tok.isalpha():
        return tok.upper(), False
    return None


def _words_to_chars(text: str) -> str:
    if not text:
        return text
    text = _DOUBLE_U.sub("W", text)
    toks = [(m.group(0), m.start(), m.end()) for m in _TOKEN.finditer(text)]
    units: list[tuple[str, bool, int, int] | None] = []  # (chars, is_digit, start, end)
    i = 0
    while i < len(toks):
        tok, s, e = toks[i]
        low = tok.lower()
        if (low in MULTIPLIERS or tok in MULTIPLIERS) and i + 1 < len(toks):
            nxt = _convert(toks[i + 1][0])
            if nxt and len(nxt[0]) == 1:
                n = MULTIPLIERS.get(low) or MULTIPLIERS[tok]
                units.append((nxt[0] * n, nxt[1], s, toks[i + 1][2]))
                i += 2
                continue
        conv = _convert(tok)
        if conv:
            units.append((conv[0], conv[1], s, e))
        elif len(tok) == 2 and tok.isalpha() and tok.isascii() and tok.isupper():
            units.append((tok + STATE_MARK, False, s, e))
        else:
            units.append(None)
        i += 1
    out, pos, k = [], 0, 0
    while k < len(units):
        if units[k] is None:
            k += 1
            continue
        j = k
        while j + 1 < len(units) and units[j + 1] is not None and _GAP.match(text[units[j][3]:units[j + 1][2]]):
            j += 1
        run = units[k:j + 1]
        ok = all(not (u[0].endswith(STATE_MARK) and idx != 0) for idx, u in enumerate(run))
        if ok and len(run) >= 4 and sum(len(u[0]) for u in run if u[1]) >= 2:
            out.append(text[pos:run[0][2]])
            out.append("".join(u[0].replace(STATE_MARK, "") for u in run))
            pos = run[-1][3]
        k = j + 1
    out.append(text[pos:])
    return "".join(out)


# Whisper often writes a spelled plate as separated fragments: "DL-1-CAB-22-3-4" or "DL, 1, CAB, 22, 3, 4".
_FRAGMENTS = re.compile(rf"(?<![A-Za-z0-9])({STATE})((?:[\s,\-\.]+[A-Za-z0-9]{{1,4}}){{2,8}})(?![A-Za-z0-9])")
_FRAG_TOKEN = re.compile(r"[A-Za-z0-9]{1,4}")


def join_spelled_plates(text: str) -> str:
    """Join separated plate fragments into one plate when (and only when) the join is a valid plate.
    The state code must be upper-case ("AS", "OR", "TR" are ordinary words in lower case); the longest valid prefix of
    the fragments wins and the remaining words stay as they were."""
    def repl(m: re.Match) -> str:
        toks = _FRAG_TOKEN.findall(m.group(2))
        for n in range(len(toks), 1, -1):
            cand = (m.group(1) + "".join(toks[:n])).upper()
            if parse_plate(cand) and any(c.isdigit() for c in cand[2:]):
                # keep the text after the last consumed fragment
                ends = [t.end() for t in re.finditer(r"[\s,\-\.]+[A-Za-z0-9]{1,4}", m.group(2))]
                pos = ends[n - 1]
                return cand + m.group(2)[pos:]
        return m.group(0)
    for _ in range(4):  # a pass leaves the text after a joined plate unscanned; repeat for a second plate
        new = _FRAGMENTS.sub(repl, text)
        if new == text:
            break
        text = new
    return text


def normalise_spoken(text: str) -> str:
    """Spoken words -> characters, then fragment joining ("DL, 1, CAB, 22, 3, 4" -> "DL1CAB2234")."""
    return join_spelled_plates(_words_to_chars(text))
