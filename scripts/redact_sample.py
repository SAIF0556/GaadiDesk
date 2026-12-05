"""Mask PII in a scenario file before it is committed (DPDP, spec section 10.6) and fail if any is left.

Usage: uv run python scripts/redact_sample.py samples/real.json [--check-only]
Masks `text` and `caption` fields (and any string value) of every message. Persona phones in the fake
range 9198000000xx are allowed. Plates and driver-partner ids are kept (operational keys).
Exit code 1 when unmasked PII remains after masking, or in --check-only mode when any is found.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

AADHAAR = re.compile(r"(?<!\d)[2-9]\d{3}\s?\d{4}\s?\d{4}(?!\d)")
PAN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
DL = re.compile(r"\b[A-Z]{2}[-\s]?\d{2}\s?(?:19|20)\d{2}\d{7}\b")
MOBILE = re.compile(r"(?<!\d)(?:\+?91[\-\s]?|0)?[6-9]\d{9}(?!\d)")
IFSC = re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b")
BANK = re.compile(r"(?i)((?:a/c|acc(?:oun)?t)\D{0,12})(\d{9,18})")
FAKE_PHONE = re.compile(r"^(?:\+?91)?9800000\d{3}$")  # the fake personas

_D = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5], [2, 3, 4, 0, 1, 7, 8, 9, 5, 6], [3, 4, 0, 1, 2, 8, 9, 5, 6, 7],
      [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1], [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3],
      [8, 7, 6, 5, 9, 3, 2, 1, 0, 4], [9, 8, 7, 6, 5, 4, 3, 2, 1, 0]]
_P = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4], [5, 8, 0, 3, 7, 9, 6, 1, 4, 2], [8, 9, 1, 6, 0, 4, 3, 5, 2, 7],
      [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1], [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8]]


def verhoeff_ok(number: str) -> bool:
    c = 0
    for i, ch in enumerate(reversed(number)):
        c = _D[c][_P[i % 8][int(ch)]]
    return c == 0


def _aadhaar(m: re.Match) -> str:
    digits = re.sub(r"\s", "", m.group(0))
    if FAKE_PHONE.match(digits):
        return m.group(0)
    return f"XXXX XXXX {digits[-4:]}" if verhoeff_ok(digits) else m.group(0)


def _mobile(m: re.Match) -> str:
    d = re.sub(r"\D", "", m.group(0))[-10:]
    return f"+91 {d[:2]}XXXXXX{d[-2:]}"


def mask(text: str) -> str:
    text = AADHAAR.sub(_aadhaar, text)
    text = DL.sub(lambda m: re.sub(r"\s", "", m.group(0))[:4] + "XXXXXXXXXXX", text)
    text = PAN.sub(lambda m: m.group(0)[:2] + "XXX" + m.group(0)[5:9] + "X", text)
    text = BANK.sub(lambda m: m.group(1) + "X" * (len(m.group(2)) - 4) + m.group(2)[-4:], text)
    text = IFSC.sub(lambda m: m.group(0)[:4] + "0XXXXXX", text)
    text = MOBILE.sub(lambda m: m.group(0) if FAKE_PHONE.match(re.sub(r"[\s\-]", "", m.group(0))) else _mobile(m), text)
    return text


def find_pii(text: str) -> list[tuple[str, str]]:
    """Unmasked PII left in the text: [(kind, value)]. Already-masked forms (containing XX) do not count."""
    out = []
    for m in AADHAAR.finditer(text):
        digits = re.sub(r"\s", "", m.group(0))
        if verhoeff_ok(digits) and not FAKE_PHONE.match(digits):
            out.append(("aadhaar", m.group(0)))
    for kind, rx in (("pan", PAN), ("dl", DL), ("ifsc", IFSC)):
        out += [(kind, m.group(0)) for m in rx.finditer(text) if "XX" not in m.group(0)]
    out += [("bank", m.group(2)) for m in BANK.finditer(text) if "X" not in m.group(2)]
    out += [("mobile", m.group(0)) for m in MOBILE.finditer(text)
            if "XX" not in m.group(0) and not FAKE_PHONE.match(re.sub(r"[\s\-]", "", m.group(0)))]
    return out


def _walk(obj, fn):
    if isinstance(obj, str):
        return fn(obj)
    if isinstance(obj, list):
        return [_walk(x, fn) for x in obj]
    if isinstance(obj, dict):
        return {k: _walk(v, fn) for k, v in obj.items()}
    return obj


def redact_file(path: Path, check_only: bool = False) -> list[tuple[str, str]]:
    data = json.loads(path.read_text())
    if not check_only:
        data = _walk(data, mask)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    left: list[tuple[str, str]] = []
    _walk(data, lambda s: left.extend(find_pii(s)) or s)
    return left


def main(argv: list[str]) -> int:
    paths = [a for a in argv if not a.startswith("--")]
    if not paths:
        print(__doc__)
        return 2
    code = 0
    for p in paths:
        left = redact_file(Path(p), check_only="--check-only" in argv)
        if left:
            print(f"FAIL {p}: unmasked PII left: {left}")
            code = 1
        else:
            print(f"OK   {p}: no unmasked PII")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
