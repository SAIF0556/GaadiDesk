"""Hybrid SOP search: bge-m3 dense cosine + 0.3 x sparse dot, then Qwen3-Reranker-4B."""

from __future__ import annotations

import logging
from pathlib import Path

from app.contracts.schemas import SOPHit
from app.sie.client import SIEFatal, SIEUnavailable

from .chunker import Chunk, chunk_all
from .index import SopIndex, encode_texts, sparse_dot
from .loader import load_sops

log = logging.getLogger("gaadidesk.kb")
RERANK_MODEL = "Qwen/Qwen3-Reranker-4B"
SPARSE_WEIGHT = 0.3
CANDIDATES = 40
MIN_MODULE_CANDIDATES = 8
RERANK_INSTRUCTION = ("Given a field agent's question about the Fleet Portal (English, Hinglish or Hindi), "
                      "retrieve the SOP passage that answers it")


class KnowledgeBase:
    def __init__(self, sie, *, sops_dir: str, index_dir: str, thresholds: dict | None = None, rerank_instruction: str | None = None):
        self.sie = sie
        self.sops_dir, self.index_dir = sops_dir, index_dir
        self.t = thresholds or {}
        self.instruction = rerank_instruction
        self.chunks: list[Chunk] = []
        self.index: SopIndex | None = None
        self._by_id: dict[str, Chunk] = {}

    # ---- lifecycle ----
    def load(self, *, trace_id: str = "kb-load") -> dict:
        sops = load_sops(Path(self.sops_dir))
        self.chunks = chunk_all(sops)
        self._by_id = {c.chunk_id: c for c in self.chunks}
        self.index = SopIndex.build(self.sie, self.chunks, self.index_dir, trace_id=trace_id)
        return {"chunks": len(self.chunks), "encoded": self.index.encoded, "cached": self.index.cached}

    reindex = load

    # ---- search ----
    def search(self, query: str, k: int = 3, module: str | None = None, rerank: bool = True, *, trace_id: str,
               arm: str = "full") -> list[SOPHit]:
        return self.search_ex(query, k, module, rerank, trace_id=trace_id, arm=arm)[0]

    def search_ex(self, query: str, k: int = 3, module: str | None = None, rerank: bool = True, *, trace_id: str,
                  arm: str = "full") -> tuple[list[SOPHit], bool]:
        """Returns (hits, degraded). degraded=True when the reranker failed and dense order was used."""
        if self.index is None:
            self.load(trace_id=trace_id)
        assert self.index is not None
        (qd, qs), = encode_texts(self.sie, [query], trace_id=trace_id)
        scored = []
        for i, c in enumerate(self.chunks):
            dense = float(self.index.dense[i] @ qd)
            sparse = sparse_dot(qs, self.index.sparse[i])
            scored.append((dense + SPARSE_WEIGHT * sparse, dense, sparse, i))
        pool = scored
        if module and module not in ("any", "all"):
            filt = [s for s in scored if self.chunks[s[3]].module in (module, "all")]
            if len(filt) >= MIN_MODULE_CANDIDATES:
                pool = filt
        pool = sorted(pool, key=lambda s: -s[0])[:CANDIDATES]
        reranks: dict[str, float] = {}
        degraded = False
        if rerank and arm != "no_rerank":
            from sie_sdk.types import Item

            kw = {"instruction": self.instruction} if self.instruction else {}
            try:
                res = self.sie.score(RERANK_MODEL, Item(id="q", text=query),
                                     [Item(id=self.chunks[s[3]].chunk_id, text=self.chunks[s[3]].text) for s in pool],
                                     step="sie.score", trace_id=trace_id, **kw)
                rows = res.get("scores", []) if isinstance(res, dict) else []
                for pos, row in enumerate(rows):
                    iid = row.get("item_id")
                    cid = iid if iid in self._by_id else (self.chunks[pool[int(str(iid).split("-")[-1])][3]].chunk_id
                                                          if str(iid).startswith("item-") else None)
                    if cid:
                        reranks[cid] = float(row["score"])
                if not reranks:
                    degraded = True
            except (SIEUnavailable, SIEFatal) as exc:
                log.warning("reranker unavailable (%s); dense order", exc)
                degraded = True
        elif rerank and arm == "no_rerank":
            pass  # ablation arm: deliberately skipped, not "degraded"
        if reranks:
            pool = sorted(pool, key=lambda s: -reranks.get(self.chunks[s[3]].chunk_id, -1.0))
        hits = []
        for rank, (_, dense, sparse, i) in enumerate(pool[:k]):
            c = self.chunks[i]
            hits.append(SOPHit(chunk_id=c.chunk_id, sop_id=c.sop_id, title=c.title, section=c.section,
                               dense=round(dense, 4), sparse=round(sparse, 4), rerank=reranks.get(c.chunk_id),
                               rank=rank, text=c.text))
        return hits, degraded

    # ---- decisions ----
    def answerable(self, hits: list[SOPHit]) -> bool:
        """Top rerank score >= tau_sop AND top - third >= delta_sop. Without rerank scores (degraded or the
        no_rerank arm) fall back to dense similarity with a stricter bar (tau_dense)."""
        if not hits:
            return False
        delta = float(self.t.get("delta_sop", 0.0))
        third = hits[2] if len(hits) > 2 else None
        if hits[0].rerank is not None:
            tau = float(self.t.get("tau_sop", 0.5))
            gap = hits[0].rerank - (third.rerank if third and third.rerank is not None else 0.0)
            return hits[0].rerank >= tau and gap >= delta
        tau_d = float(self.t.get("tau_dense", 0.60))
        gap = hits[0].dense - (third.dense if third else 0.0)
        return hits[0].dense >= tau_d and gap >= delta

    def get_chunk(self, chunk_id: str) -> SOPHit | None:
        c = self._by_id.get(chunk_id)
        if c is None:
            return None
        return SOPHit(chunk_id=c.chunk_id, sop_id=c.sop_id, title=c.title, section=c.section, dense=0.0, sparse=0.0,
                      rerank=None, rank=0, text=c.text)
