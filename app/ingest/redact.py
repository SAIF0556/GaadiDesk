"""PII masking (DPDP): Aadhaar (Verhoeff checked), PAN, driving licence, mobile, bank account, IFSC.
Plates and driver-partner ids are operational keys and are NOT masked. Deterministic regexes are the primary
mechanism; `model_pii_spans` optionally asks superlinked/pii-redact and never blocks the pipeline."""

from __future__ import annotations

import re

# ---- Verhoeff checksum (Aadhaar) -------------------------------------------------------------------
_D = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5], [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
      [3, 4, 0, 1, 2, 8, 9, 5, 6, 7], [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
      [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3], [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
      [9, 8, 7, 6, 5, 4, 3, 2, 1, 0]]
_P = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4], [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
      [8, 9, 1, 6, 0, 4, 3, 5, 2, 7], [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
      [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8]]


def verhoeff_valid(number: str) -> bool:
    c = 0
    for i, ch in enumerate(reversed(number)):
        c = _D[c][_P[i % 8][int(ch)]]
    return c == 0


# ---- patterns (priority order: earlier wins an overlap) --------------------------------------------
IFSC = re.compile(r"(?<![A-Za-z0-9])[A-Z]{4}0[A-Z0-9]{6}(?![A-Za-z0-9])")
PAN = re.compile(r"(?<![A-Za-z0-9])[A-Z]{5}\d{4}[A-Z](?![A-Za-z0-9])")
DL = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2}[-\s]?\d{2}\s?(?:19|20)\d{2}\d{7}(?!\d)")
AADHAAR = re.compile(r"(?<!\d)[2-9]\d{3}\s?\d{4}\s?\d{4}(?!\d)")
BANK = re.compile(r"(?i)(?:a/c|acc(?:ount)?(?:\s*(?:no|number|num))?\.?|khata|खाता)[^0-9]{0,20}(\d{9,18})(?!\d)")
AADHAAR_KW = re.compile(r"(?i)(?:aadhaa?r|adhar|uid|आधार)[^0-9]{0,20}([2-9]\d{3}\s?\d{4}\s?\d{4})(?!\d)")
# Not after our own id prefixes: hold ids 'act_' + 10 hex and media ids 'A-' + 10 hex are sometimes all digits.
MOBILE = re.compile(r"(?<![\d])(?<!act_)(?<!A-)(?:\+?91[\-\s]?|0)?[6-9]\d{9}(?!\d)")


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


def _mask_aadhaar(v: str) -> str:
    return "XXXX XXXX " + _digits(v)[-4:]


def _mask_pan(v: str) -> str:
    return f"{v[:2]}XXX{v[5:9]}X"


def _mask_dl(v: str) -> str:
    compact = re.sub(r"[-\s]", "", v)
    return f"{compact[:4]}XXXXXXX{compact[-4:]}"


def _mask_mobile(v: str) -> str:
    d = _digits(v)[-10:]
    return f"+91 {d[:2]}XXXXXX{d[-2:]}"


def _mask_bank(v: str) -> str:
    return "XXXX" + _digits(v)[-4:]


def _mask_ifsc(v: str) -> str:
    return "XXXXXXX" + v[-4:]


def _spans(text: str) -> list[tuple[int, int, str, str]]:
    """(start, end, kind, value), non-overlapping, in text order."""
    found: list[tuple[int, int, str, str]] = []

    def add(m: re.Match, kind: str, group: int = 0) -> None:
        s, e = m.span(group)
        if not any(s < fe and fs < e for fs, fe, _, _ in found):
            found.append((s, e, kind, m.group(group)))

    for m in IFSC.finditer(text):
        add(m, "ifsc")
    for m in PAN.finditer(text):
        add(m, "pan")
    for m in DL.finditer(text):
        add(m, "dl")
    for m in AADHAAR.finditer(text):
        if verhoeff_valid(_digits(m.group(0))):
            add(m, "aadhaar")
    for m in AADHAAR_KW.finditer(text):  # keyword next to a 12-digit number: mask even if the checksum fails
        add(m, "aadhaar", 1)
    for m in BANK.finditer(text):
        add(m, "bank", 1)
    for m in MOBILE.finditer(text):
        add(m, "mobile")
    return sorted(found)


_MASKERS = {"aadhaar": _mask_aadhaar, "pan": _mask_pan, "dl": _mask_dl, "mobile": _mask_mobile, "bank": _mask_bank,
            "ifsc": _mask_ifsc}


def find_pii(text: str) -> list[tuple[str, str]]:
    """[(kind, value)] for every PII span found."""
    return [(k, v) for _, _, k, v in _spans(text or "")]


def contains_pii(text: str) -> bool:
    return bool(_spans(text or ""))


def mask(text: str) -> str:
    """Replace every PII span with its masked form. Plates and DP ids are untouched."""
    text = text or ""
    out, pos = [], 0
    for s, e, kind, value in _spans(text):
        out.append(text[pos:s])
        out.append(_MASKERS[kind](value))
        pos = e
    out.append(text[pos:])
    return "".join(out)


def model_pii_spans(sie, text: str, *, trace_id: str) -> list[tuple[str, str]]:
    """Optional second opinion from superlinked/pii-redact. NEVER raises: returns [] on any failure.
    Not used to gate anything; callers may merge the result into masking if they want extra coverage."""
    try:
        from sie_sdk.types import Item

        r = sie.extract("superlinked/pii-redact", Item(id="pii", text=text), step="redact", trace_id=trace_id,
                        empty_ok_on_500=True)
        return [(e["label"], e["text"]) for e in (r or {}).get("entities", []) if e.get("score", 0) >= 0.7]
    except Exception:  # noqa: BLE001 - optional, must never block
        return []
