"""Probe which SIE models answer on Serverless and with what shape. Dev tool, safe to rerun."""
import json
import os
import time
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")
from sie_sdk import SIEClient
from sie_sdk.types import Item

c = SIEClient(api_key=os.environ["SIE_API_KEY"], base_url=os.environ.get("SIE_BASE_URL", "https://api.superlinked.com"), timeout_s=240)
names = sorted(m["name"] if isinstance(m, dict) else getattr(m, "name", str(m)) for m in c.list_models())
print(len(names), "models")
for key in ("gliner", "decide", "gliclass", "hy-mt", "pii", "guard", "whisper", "ocr", "docling", "bge-m3", "rerank", "qwen3.8", "madlad"):
    print(f"  {key:9}", [n for n in names if key in n.lower()])

def show(label, fn):
    t = time.time()
    try:
        r = fn()
        print(f"\n== {label} ({time.time()-t:.1f}s)\n", json.dumps(r, default=str, ensure_ascii=False)[:900])
    except Exception as e:  # noqa: BLE001  probe script: report any failure and keep probing
        print(f"\n== {label} FAILED ({time.time()-t:.1f}s): {type(e).__name__}: {str(e)[:400]}")

msg = "MH01EW6115 assign nahi ho rahi, 'Vehicle already mapped' error aa raha hai jabki driver ne chhod di thi"
show("gliner2 labels", lambda: c.extract("fastino/gliner2-large-v1", Item(id="a", text=msg),
     labels=["vehicle registration number", "driver partner id", "error message", "error code"], options={"threshold": 0.4}, provision_timeout_s=240))
schema = {"issue_type": {"type": "choice", "instructions": "Is the field agent reporting a malfunction or asking how a flow works?",
          "criteria": {"bug": "something is broken, errors, not working", "flow_confusion": "asks how to do something or misunderstands a flow", "unclear": "not enough information", "other": "thanks, chit-chat"}}}
show("Decide issue_type", lambda: c.extract("fastino/GLiNER2.5-Decide", Item(id="a", text=msg), output_schema=schema,
     options={"overflow_policy": "truncate_text"}, provision_timeout_s=240))
show("Hy-MT2 generate", lambda: c.generate("tencent/Hy-MT2-1.8B", "Translate the following segment into English, without additional explanation.\n\nMH01EW6115 assign nahi ho rahi, error aa raha hai\n", max_new_tokens=100, provision_timeout_s=240))
show("pii-redact", lambda: c.extract("superlinked/pii-redact", Item(id="a", text="Mera Aadhaar 2345 6789 0123 aur phone 9876543210 hai"), provision_timeout_s=240))
