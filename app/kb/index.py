"""bge-m3 dense + sparse index over SOP chunks, cached on disk keyed by chunk content hash."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import numpy as np

from .chunker import Chunk

log = logging.getLogger("gaadidesk.kb")
EMBED_MODEL = "BAAI/bge-m3"
BATCH = 32
CACHE_NAME = "sop_index.npz"

Sparse = dict[int, float]


def to_sparse(raw: Any) -> Sparse:
    """Normalise SIE's sparse output to {token_id: weight}. Handles {'indices','values'}, a plain mapping,
    objects with .indices/.values and lists of (index, value) pairs."""
    if raw is None:
        return {}
    if isinstance(raw, dict):
        if "indices" in raw and "values" in raw:
            return {int(i): float(v) for i, v in zip(raw["indices"], raw["values"])}
        return {int(k): float(v) for k, v in raw.items()}
    if hasattr(raw, "indices") and hasattr(raw, "values"):
        return {int(i): float(v) for i, v in zip(raw.indices, raw.values)}
    try:
        return {int(i): float(v) for i, v in raw}
    except (TypeError, ValueError):
        return {}


def sparse_dot(a: Sparse, b: Sparse) -> float:
    if len(a) > len(b):
        a, b = b, a
    return float(sum(v * b.get(k, 0.0) for k, v in a.items()))


def unit(v) -> np.ndarray:
    a = np.asarray(v, dtype=np.float32)
    n = float(np.linalg.norm(a))
    return a / n if n else a


def encode_texts(sie, texts: list[str], *, trace_id: str, step: str = "sie.encode") -> list[tuple[np.ndarray, Sparse]]:
    from sie_sdk.types import Item

    out: list[tuple[np.ndarray, Sparse]] = []
    for i in range(0, len(texts), BATCH):
        batch = texts[i:i + BATCH]
        res = sie.encode(EMBED_MODEL, [Item(id=f"t{i + j}", text=t) for j, t in enumerate(batch)],
                         output_types=["dense", "sparse"], step=step, trace_id=trace_id)
        res = res if isinstance(res, list) else [res]
        for r in res:
            out.append((unit(r["dense"]), to_sparse(r.get("sparse"))))
    return out


class SopIndex:
    """Holds chunk matrices. `build` re-encodes only chunks whose content hash is not in the cache."""

    def __init__(self, chunks: list[Chunk], dense: np.ndarray, sparse: list[Sparse]):
        self.chunks, self.dense, self.sparse = chunks, dense, sparse
        self.encoded = 0  # how many chunks were freshly encoded by build()
        self.cached = 0

    @classmethod
    def build(cls, sie, chunks: list[Chunk], index_dir: str | Path, *, trace_id: str = "kb-index") -> SopIndex:
        cache_path = Path(index_dir) / CACHE_NAME
        cache: dict[str, tuple[np.ndarray, Sparse]] = {}
        if cache_path.exists():
            try:
                z = np.load(cache_path, allow_pickle=False)
                sp = json.loads(str(z["sparse_json"]))
                for h, d, s in zip(z["hashes"].tolist(), z["dense"], sp):
                    cache[h] = (d, {int(k): float(v) for k, v in s.items()})
            except Exception as exc:  # noqa: BLE001  corrupt cache: rebuild
                log.warning("SOP index cache unreadable (%s); rebuilding", exc)
                cache = {}
        missing = [c for c in chunks if c.content_hash not in cache]
        if missing:
            for c, (d, s) in zip(missing, encode_texts(sie, [c.text for c in missing], trace_id=trace_id)):
                cache[c.content_hash] = (d, s)
        dense = np.stack([cache[c.content_hash][0] for c in chunks]) if chunks else np.zeros((0, 1), dtype=np.float32)
        sparse = [cache[c.content_hash][1] for c in chunks]
        idx = cls(chunks, dense, sparse)
        idx.encoded, idx.cached = len(missing), len(chunks) - len(missing)
        if missing or not cache_path.exists():
            Path(index_dir).mkdir(parents=True, exist_ok=True)
            keep = [c.content_hash for c in chunks]
            np.savez(cache_path, hashes=np.array(keep), dense=dense,
                     sparse_json=np.array(json.dumps([{str(k): v for k, v in cache[h][1].items()} for h in keep])))
        return idx
