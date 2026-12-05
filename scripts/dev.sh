#!/usr/bin/env bash
# Start the three processes for local development / the demo: mocks (:8100), WhatsApp simulator (:8090), agent (:8000).
# Ctrl-C stops all three. Logs go to logs/. Use `make seed` first if mocks/portal.db is missing.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p logs
pids=()
cleanup() { for p in "${pids[@]}"; do kill "$p" 2>/dev/null || true; done; }
trap cleanup EXIT INT TERM

uv run uvicorn mocks.main:app --port 8100 --log-level warning >logs/mocks.log 2>&1 & pids+=($!)
SIM_PUBLIC_URL=http://localhost:8090 PYTHONPATH=tools/whatsapp-sim uv run python -m whatsapp_sim >logs/sim.log 2>&1 & pids+=($!)
sleep 1
echo "mocks :8100  simulator :8090  agent :8000  (UI http://localhost:8000/ui, chat http://localhost:8090)"
uv run uvicorn app.main:app --port 8000 --log-level info 2>&1 | tee logs/agent.log
