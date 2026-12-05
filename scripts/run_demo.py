"""Replay samples/demo.json through the simulator against a running stack and compare every incident with its `expect`.

Usage (stack running: `make dev`):  uv run python scripts/run_demo.py [--speed 5] [--timeout 400] [--scenario samples/demo.json]
Prints one line per incident (OK / DIFF) and exits 1 if any field differs. Nothing here mocks the agent: it is the
real pipeline, real SIE calls, the simulator for WhatsApp and the mock portal and ticketing services."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
SIM, AGENT = "http://localhost:8090", "http://localhost:8000"
BUSY = {"BUFFERING", "PROCESSING"}


def first_match(rec: dict, key: str):
    m = (rec.get("match") or [None])[0]
    return m.get(key) if m else None


def compare(rec: dict, exp: dict) -> list[str]:
    diffs = []
    dec = rec["decision"]
    if dec["rule_id"] == "APPROVAL_CHAT":  # an approval message is not a support report: only the action is checked
        exp = {"action": exp.get("action")}
    cls = rec.get("classification") or {}
    if exp.get("action") and dec["action"] != exp["action"]:
        diffs.append(f"action {dec['action']} != {exp['action']}")
    if exp.get("kind") and cls.get("kind") != exp["kind"]:
        diffs.append(f"kind {cls.get('kind')} != {exp['kind']}")
    if exp.get("module") and cls.get("module") != exp["module"]:
        diffs.append(f"module {cls.get('module')} != {exp['module']}")
    if exp.get("language") and rec.get("language") != exp["language"]:
        diffs.append(f"language {rec.get('language')} != {exp['language']}")
    if exp.get("match_status") and first_match(rec, "status") != exp["match_status"]:
        diffs.append(f"match {first_match(rec, 'status')} != {exp['match_status']}")
    ids = [(m.get("best") or {}).get("id") for m in rec.get("match") or []] + [m.get("query") for m in rec.get("match") or []]
    for want in exp.get("ids") or []:
        if want.startswith(("DP", "WO")):
            continue
        if want not in ids:
            diffs.append(f"id {want} not matched (got {ids})")
    if exp.get("sop_id"):
        got = [h["sop_id"] for h in (rec.get("sop") or {}).get("hits", [])[:1]] + \
              [c.split("#")[0] for c in (rec.get("sop") or {}).get("cited_chunk_ids", [])]
        if exp["sop_id"] not in got:
            diffs.append(f"sop {got} lacks {exp['sop_id']}")
    return diffs


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--speed", type=float, default=5.0)
    ap.add_argument("--timeout", type=float, default=0.0, help="seconds to wait; default = replay length / speed + 300")
    ap.add_argument("--scenario", default="samples/demo.json")
    a = ap.parse_args()
    path = (ROOT / a.scenario).resolve()
    sim, agent = httpx.Client(base_url=SIM, timeout=30), httpx.Client(base_url=AGENT, timeout=30)
    print(sim.post("/api/scenario/load", json={"path": str(path)}).text)
    sim.post("/api/scenario/run", json={"speed": a.speed})
    last_at = max(float(m.get("at", 0)) for m in json.loads(path.read_text())["messages"])
    end = time.time() + (a.timeout or last_at / a.speed + 300)
    while time.time() < end:
        st = sim.get("/api/state").json()["scenario"]
        incs = agent.get("/api/incidents?limit=200").json()
        if not st.get("running") and incs and not any(i["status"] in BUSY for i in incs):
            break
        time.sleep(3)
    else:
        print("TIMEOUT waiting for the replay to settle", file=sys.stderr)
    state = sim.get("/api/state").json()
    expect_by_wamid = {m["wamid"]: m.get("expect") for m in state["messages"] if m.get("expect")}
    bad = 0
    for row in sorted(agent.get("/api/incidents?limit=200").json(), key=lambda r: r["created_at"]):
        full = agent.get(f"/api/incidents/{row['incident_id']}").json()
        rec = full.get("decision_record")
        wamids = full["incident"]["message_ids"]
        exp = next((expect_by_wamid[w] for w in reversed(wamids) if w in expect_by_wamid), None)
        label = f"{row['incident_id']} {row['sender']}: {(row['first_text_masked'] or '(media)')[:40]!r}"
        if rec is None:
            print(f"DIFF {label} -> no decision record yet (status {row['status']})")
            bad += 1
            continue
        diffs = compare(rec, exp) if exp else []
        d = rec["decision"]
        line = f"{label} -> {d['rule_id']} {d['action']}"
        reply = (rec.get("reply") or {}).get("text")
        if reply:
            line += f" | {reply[:90]!r}"
        if rec.get("degraded"):
            line += f" | degraded={rec['degraded']}"
        print(("OK   " if not diffs else "DIFF ") + line)
        for x in diffs:
            print("       -", x)
        bad += bool(diffs)
    print(f"\n{bad} incident(s) differ from expectation")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
