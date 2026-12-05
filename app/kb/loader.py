"""Load SOP markdown files: YAML front matter + `##` sections."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

_FM = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.DOTALL)
_H2 = re.compile(r"^##\s+(.*?)\s*$", re.MULTILINE)
_NUM = re.compile(r"^\d+\.\s*")


@dataclass
class Section:
    index: int  # 1-based order of the `##` section inside the SOP
    heading: str  # heading text without the leading "N. "
    body: str


@dataclass
class SOP:
    sop_id: str
    title: str
    module: str
    version: int = 1
    owner_pod: str = ""
    path: str = ""
    sections: list[Section] = field(default_factory=list)


def parse_sop(text: str, path: str = "") -> SOP:
    m = _FM.match(text)
    meta = yaml.safe_load(m.group(1)) if m else {}
    rest = text[m.end():] if m else text
    heads = list(_H2.finditer(rest))
    sections = []
    for i, h in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(rest)
        sections.append(Section(index=i + 1, heading=_NUM.sub("", h.group(1)).strip(), body=rest[h.end():end].strip()))
    return SOP(sop_id=str(meta.get("sop_id") or Path(path).stem), title=str(meta.get("title") or ""),
               module=str(meta.get("module") or "all"), version=int(meta.get("version") or 1),
               owner_pod=str(meta.get("owner_pod") or ""), path=path, sections=sections)


def load_sops(sops_dir: str | Path) -> list[SOP]:
    return [parse_sop(p.read_text(encoding="utf-8"), str(p)) for p in sorted(Path(sops_dir).glob("SOP-*.md"))]
