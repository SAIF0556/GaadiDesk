"""Indian plate grammar and free-text finders (lead-owned, frozen). Rules per Wikipedia "Vehicle registration
plates of India": standard = 2-letter state + 1-2 digit RTO + 0-3 series letters (never I or O) + 1-4 digits;
BH series `YY BH #### XX`; temporary `T MMYY SS #### X(X)`; retired codes UA/OR/DN/TS still appear."""

from __future__ import annotations

import re

STATE = r"(?:AN|AP|AR|AS|BR|CG|CH|DD|DL|GA|GJ|HP|HR|JH|JK|KA|KL|LA|LD|MH|ML|MN|MP|MZ|NL|OD|PB|PY|RJ|SK|TG|TN|TR|UK|UP|WB|UA|OR|DN|TS)"
SER = r"[A-HJ-NP-Z]"  # A-Z minus I and O
STD = rf"(?P<state>{STATE})(?P<rto>\d{{1,2}})(?P<series>{SER}{{0,3}})(?P<num>\d{{1,4}})"
BH = rf"(?P<yy>\d{{2}})BH(?P<bhnum>\d{{4}})(?P<bhser>{SER}{{1,2}})"
TEMP = rf"T(?P<mm>0[1-9]|1[0-2])(?P<tyy>\d{{2}})(?P<tstate>{STATE})(?P<tnum>\d{{4}})(?P<tser>{SER}{{1,2}})"
PLATE = re.compile(rf"^(?:{BH}|{TEMP}|{STD})$")
SEP = re.compile(r"[\s\-\.\/_]")

# Free-text finder: allows separators between groups ("MH 01 EW 6115", "mh-01-ew-6115"). Case-insensitive.
_SEPCLASS = r"[\s\-\.]?"
_FIND = re.compile(
    rf"(?<![A-Za-z0-9])(?:"
    rf"\d{{2}}{_SEPCLASS}BH{_SEPCLASS}\d{{4}}{_SEPCLASS}[A-HJ-NPa-hj-np-z]{{1,2}}"
    rf"|{STATE}{_SEPCLASS}\d{{1,2}}{_SEPCLASS}[A-HJ-NPa-hj-np-z]{{0,3}}{_SEPCLASS}\d{{1,4}}"
    rf")(?![A-Za-z0-9])", re.IGNORECASE)
_DP = re.compile(r"(?<![A-Za-z0-9])(?:DP|DRV|D)[-\s]?(\d{4,8})(?![A-Za-z0-9])", re.IGNORECASE)
_ERR = re.compile(r"(?<![A-Za-z0-9])([A-Z]{3,4}-\d{3})(?![A-Za-z0-9])")


def canonicalise(raw: str) -> str:
    """Upper-case, no separators, RTO padded to 2 digits, number padded to 4 digits (MH01EW6115, 22BH1234AA).
    Returns the stripped upper-case string unchanged if it does not parse as a plate."""
    s = SEP.sub("", raw).upper()
    m = PLATE.match(s)
    if not m:
        return s
    g = m.groupdict()
    if g.get("state"):
        return f"{g['state']}{int(g['rto']):02d}{g['series']}{int(g['num']):04d}"
    return s


def parse_plate(raw: str) -> dict | None:
    """Components of a plate, or None. Keys: kind (std|bh|temp), state, rto(int), series, num(int)."""
    s = canonicalise(raw)
    m = PLATE.match(s)
    if not m:
        return None
    g = m.groupdict()
    if g.get("state"):
        return {"kind": "std", "state": g["state"], "rto": int(g["rto"]), "series": g["series"], "num": int(g["num"])}
    if g.get("bhnum"):
        return {"kind": "bh", "state": "BH", "rto": int(g["yy"]), "series": g["bhser"], "num": int(g["bhnum"])}
    return {"kind": "temp", "state": g["tstate"], "rto": int(g["mm"]), "series": g["tser"], "num": int(g["tnum"])}


def find_plates(text: str) -> list[tuple[str, str]]:
    """[(raw_span, canonical)] for plate-shaped spans in free text. Only spans that parse as a valid plate."""
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for m in _FIND.finditer(text or ""):
        raw = m.group(0)
        canon = canonicalise(raw)
        if parse_plate(canon) and canon not in seen:
            seen.add(canon)
            out.append((raw, canon))
    return out


def find_dp_ids(text: str) -> list[tuple[str, str]]:
    """[(raw_span, 'DP<digits>')]. Default pattern DP + 4-8 digits (read the real one from the portal)."""
    out, seen = [], set()
    for m in _DP.finditer(text or ""):
        canon = f"DP{m.group(1)}"
        if canon not in seen:
            seen.add(canon)
            out.append((m.group(0), canon))
    return out


def find_error_codes(text: str) -> list[tuple[str, str]]:
    out, seen = [], set()
    for m in _ERR.finditer(text or ""):
        if m.group(1) not in seen:
            seen.add(m.group(1))
            out.append((m.group(0), m.group(1)))
    return out
