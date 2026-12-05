# Going live

GaadiDesk runs today against a local WhatsApp simulator that speaks the Meta Cloud API v26.0 shapes (signed webhooks, `POST /v26.0/{phone_number_id}/messages`, two-step media download). The adapter (`app/channels/whatsapp_cloud.py`) builds every URL from `GRAPH_BASE_URL` and `GRAPH_API_VERSION`, so moving to Meta changes configuration, not code. **None of the Meta-facing steps below has been run against a real number**; this page says what is expected to work and what is not.

## The group problem
The official WhatsApp Groups API does not fit an existing field-agent group. As of the research for this project it needs an Official Business Account, a group holds at most 8 participants, people join by invite link only, and the business must create the group itself. So the bot cannot be added to a 40-person group that already exists.

| Option | What it takes | Verdict |
|---|---|---|
| **A. 1:1 bot number (recommended pilot)** | Cloud API number. Agents message the bot directly or forward a message from the group. The bot replies 1:1 and the ops lead posts the ticket id in the group. | Fully supported: text, images, PDFs, voice, replies, statuses. Agents change one habit. |
| B. Small official groups | Get an Official Business Account; the business creates per-city groups of at most 8 (agents, bot, ops lead). | Works if the team accepts small groups. Group pricing applies. |
| C. Read-only monitor of the existing group | A group-capable unofficial engine (for example WAHA) on a dedicated, disposable SIM added to the group. | Works with any group size, but violates WhatsApp's terms and bans can be permanent. Never use a business-critical number. `provider="waha"` exists in the contracts; there is no adapter for it in this repo. |
| D. BSP wrapper | Only if the company already has a business solution provider. | Same Meta limits plus a payload-mapping adapter. |

The agent already treats the chat as the unit, so option A needs only a `chat_type="direct"` path (the contracts carry it) and replies without the group `recipient_type`.

## Switch from simulator to Meta
1. Set `GRAPH_BASE_URL=https://graph.facebook.com`, `GRAPH_API_VERSION=v26.0`, `WA_ACCESS_TOKEN` (system-user token), `WA_APP_SECRET`, `WA_VERIFY_TOKEN`.
2. Expose `/webhooks/whatsapp` over HTTPS with a certificate from a public CA (Meta does not accept self-signed certificates). The handshake is the standard `hub.challenge` GET.
3. Keep signature verification on: `X-Hub-Signature-256` is checked against the raw body before parsing. Rotate the app secret by deploying the new one, then switching it in the Meta app.
4. Replies go out on the `phone_number_id` of the inbound webhook. Free-form replies are only allowed inside the 24-hour customer-service window; the agent never initiates a conversation, so no templates are needed for the triage flow. Approver notifications that fall outside the window would need an approved template (not built).
5. Set `BURST_QUIET_S=30` (the demo uses 8 s so a screenshot posted a few seconds after the text still joins the same incident).
6. Dedupe: webhooks are at-least-once and unordered. The agent dedupes on `wamid` (`processed_webhooks`) and sorts a burst by timestamp then arrival; keep the dedupe table for at least 7 days (it is never pruned today).

## Identity
Users are keyed by business-scoped user id first and phone second (`sender_id`, `sender_phone`). Meta has been introducing BSUIDs and `from` may be absent for users with usernames. `config/approvers.yaml` lists approvers by both. Only listed identities can approve a held action, whether in the UI or by quoting the hold message in chat.

## What is mocked and what a real deployment replaces
- **Fleet Portal and ticketing** (`mocks/`): replace `app/clients/portal.py` and `app/clients/ticketing.py` with clients for the real systems. Read calls are GETs with a short timeout; writes happen only after approval and carry an `Idempotency-Key`.
- **SOPs** (`data/sops/`): synthetic. Replace with the real SOPs; the KB re-indexes on content hash.
- **Module-to-pod map** (`config/modules.yaml`): placeholder pod names.
- **Error-code catalogue** (`mocks/data/error_codes.yaml`): synthetic.

## Before real traffic
- Run `scripts/sie_warmup.py` so no model is cold, and keep an eye on the SIE call ledger (`GET /api/sie/ledger`); a message costs roughly 14 SIE calls in the eval run.
- Re-measure on a sample of the company's own messages. The numbers in `docs/eval.md` come from 60 synthetic messages the thresholds were tuned on.
- Decide the media retention period. Media files are stamped `purge_after` = incident close + 30 days (`MEDIA_PURGE_DAYS` in `app/conversation/service.py`), but no purge job is shipped yet, only the column. Write one before storing real KYC images.
