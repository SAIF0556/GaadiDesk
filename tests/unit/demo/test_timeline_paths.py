"""docs/media/demo_timeline.json is committed with the demo video, so it must not carry local absolute paths.

Paths inside the repo (the kept agent DB that `make export` reads, the state dir, eval sources) are written relative to
the repo root, which is where `make export` resolves them. Offline: no stack, no ffmpeg, no `say`."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def _record_demo():
    spec = importlib.util.spec_from_file_location("record_demo_under_test", ROOT / "scripts" / "record_demo.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_timeline_names_repo_paths_relative_to_the_repo(tmp_path):
    rd = _record_demo()
    root = rd.ROOT
    cap = {"t0": 0.0, "events": [], "replay": {"ok": 9, "total": 9}, "showcase": None, "card": None,
           "eval": {"sources": [str(root / "eval" / "results" / "latest" / "metrics.json")]},
           "facts": {"case_incidents": {}}}
    info = {"agent_db": str(root / "docs" / "media" / "state" / "agent.db"), "state_dir": str(root / "docs" / "media" / "state"),
            "command": "uv run python scripts/record_demo.py --out docs/media --keep-state", "outside": "/elsewhere/x.db"}
    dst = tmp_path / "demo_timeline.json"
    rd.write_timeline([], cap, info, dst)
    text = dst.read_text(encoding="utf-8")
    doc = json.loads(text)
    assert doc["agent_db"] == "docs/media/state/agent.db"
    assert doc["state_dir"] == "docs/media/state"
    assert doc["eval_sources"] == ["eval/results/latest/metrics.json"]
    assert doc["outside"] == "/elsewhere/x.db"  # paths outside the repo are left as they are
    assert str(root) not in text
    assert info["agent_db"].startswith(str(root))  # the caller's dict is not changed
