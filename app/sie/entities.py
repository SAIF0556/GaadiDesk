"""EXTRACTED state. Regex is the authority for plates, DP ids and error codes (see app/matching/plate_regex.py);
fastino/gliner2-large-v1 adds error messages, screen names and ID spans written in odd forms.
Only spans that occur verbatim in their block are kept (cookbook rule)."""

from __future__ import annotations

import re

from sie_sdk.types import Item

from app.contracts.schemas import ExtractedEntity, Span, TextBlock
from app.matching.plate_regex import STATE, canonicalise, find_dp_ids, find_error_codes, find_plates, parse_plate
from app.sie.client import SIEUnavailable

GLINER2 = "fastino/gliner2-large-v1"
LABELS = ["vehicle registration number", "driver partner id", "error message", "error code", "portal screen"]
THRESHOLD = 0.40
LABEL_MAP = {"vehicle registration number": "vehicle_reg", "driver partner id": "driver_partner_id",
             "error message": "error_message", "error code": "error_code", "portal screen": "portal_screen"}

# Plate-shaped but not a valid plate, e.g. an OCR slip such as "MH04GH88I2": state code + 6-9 more characters
# (of which at least three real digits). The matcher decides what it is; we only surface the candidate.
_DIGIT_LOOKALIKE = set("OQDILZSB")  # letters OCR/typing swap for digits in the RTO slot
_LOOSE = re.compile(rf"(?<![A-Za-z0-9])({STATE}(?:[\s\-\.]?[A-Za-z0-9]){{6,9}})(?![A-Za-z0-9])", re.IGNORECASE)


def _span(block: TextBlock, raw: str, start: int | None = None) -> Span | None:
    i = block.text.find(raw, start or 0)
    if i < 0:
        i = block.text.find(raw)
    return Span(block_id=block.block_id, start=i, end=i + len(raw), text=raw) if i >= 0 else None


def _loose_plates(block: TextBlock, known: set[str]) -> list[ExtractedEntity]:
    out = []
    for m in _LOOSE.finditer(block.text):
        raw = m.group(1)
        canon = re.sub(r"[\s\-\.]", "", raw).upper()
        if canon in known or parse_plate(canon) or not (8 <= len(canon) <= 11):
            continue
        if sum(ch.isdigit() for ch in canon[2:]) < 3 or not any(ch.isalpha() for ch in canon[2:]):
            continue
        if not all(ch.isdigit() or ch in _DIGIT_LOOKALIKE for ch in canon[2:4]):  # RTO slot: "ASN-423 aa" is not a plate
            continue
        known.add(canon)
        out.append(ExtractedEntity(label="vehicle_reg", raw=raw, normalised=canon, score=0.6, source="regex",
                                   origin_format=block.source, span=_span(block, raw, m.start(1))))
    return out


def regex_entities(blocks: list[TextBlock]) -> list[ExtractedEntity]:
    out: list[ExtractedEntity] = []
    seen: set[tuple[str, str]] = set()
    for b in blocks:
        known_plates: set[str] = set()
        for raw, canon in find_plates(b.text):
            known_plates.add(canon)
            if ("vehicle_reg", canon) not in seen:
                seen.add(("vehicle_reg", canon))
                out.append(ExtractedEntity(label="vehicle_reg", raw=raw, normalised=canon, score=1.0, source="regex",
                                           origin_format=b.source, span=_span(b, raw)))
        for e in _loose_plates(b, known_plates):
            if ("vehicle_reg", e.normalised) not in seen:
                seen.add(("vehicle_reg", e.normalised))
                out.append(e)
        for raw, canon in find_dp_ids(b.text):
            if ("driver_partner_id", canon) not in seen:
                seen.add(("driver_partner_id", canon))
                out.append(ExtractedEntity(label="driver_partner_id", raw=raw, normalised=canon, score=1.0, source="regex",
                                           origin_format=b.source, span=_span(b, raw)))
        for raw, canon in find_error_codes(b.text):
            if ("error_code", canon) not in seen:
                seen.add(("error_code", canon))
                out.append(ExtractedEntity(label="error_code", raw=raw, normalised=canon, score=1.0, source="regex",
                                           origin_format=b.source, span=_span(b, raw)))
    return out


def extract_entities(sie, blocks: list[TextBlock], *, trace_id: str) -> tuple[list[ExtractedEntity], list[str]]:
    """Returns (entities, degraded step names)."""
    entities = regex_entities(blocks)
    degraded: list[str] = []
    todo = [b for b in blocks if b.text.strip()]
    if not todo:
        return entities, degraded
    try:
        result = sie.extract(GLINER2, [Item(id=f"{trace_id}#{i}", text=b.text) for i, b in enumerate(todo)],
                             step="sie.extract", trace_id=trace_id, labels=LABELS, options={"threshold": THRESHOLD},
                             empty_ok_on_500=True)
    except SIEUnavailable:
        return entities, ["sie.extract"]
    if result is None:  # HTTP 500 "conserved billing settlement" == nothing found
        return entities, degraded
    rows = result if isinstance(result, list) else [result]
    seen = {(e.label, e.normalised or e.raw) for e in entities}
    for block, row in zip(todo, rows):
        for ent in (row or {}).get("entities") or []:
            label = LABEL_MAP.get(ent.get("label", ""))
            raw = str(ent.get("text", "")).strip()
            score = float(ent.get("score", 0))
            if not label or not raw or score < THRESHOLD or raw not in block.text:  # verbatim rule
                continue
            if label == "vehicle_reg":
                norm = canonicalise(raw)
                # the model also returns chassis numbers and words ("driver", "RC"): a plate starts with a state code
                if not (6 <= len(norm) <= 11 and re.match(rf"^(?:{STATE}|\d{{2}}BH|T\d{{4}})", norm, re.IGNORECASE)):
                    continue
            elif label == "driver_name" and (len(raw) < 3 or (raw.islower() and " " not in raw)):
                continue  # "driver", "ke" ... a name has a capital or at least two words
            elif label == "driver_partner_id":
                digits = re.sub(r"\D", "", raw)
                if len(digits) < 5:  # "driver", "DP409": a partner id is DP + 5 digits
                    continue
                norm = f"DP{digits}"
            elif label == "error_code":
                norm = raw.upper()
                if parse_plate(norm) or find_dp_ids(norm):  # the model sometimes labels an ID as an error code
                    continue
            else:
                norm = None
            key = (label, norm or raw)
            if key in seen:
                continue
            seen.add(key)
            entities.append(ExtractedEntity(label=label, raw=raw, normalised=norm, score=round(score, 3), source="sie.gliner2",
                                            origin_format=block.source, span=_span(block, raw, ent.get("start"))))
    return entities, degraded
