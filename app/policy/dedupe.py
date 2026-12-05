"""Ticket de-duplication key and similarity helper."""

from __future__ import annotations

import math
import re


def dedupe_key(module: str, entity: str, error_code: str | None) -> str:
    """module:ENTITY:CODE, canonical (entity = canonical plate or DP id, '-' when unknown)."""
    ent = re.sub(r"[\s\-\.]", "", entity or "").upper() or "-"
    code = (error_code or "-").strip().upper() or "-"
    return f"{(module or 'other').strip().lower()}:{ent}:{code}"


def cosine(a, b) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0
