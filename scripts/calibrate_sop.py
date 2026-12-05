"""Live calibration of SOP retrieval: gold flow questions -> expected SOP, reranker score scale, thresholds.
Usage: uv run python scripts/calibrate_sop.py [--instruction]   (calls SIE; needs SIE_API_KEY in .env)"""

import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.kb.search import RERANK_INSTRUCTION, KnowledgeBase
from app.settings import get_settings
from app.sie.client import TracedSIE

# (query, expected sop_id, expected chunk or None, module hint)
GOLD = [
    ("naya driver kaise add karein? kaunsa button hai?", "SOP-DRV-01", None, "driver_creation"),
    ("vehicle ko ek driver se dusre driver pe kaise shift karte hai?", "SOP-ASN-02", "SOP-ASN-02#2", "assignment"),
    ("BH series wali gaadi kaise create kare, state kya daalein?", "SOP-VEH-02", None, "vehicle_creation"),
    ("ek driver ko do gaadi assign ho sakti hai kya?", "SOP-ASN-01", None, "assignment"),
    ("गाड़ी की फिटनेस सर्टिफिकेट कहाँ अपलोड करें?", "SOP-DOC-01", None, "documents_kyc"),
    ("vehicle create kiya par 'pending approval' likha hai, kaun approve karega?", "SOP-VEH-03", None, "vehicle_creation"),
    ("How do I download this month's vehicle report?", "SOP-RPT-01", None, "reports"),
    ("How do I move a vehicle from one driver to another?", "SOP-ASN-02", "SOP-ASN-02#2", "assignment"),
    ("DP10452 ka OTP nahi aaya, 3 baar resend kiya", "SOP-ONB-01", None, "onboarding"),
    ("driver partner onboarding mein DL upload hone ke baad status pending hi hai 2 din se", "SOP-KYC-01", None, "documents_kyc"),
    ("MH12QW4471 assign nahi ho rahi, ASN-423 aa raha hai", "SOP-ASN-03", None, "assignment"),
]
# Should not look answerable (chit-chat, bug reports with no SOP, off-topic)
NEGATIVE = [
    ("thanks bhai", "access_app"), ("kaam nahi kar raha", "access_app"), ("what is the weather in Pune today", "any"),
    ("DP-20931 ka payout screen pe 'NaN' likha aa raha", "payouts"), ("sab ka sab slow chal raha aaj, koi bhi page 1 min le raha", "access_app"),
]


def run(use_instruction: bool) -> dict:
    s = get_settings()
    kb = KnowledgeBase(TracedSIE(), sops_dir=s.sops_dir, index_dir=s.index_dir, rerank_instruction=RERANK_INSTRUCTION if use_instruction else None)
    print("index:", kb.load())
    pos_top, hit1, hit3, hit3_nomod, hit3_norerank = [], 0, 0, 0, 0
    print(f"\n--- instruction={use_instruction} ---")
    for q, sop, chunk, mod in GOLD:
        hits = kb.search(q, k=3, module=mod, trace_id="calib")
        ok1 = hits[0].sop_id == sop and (chunk is None or hits[0].chunk_id == chunk)
        ok3 = any(h.sop_id == sop for h in hits)
        nm = kb.search(q, k=3, module=None, trace_id="calib")
        nr = kb.search(q, k=3, module=mod, rerank=False, trace_id="calib")
        hit1 += ok1; hit3 += ok3
        hit3_nomod += any(h.sop_id == sop for h in nm)
        hit3_norerank += any(h.sop_id == sop for h in nr)
        gap = hits[0].rerank - (hits[2].rerank or 0) if len(hits) > 2 else hits[0].rerank
        pos_top.append((hits[0].rerank if ok1 else None, gap, hits[0].dense))
        print(f"{'OK ' if ok1 else ('~3 ' if ok3 else 'MISS')} {q[:58]:58} -> " + " | ".join(
            f"{h.chunk_id} r={h.rerank:.3f} d={h.dense:.2f}" for h in hits) + f"  gap={gap:.3f}")
    print("\nnegatives (top1 rerank / dense, gap):")
    neg_top = []
    for q, mod in NEGATIVE:
        hits = kb.search(q, k=3, module=mod, trace_id="calib")
        gap = hits[0].rerank - (hits[2].rerank or 0)
        neg_top.append((hits[0].rerank, gap, hits[0].dense))
        print(f"   {q[:55]:55} {hits[0].chunk_id:14} r={hits[0].rerank:.3f} d={hits[0].dense:.2f} gap={gap:.3f}")
    n = len(GOLD)
    pr = [p[0] for p in pos_top if p[0] is not None]
    print(f"\nhit@1={hit1}/{n} hit@3={hit3}/{n} (no module filter {hit3_nomod}/{n}, no rerank {hit3_norerank}/{n})")
    if pr:
        print(f"positive top1 rerank: min={min(pr):.3f} median={statistics.median(pr):.3f}; positive gaps min={min(p[1] for p in pos_top):.3f}")
    print(f"negative top1 rerank: max={max(p[0] for p in neg_top):.3f}; negative dense max={max(p[2] for p in neg_top):.3f}; positive dense min={min(p[2] for p in pos_top):.3f}")
    return {"hit1": hit1, "hit3": hit3}


if __name__ == "__main__":
    run(False)
    if "--instruction" in sys.argv:
        run(True)
