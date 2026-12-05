"""One chunk per `##` section, prefixed with "{title} > {heading}". Chunk id = SOP-ASN-02#3."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from .loader import SOP


@dataclass
class Chunk:
    chunk_id: str
    sop_id: str
    title: str
    section: str  # the section index as a string ("3")
    heading: str
    module: str
    lang: str
    text: str  # prefixed text, what gets embedded and reranked
    content_hash: str


def _lang(heading: str, body: str) -> str:
    return "hinglish" if heading.lower().startswith("quick answer") else "en"


def chunk_sop(sop: SOP) -> list[Chunk]:
    out = []
    for s in sop.sections:
        text = f"{sop.title} > {s.heading}\n{s.body}"
        out.append(Chunk(chunk_id=f"{sop.sop_id}#{s.index}", sop_id=sop.sop_id, title=sop.title, section=str(s.index),
                         heading=s.heading, module=sop.module, lang=_lang(s.heading, s.body), text=text,
                         content_hash=hashlib.sha1(text.encode("utf-8")).hexdigest()))
    return out


def chunk_all(sops: list[SOP]) -> list[Chunk]:
    return [c for s in sops for c in chunk_sop(s)]
