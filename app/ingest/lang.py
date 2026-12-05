"""Deterministic language/script detection: en | hi-Latn | hi-Deva | mixed | other.

Generic language-ID handles short romanised Hindi badly, so we use the Devanagari letter ratio plus a Hinglish
lexicon (config/languages.yaml). Words that are also common English words are not counted as Hinglish evidence.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import yaml

from app.contracts.schemas import Lang
from app.settings import get_settings

# Hinglish lexicon entries that are also ordinary English words: they never count as evidence on their own.
AMBIGUOUS = {"the", "do", "me", "de", "par", "driver", "upload", "sir", "madam", "kar", "aa", "to", "so", "main"}
_WORD = re.compile(r"[A-Za-z]+")


@lru_cache
def _cfg() -> dict:
    return yaml.safe_load((Path(get_settings().config_dir) / "languages.yaml").read_text())


@lru_cache
def _lexicon() -> frozenset[str]:
    return frozenset(w.lower() for w in _cfg()["hinglish_lexicon"]) - AMBIGUOUS


def _letters(text: str) -> tuple[int, int]:
    deva = latin = 0
    for ch in text:
        if "ऀ" <= ch <= "ॿ":
            if ch.isalpha() or "ा" <= ch <= "्":  # letters and vowel signs
                deva += 1
        elif ch.isascii() and ch.isalpha():
            latin += 1
    return deva, latin


def devanagari_ratio(text: str) -> float:
    """Share of Devanagari among Devanagari + Latin letters."""
    deva, latin = _letters(text or "")
    total = deva + latin
    return deva / total if total else 0.0


def hinglish_hits(text: str) -> tuple[int, int]:
    """(lexicon hits, Latin word count). Plate-like tokens (digits inside) are not words."""
    words = [w.lower() for w in _WORD.findall(text or "")]
    return sum(1 for w in words if w in _lexicon()), len(words)


def detect_language(text: str) -> Lang:
    cfg = _cfg()
    text = text or ""
    deva, latin = _letters(text)
    if deva + latin == 0:
        return Lang.other
    ratio = deva / (deva + latin)
    if ratio >= cfg["devanagari_ratio_hi_deva"]:
        return Lang.hi_deva
    hits, words = hinglish_hits(text)
    if hits >= 2 or (words and hits / words >= cfg["hinglish_ratio"]):
        return Lang.mixed if ratio >= 0.10 else Lang.hi_latn
    if ratio >= 0.10:
        return Lang.mixed
    return Lang.en
