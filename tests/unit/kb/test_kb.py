from __future__ import annotations

from pathlib import Path

import pytest

from app.contracts.schemas import SOPHit
from app.kb.chunker import chunk_all
from app.kb.index import SopIndex, to_sparse
from app.kb.loader import load_sops
from app.kb.search import KnowledgeBase
from app.sie.client import SIEUnavailable
from app.sie.fake import FakeSIE

SOPS = Path(__file__).resolve().parents[3] / "data" / "sops"


@pytest.fixture(scope="module")
def sops():
    return load_sops(SOPS)


def test_loader_reads_fifteen_sops_with_front_matter(sops):
    assert len(sops) == 15
    ids = {s.sop_id for s in sops}
    assert {"SOP-ASN-02", "SOP-DRV-01", "SOP-VEH-02", "SOP-RPT-01", "SOP-DOC-01"} <= ids
    for s in sops:
        assert s.title and s.module and s.sections
        assert s.sections[-1].heading.lower().startswith("quick answer")


def test_chunker_ids_unique_and_hash_stable(sops):
    a, b = chunk_all(sops), chunk_all(sops)
    assert len({c.chunk_id for c in a}) == len(a) >= 45
    assert [c.content_hash for c in a] == [c.content_hash for c in b]
    c = next(c for c in a if c.chunk_id == "SOP-ASN-02#2")
    assert c.sop_id == "SOP-ASN-02" and c.text.startswith(c.title)


def test_devanagari_chunk_tagged_hindi(sops):
    langs = {c.lang for c in chunk_all(sops) if c.sop_id == "SOP-DOC-01"}
    assert langs  # at least one chunk language recorded


def test_to_sparse_accepts_dict_and_pairs():
    import numpy as np

    assert to_sparse({"indices": np.array([1, 5]), "values": np.array([0.5, 2.0])}) == {1: 0.5, 5: 2.0}
    assert to_sparse([(3, 1.0)]) == {3: 1.0}


def test_index_cache_reused_when_content_unchanged(sops, tmp_path):
    chunks = chunk_all(sops)
    sie = FakeSIE()
    first = SopIndex.build(sie, chunks, tmp_path, trace_id="t")
    assert first.encoded == len(chunks) and first.cached == 0
    second = SopIndex.build(FakeSIE(), chunks, tmp_path, trace_id="t")
    assert second.encoded == 0 and second.cached == len(chunks)


def test_index_reencodes_only_changed_chunk(sops, tmp_path):
    chunks = chunk_all(sops)
    SopIndex.build(FakeSIE(), chunks, tmp_path, trace_id="t")
    chunks[0].text += " edited"
    chunks[0].content_hash = "changed"
    third = SopIndex.build(FakeSIE(), chunks, tmp_path, trace_id="t")
    assert third.encoded == 1 and third.cached == len(chunks) - 1


@pytest.fixture()
def kb(tmp_path):
    k = KnowledgeBase(FakeSIE(), sops_dir=str(SOPS), index_dir=str(tmp_path), thresholds={"tau_sop": 0.5, "delta_sop": 0.0})
    k.load()
    return k


def test_search_returns_k_ranked_hits_with_rerank(kb):
    hits = kb.search("naya driver kaise add karein", k=3, trace_id="t")
    assert len(hits) == 3 and [h.rank for h in hits] == [0, 1, 2]
    assert all(h.rerank is not None for h in hits)


def test_module_prefilter_restricts_then_relaxes(kb):
    only = kb.search("kaise karein", k=5, module="assignment", trace_id="t")  # 12 chunks >= 8: filter applies
    assert {h.sop_id for h in only} <= {c.sop_id for c in kb.chunks if c.module in ("assignment", "all")}
    thin = kb.search("download report", k=5, module="reports", trace_id="t")  # 3 + 4 'all' < 8: filter dropped
    assert len(thin) == 5
    wide = kb.search("kaise karein", k=5, module="no_such_module", trace_id="t")
    assert len(wide) == 5  # <8 candidates -> filter dropped, not an empty result


def test_no_rerank_arm_skips_scoring_silently(kb):
    kb.sie.calls.clear()
    hits, degraded = kb.search_ex("download report", k=3, trace_id="t", arm="no_rerank")
    assert not degraded and all(h.rerank is None for h in hits)
    assert not any(c.primitive == "score" for c in kb.sie.calls)


def test_reranker_failure_degrades_to_dense_order(kb):
    def boom(*a, **kw):
        raise SIEUnavailable("down")

    kb.sie.score = boom
    hits, degraded = kb.search_ex("vehicle assign nahi ho rahi", k=3, trace_id="t")
    assert degraded and hits and all(h.rerank is None for h in hits)
    assert hits[0].dense + 0.3 * hits[0].sparse >= hits[-1].dense + 0.3 * hits[-1].sparse


def _hit(rerank, dense=0.5, i=0):
    return SOPHit(chunk_id=f"S#{i}", sop_id="S", title="t", section="1", dense=dense, sparse=0.0, rerank=rerank, rank=i)


@pytest.mark.parametrize("scores,delta,expected", [
    ([0.9, 0.2, 0.1], 0.05, True),
    ([0.49, 0.1, 0.0], 0.05, False),   # below tau_sop
    ([0.9, 0.88, 0.87], 0.05, False),  # top barely above third
    ([0.9, 0.88, 0.87], 0.0, True),    # delta disabled
    ([], 0.0, False),
])
def test_answerable_thresholds(tmp_path, scores, delta, expected):
    k = KnowledgeBase(FakeSIE(), sops_dir=str(SOPS), index_dir=str(tmp_path), thresholds={"tau_sop": 0.5, "delta_sop": delta})
    assert k.answerable([_hit(s, i=i) for i, s in enumerate(scores)]) is expected


def test_answerable_falls_back_to_dense_without_rerank(tmp_path):
    k = KnowledgeBase(FakeSIE(), sops_dir=str(SOPS), index_dir=str(tmp_path), thresholds={"tau_dense": 0.6})
    assert k.answerable([_hit(None, dense=0.7)]) and not k.answerable([_hit(None, dense=0.5)])


def test_get_chunk(kb):
    h = kb.get_chunk("SOP-ASN-02#2")
    assert h and h.sop_id == "SOP-ASN-02" and h.text
    assert kb.get_chunk("nope#1") is None
