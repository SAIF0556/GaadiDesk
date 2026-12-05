"""List the models visible to this SIE key and check the ones GaadiDesk needs.

Usage: uv run python scripts/list_sie_models.py [--json out.json] [--force]
Reads SIE_API_KEY / SIE_BASE_URL from the environment or .env (surrounding quotes are stripped).
`--json` writes the full listing; an existing file is not overwritten unless `--force`.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WANTED = [
    ("asr", "whisper"), ("ocr", "lightonocr"), ("pdf", "docling"), ("entities", "gliner2"), ("decide", "decide"),
    ("classifier fallback", "gliclass"), ("embed", "bge-m3"), ("rerank", "rerank"), ("guard", "qwen3guard"),
    ("guard fallback", "gliguard"), ("planner/vision", "qwen3.8"), ("pii", "pii"), ("translate", "hy-mt"),
    ("translate fallback", "madlad"),
]


def _env(name: str, default: str | None = None) -> str | None:
    v = os.environ.get(name)
    if v is None:
        env = ROOT / ".env"
        if env.exists():
            for line in env.read_text().splitlines():
                if line.startswith(f"{name}="):
                    v = line.split("=", 1)[1]
    v = (v or default)
    return v.strip().strip("'\"") if v else v


def _field(m, key: str):
    return m.get(key) if isinstance(m, dict) else getattr(m, key, None)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", metavar="PATH")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    key, base = _env("SIE_API_KEY"), _env("SIE_BASE_URL", "https://api.superlinked.com")
    if not key:
        print("SIE_API_KEY is not set (env or .env)", file=sys.stderr)
        return 2
    from sie_sdk import SIEClient

    try:
        models = list(SIEClient(api_key=key, base_url=base, timeout_s=60).list_models())
    except Exception as exc:  # noqa: BLE001
        body = getattr(getattr(exc, "response", None), "text", "")
        print(f"list_models failed: {type(exc).__name__}: {exc} {body[:500]}", file=sys.stderr)
        return 1
    names = sorted(str(_field(m, "name") or m) for m in models)
    print(f"{len(names)} models visible at {base}")
    for role, needle in WANTED:
        hits = [n for n in names if needle in n.lower()]
        print(f"  {'OK ' if hits else 'MISSING'} {role:20} {', '.join(hits) if hits else '(none)'}")
    states = {str(_field(m, "name")): _field(m, "state") or _field(m, "status") for m in models}
    if any(states.values()):
        print("\nstate per model (loaded / cold):")
        for n in names:
            print(f"  {n:60} {states.get(n) or '-'}")
    if args.json:
        out = Path(args.json)
        if out.exists() and not args.force:
            print(f"{out} exists; pass --force to overwrite", file=sys.stderr)
            return 1
        out.write_text(json.dumps([m if isinstance(m, dict) else getattr(m, "__dict__", str(m)) for m in models],
                                  indent=2, default=str))
        print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
