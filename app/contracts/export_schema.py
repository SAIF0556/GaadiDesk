"""python -m app.contracts.export_schema [outdir]  -> JSON Schema files for the Track 1 contracts."""

import json
import sys
from pathlib import Path

from app.contracts import schemas as s

MODELS = ["DecisionRecord", "TraceEvent", "PendingAction", "ApprovalDecision", "Ticket", "InboundMessage", "Evidence", "Plan"]


def main(outdir: str = "schemas") -> None:
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    for name in MODELS:
        (out / f"{name}.json").write_text(json.dumps(getattr(s, name).model_json_schema(), indent=1))
    print(f"wrote {len(MODELS)} schemas to {out}/")


if __name__ == "__main__":
    main(*sys.argv[1:2])
