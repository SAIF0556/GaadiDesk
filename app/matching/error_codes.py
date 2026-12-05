"""Error-code matcher: exact [A-Z]{3,4}-\\d{3} first; otherwise bge-m3 + reranker over the catalogue titles, with abstention
(a messy OCR read like "Vehical alredy maped" still maps to ASN-409, junk maps to nothing)."""

from __future__ import annotations

from app.contracts.schemas import ErrorCodeRec
from app.matching.drivers import EMBED_MODEL, RERANK_MODEL, _cos
from app.matching.plate_regex import find_error_codes

DEFAULTS = {"error_rerank_accept": 0.50, "error_dense_accept": 0.60, "error_close": 0.10, "error_shortlist": 5}


class ErrorCodeMatcher:
    def __init__(self, catalogue: list[ErrorCodeRec], thresholds: dict | None = None):
        self.th = {**DEFAULTS, **(thresholds or {})}
        self.catalogue = list(catalogue)
        self.by_code = {c.code: c for c in self.catalogue}
        self._title_vecs: list[list[float]] | None = None

    @staticmethod
    def _row(rec: ErrorCodeRec, source: str, score: float) -> dict:
        return {"code": rec.code, "title": rec.title, "kind_hint": rec.kind_hint, "sop": rec.sop, "module": rec.module,
                "source": source, "score": round(score, 4)}

    def match(self, sie, text: str, *, trace_id: str, arm: str = "full") -> list[dict]:
        exact = [self._row(self.by_code[c], "exact", 1.0) for _, c in find_error_codes(text) if c in self.by_code]
        if exact:
            return exact
        text = " ".join((text or "").split())[:300]
        if len(text) < 4 or not self.catalogue:
            return []
        titles = [c.title for c in self.catalogue]
        if self._title_vecs is None:
            enc = sie.encode(EMBED_MODEL, [{"id": f"t{i}", "text": t} for i, t in enumerate(titles)], output_types=["dense"],
                             step="sie.encode", trace_id=trace_id)
            self._title_vecs = [e["dense"] for e in enc]
        qv = sie.encode(EMBED_MODEL, [{"id": "q", "text": text}], output_types=["dense"], step="sie.encode", trace_id=trace_id)[0]["dense"]
        dense = sorted(((_cos(qv, v), i) for i, v in enumerate(self._title_vecs)), reverse=True)
        short = [i for _, i in dense[: int(self.th["error_shortlist"])]]
        dense_by = {i: s for s, i in dense}
        if arm == "no_rerank":
            scored = [(dense_by[i], i) for i in short]
            accept = self.th["error_dense_accept"]
        else:
            rr = sie.score(RERANK_MODEL, {"text": text}, [{"id": f"t{i}", "text": titles[i]} for i in short],
                           step="sie.score", trace_id=trace_id)
            by_id = {s["item_id"]: float(s["score"]) for s in rr["scores"]}
            scored = [(by_id.get(f"t{i}", 0.0), i) for i in short]
            accept = self.th["error_rerank_accept"]
        scored.sort(reverse=True)
        if not scored or scored[0][0] < accept:
            return []
        top = scored[0][0]
        return [self._row(self.catalogue[i], "semantic", s) for s, i in scored[:3]
                if s >= accept and top - s <= self.th["error_close"]]
