"""Live SOP retrieval check (calls SIE). Run: uv run pytest -m live tests/unit/kb -q"""

import pytest

from app.kb.search import KnowledgeBase
from app.settings import get_settings

pytestmark = pytest.mark.live

GOLD = [
    ("naya driver kaise add karein? kaunsa button hai?", "SOP-DRV-01"),
    ("vehicle ko ek driver se dusre driver pe kaise shift karte hai?", "SOP-ASN-02"),
    ("BH series wali gaadi kaise create kare, state kya daalein?", "SOP-VEH-02"),
    ("How do I download this month's vehicle report?", "SOP-RPT-01"),
]


def test_gold_queries_in_top3(tmp_path):
    from app.sie.client import TracedSIE

    s = get_settings()
    kb = KnowledgeBase(TracedSIE(), sops_dir=s.sops_dir, index_dir=str(tmp_path), thresholds={"tau_sop": 0.5, "delta_sop": 0.05})
    kb.load()
    for q, sop in GOLD:
        assert sop in [h.sop_id for h in kb.search(q, k=3, trace_id="live")], q
