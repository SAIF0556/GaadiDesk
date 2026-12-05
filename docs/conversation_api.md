# Conversation API (WP1)

`app/channels/` (adapter, webhook router) and `app/conversation/` (ConversationService). Frozen contract: `app/channels/base.py`.

## Wiring (app/main.py)
```python
adapter = WhatsAppCloudAdapter()                      # simulator or Meta: only GRAPH_BASE_URL / credentials differ
service = ConversationService(open_db(), adapter)
app.include_router(make_webhook_router(adapter, service, on_ingested=wake_worker))
# worker loop, every ~1 s:  service.recover_stuck() once at boot; then
for iid in service.due_incidents():                   # also expires stale AWAITING incidents
    if service.claim(iid): process(iid)               # atomic BUFFERING -> PROCESSING
```
The webhook returns 200 after the HMAC check and ingests in a background task (bad signature 401; unparseable body 200 plus an
`audit_log` row `dead_letter`).

## ConversationService
| Call | Notes |
|---|---|
| `ingest(events) -> list[str]` | dedupe on wamid, download media eagerly, thread, burst-buffer; returns incident ids touched |
| `due_incidents(now=None)`, `claim(id) -> bool`, `recover_stuck(older_than_s=180)`, `expire_stale()` | worker loop |
| `incident(id) -> dict`, `list_incidents(status=None, limit=50)` | row plus `message_ids`, `sender_name`, `first_text_masked`, `entities` |
| `messages(id) -> list[InboundMessage]` | sorted by timestamp then arrival; media refreshed from `media_assets` |
| `load_media(asset) -> bytes`, `save_media(asset)` | `save_media` persists `derived_text/by/status` |
| `save_output(id, state, obj)`, `load_output(id, state)`, `set_state`, `set_language`, `set_entities` | per-state outputs for crash resume |
| `mark_awaiting(id, slot, question_wamid)`, `mark_held(id)`, `close(id)`, `bump_attempts(id)` | status changes; `close` sets media purge_after (`media_retention_days`, default 30; purged by `app/maintenance.py`) |
| `resume_info(id) -> dict or None` | `{"kind": "resume"|"quote"|"late_evidence", slot, question_wamid, quoted_incident_id, entities}` |
| `send_reply(id, text, *, quote_wamid=None, kind="reply") -> wamid` | idempotent outbox; raises `SendFailed` after retries |
| `react(id, wamid, emoji)` | best effort, never raises, once per (incident, message, emoji) |

## Rulings
- Thread rule 3 (plate/DP id match) joins only the **same sender's** open incident. A different sender gets a new incident (use `possible_duplicate_of` at ticket time).
- Quoting a bot question resumes that AWAITING incident; otherwise the same sender's AWAITING incident (within `CLARIFY_TTL_MIN`, unless the message quotes something else) resumes.
- Quoting a closed incident's reply opens a new incident with `possible_duplicate_of` and `resume_info.kind == "quote"`.
- Media within 10 min of the sender's last CLOSED incident opens a new incident with `kind == "late_evidence"`.
- An edit while the incident is BUFFERING replaces the original text; later edits are stored as an `edit` note.
- Quiet window is `BURST_QUIET_S` (8 s), capped by `BURST_MAX_WAIT_S` (90 s). Demo D1 and D2 post the screenshot 5 s after the text, inside the 8 s demo window; production uses 30 s (set `BURST_QUIET_S`).
- Reactions and bot messages never open incidents. Statuses are deduped in `processed_statuses`.

## Simulator
`tools/whatsapp-sim` (`PYTHONPATH=tools/whatsapp-sim python -m whatsapp_sim`, :8090). See its README. Tests import it via `tests/unit/channels/conftest.py`.
