# AGENTS.md: GaadiDesk

WhatsApp support-triage agent for "the fleet company" and its "Fleet Portal". NEVER write, guess or search for the real
company name. Hackathon: Infer-a-thon Track 1, due 7 Dec 2026. The build spec is the authority for behaviour; the frozen
signatures are in `docs/interfaces.md`; contracts in `app/contracts/`.

## Commands
- Install: `uv sync`   Seed mocks: `make seed`   Run all: `make dev` (sim :8090, agent :8000, mocks :8100)
- Gate (must pass before you stop): `make check`  (ruff + pytest contract/unit/golden with SIE_FAKE=1)
- Live SIE (needs key in .env): `uv run pytest -m live -q`

## Ownership: one directory per work package. Only edit files inside your assigned directories.
`app/contracts/`, `config/`, `docs/interfaces.md`, `app/sie/client.py`, `app/db.py`, `app/settings.py` are lead-owned: ask, do not edit.
Do NOT run git commands; the lead commits.

## Non-negotiable product rules
1. Every SIE call goes through `TracedSIE`/`FakeSIE` (trace + ledger). No direct SIEClient use in app code.
2. Model IDs exactly as in `config/sie_models.yaml` (case matters).
3. Matching: below thresholds return `no_match`/`ambiguous`; never use a guessed entity.
4. Money or portal writes -> PendingAction (approve tier). Never execute them directly.
5. A guard error or empty verdict is NOT safe. Fail closed to a safe template.
6. Mask PII (Aadhaar, PAN, DL, phone, bank) before logs and tickets. Plates and DP ids are fine.
7. Replies: sender's language/script/register, 2-4 lines, IDs verbatim.

## Style
Python 3.12+, Pydantic v2, FastAPI, httpx, sqlite3 (no ORM), type hints, no global state. Offline tests use `SIE_FAKE=1`.
Pytest marker `live` for tests that call SIE. Keep modules small and testable.

## Gotchas
- gliner2 on Serverless can return HTTP 500 "...conserved billing settlement" = nothing found.
- First SIE call to a cold model can take >60 s (Hy-MT2 took 141 s, Decide 82 s once). Warm up before demos.
- WhatsApp webhooks are at-least-once and unordered; dedupe on wamid; reply 200 fast.
