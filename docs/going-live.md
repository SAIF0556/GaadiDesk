# Going live

GaadiDesk runs today against a local WhatsApp simulator that speaks the Meta Cloud API v26.0 shapes: signed webhooks,
`POST /v26.0/{phone_number_id}/messages` and the two-step media download. The adapter (`app/channels/whatsapp_cloud.py`)
builds every URL from `GRAPH_BASE_URL` and `GRAPH_API_VERSION`, so moving to Meta changes configuration, not code.
**None of the Meta-facing steps below has been run against a real number.** This page says what is expected to work,
what is not, and what an operator has to set and watch.

## The group problem

The official WhatsApp Groups API does not fit an existing field-agent group. As of the research for this project it
needs an Official Business Account, a group holds at most 8 participants, people join by invite link only, and the
business must create the group itself. So the bot cannot be added to a 40-person group that already exists.

| Option | What it takes | Verdict |
|---|---|---|
| **A. 1:1 bot number (recommended pilot)** | Cloud API number. Agents message the bot directly or forward a message from the group. The bot replies 1:1 and the ops lead posts the ticket id in the group. | Fully supported by Meta: text, images, PDFs, voice, replies, statuses. Agents change one habit. |
| B. Small official groups | Get an Official Business Account; the business creates per-city groups of at most 8 (agents, bot, ops lead). | Works if the team accepts small groups. Group pricing applies. |
| C. Read-only monitor of the existing group | A group-capable unofficial engine (for example WAHA) on a dedicated, disposable SIM added to the group. | Works with any group size, but violates WhatsApp's terms and bans can be permanent. Never use a business-critical number. `provider="waha"` exists in the contracts; there is no adapter for it in this repo. |
| D. BSP wrapper | Only if the company already has a business solution provider. | Same Meta limits plus a payload-mapping adapter. |

What option A needs in this code:

- A message with no group id is parsed as `chat_type="direct"` (`app/channels/parsing.py:86`), and a reply to a
  direct chat goes out with `recipient_type="individual"` (`app/channels/whatsapp_cloud.py:89`). Both are unit-tested
  (`tests/unit/channels/test_parsing.py`, `tests/unit/channels/test_adapter.py`); the demo and both eval runs used a
  group only.
- Approvals change. The hold notice goes to the requester's own chat, so an approver cannot reply to it. She can
  decide in the ops console (the requester is then told in their chat), or send the hold's `act_` id in her own chat
  (then only she gets the result; the requester is not told in chat). Telling approvers that a hold is waiting is not
  built; outside the 24-hour window it would need an approved template.

## Switch from simulator to Meta

1. Set `GRAPH_BASE_URL=https://graph.facebook.com`, `GRAPH_API_VERSION=v26.0`, `WA_ACCESS_TOKEN` (system-user token),
   `WA_APP_SECRET` and `WA_VERIFY_TOKEN`.
2. Expose `/webhooks/whatsapp` over HTTPS with a certificate from a public CA (Meta does not accept self-signed
   certificates). The handshake is the standard `hub.challenge` GET.
3. Keep signature verification on: `X-Hub-Signature-256` is checked against the raw body before parsing
   (`app/channels/signature.py`). Rotate the app secret by deploying the new one, then switching it in the Meta app.
4. Replies go out on the `phone_number_id` of the inbound webhook. Free-form replies are allowed only inside the
   24-hour customer-service window. The agent never starts a conversation, so the triage flow needs no templates.
5. Set `BURST_QUIET_S=30`. The demo uses 8 s, so a screenshot posted a few seconds after the text still joins the same
   incident.
6. Set `OPS_TOKEN` (see [The ops token](#the-ops-token)) and `MEDIA_RETENTION_DAYS` (see [Media retention](#media-retention)).

## Webhooks

- Meta delivers webhooks at least once and not in order. The agent dedupes on `wamid` (table `processed_webhooks`;
  a repeat gets the audit row `R00_DUPLICATE`, `app/conversation/service.py:122`) and sorts a burst by timestamp, then
  arrival. Statuses are deduped in `processed_statuses`. Neither table is ever pruned: add a job that keeps at least
  7 days.
- The endpoint answers fast. It checks the signature, then ingests in a background task (`app/channels/webhook.py`).
  A bad signature gets 401. A body that cannot be parsed gets 200, so Meta does not retry it forever, plus an
  `audit_log` row `dead_letter` that holds the first 4,000 characters of the raw body, unmasked
  (`app/conversation/service.py:90`).

## Approvals

A money or portal-write request never runs on a field agent's message or a model's output alone. The planner only
proposes; rules R10 (money) and R11 (portal writes) hold the action as PENDING, and `ApprovalService._execute`
(`app/policy/approvals.py:327`) is the only code that writes to the portal. A listed approver decides the hold in the
WhatsApp chat or in the ops console.

### Which chat message can decide a hold

`Pipeline._pending_for` (`app/agent/pipeline.py:253`) decides which held action a message is about, and whether it may
decide it. Only three kinds of message can:

- A reply to the bot's own hold notice. The notice ends with the hold's reference line, for example
  `Ref act_…: approve maintenance invoice WO-311 Rs 18,500` (written by `Pipeline._compose`, `app/agent/pipeline.py:997`).
- A reply to the bot's "could not tell" prompt about that hold, which repeats the same reference line.
- A message that quotes no message of a held request and names exactly one action id (`act_…`).

A reply to any other message of the held request never decides it. That covers the request itself, the requester's own
"cancel" sent in the same burst (which the notice may even quote), a second request in that burst and an earlier bot
question. An approver's "approved" there may be agreeing to the cancellation, not to the hold, so she is asked again on
a prompt that names the hold. The bot's not-approver, result and mismatch replies name no hold, so a reply to them is
not followed to any hold and goes through normal triage. Naming only the plate or driver is not enough either: a field
agent's "DP40218 ki trip cancel nahi ho rahi" is a bug report and gets a ticket.

### What counts as "approve" and "reject"

`read_approval` in `app/policy/approval_intent.py` reads the text. Both decisions need positive evidence; anything in
between changes nothing.

| The message | Result | Examples |
|---|---|---|
| An approve word, and every other word is politeness or filler, an id of the held action, or ✅ 👍 🙏 | **approve**: executes once | `approve`, `approved`, `approve kar do`, `ok approve`, `go ahead`, `approve WO-311 ✅`, `अप्रूव कर दो`, `मंज़ूर है` |
| Opens with a plain rejection; a reason may follow | **reject**: nothing is written | `reject`, `reject, amount galat hai`, `cancel kar do, galti se bheja tha`, `don't approve`, `रद्द करो`, `reject. thanks` |
| A rejection taken back or put off in a later clause | asked again | `reject. no wait`, `reject, kal`, `reject, maybe`, `reject, not sure`, `reject. jk` |
| Negated, deferred, conditional, a question, extra words or amounts, both words, a doubtful emoji or face, strikethrough | asked again | `approve mat karo`, `approve kal`, `approve baad mein`, `agar amount sahi hai to approve karo`, `approve?`, `is it approved`, `approve 1850 only`, `approve ya reject`, `reject mat karo`, `no need to cancel`, `reject 🤔`, `approve ):`, `~approve~` |
| No approve or reject word at all | not an approval: normal triage | `not yet`, `hold off`, a bug report |

The checks are lexical and fail safe, so some valid approvals are asked again: `it is approved`, `abhi approve karo`,
`approve ✔️` and `approve karo na`. A plain `approve` sent as a reply to the prompt then executes.

### Asked again, mismatch, refused

- **The "could not tell" prompt.** A listed approver whose message is unclear, or who replied to another message of
  the request, gets: "I could not tell if this approves the request, so nothing has changed. Please reply to this
  message with exactly "approve" or "reject"." (Hinglish and Devanagari versions exist; the approver gets her own
  language and script.) A second line repeats the hold's reference line, for example
  `Ref act_…: approve maintenance invoice WO-311 Rs 18,500`. A reply `approve` to that prompt decides exactly that hold,
  at the amount shown, once. Audit event `approval.unclear`.
- **Mismatch.** A decision that names an id the held action does not act on (another `act_` id, plate, DP id or work
  order, such as `approve WO-312` on the WO-311 notice) changes nothing and gets: "This message names a different
  request than the one it replies to, so nothing has changed. Please reply to the notice of the request you mean with
  exactly "approve" or "reject"." That reply names no hold, so a reply to it decides nothing either. Audit event
  `approval.mismatch`.
- **Not an approver.** Only identities listed in `config/approvers.yaml` (by id, BSUID or phone,
  `ApprovalService.resolve_approver`, `app/policy/approvals.py:106`) can decide. Anyone else who tries gets "Only listed
  ops approvers can approve or reject this request." (audit `approval.denied_not_approver`). A report that quotes the
  notice, from someone who is neither an approver nor the requester (for example "cancel button kaam nahi kar raha"),
  goes through normal triage.
- **Self-approval.** An approver who raised the request herself cannot approve it (matched by id, BSUID or phone,
  `app/policy/approvals.py:144`). She gets "You raised this request, so a different ops approver has to decide on it.
  Nothing has changed." (audit `approval.denied_self_approval`; the console answers 403). She can still reject, that is,
  withdraw it.

### What protects the write

- **72-hour expiry.** A hold expires 72 hours after it was raised (`hold_ttl_hours=72`, `app/policy/approvals.py:96`).
  Approving an older hold marks it EXPIRED, writes nothing, audits `action.expired` and asks for the request to be
  raised again. In the console that is a 409 and no group message is sent. Expired holds drop out of the PENDING list.
- **Invoice amount bound to the portal.** An invoice hold stores the portal's `invoice_amount` for the work order, not
  the figure in the message or the planner's (`app/policy/approvals.py:204`). If they differ, the claimed figure is kept
  as `claimed_amount_inr` and the hold's explanation says so; the notice shows the portal amount. Just before the write
  the work order is read again. If the amount changed, nothing is written and the action is FAILED with "amount changed
  since the hold" (`app/policy/approvals.py:347`).
- **Exactly once.** `approve()` runs the status check, the state change, the portal write with the hold's stored
  `Idempotency-Key` and the audit row in one SQLite `BEGIN IMMEDIATE` transaction (`app/db.py:35`,
  `app/policy/approvals.py:226`). A repeated or concurrent approval finds the row decided and gets the "already decided"
  notice, with no second write. If the process dies after the portal write and before COMMIT, the row is still PENDING;
  approving again re-sends the same key and the portal returns its first result. A portal error marks the action
  FAILED, never half done.
- **No money moves.** Money actions with no portal endpoint (expense reimbursement, penalty waiver, payout change,
  deposit refund) are recorded as approved and marked simulated (`app/policy/approvals.py:357`).
- **Every reply on this path is guarded.** Results, prompts and refusals go out through `Pipeline.send_checked`
  (`app/agent/pipeline.py:385`): the reply guard first, the safe fallback text if that fails, nothing if the fallback
  fails too. A chat decision writes an `APPROVAL_CHAT` decision record. A console decision tells the group, quoting the
  request, and writes an `APPROVAL_UI` record keyed `<incident>-UI-<action_id>`.

Tests: `tests/unit/approvals_chat/` (which message decides, wording, the prompt and its reference line, mismatch,
self-approval, expiry, amount binding, guarded replies) and `tests/unit/policy/test_approvals.py` (exactly once,
concurrency, the invoice re-check).

### In the ops console

The Approvals inbox at `:8000/ui` calls `POST /api/approvals/{id}/approve` and `/reject`. Both need the ops token
(next section). Without a valid token the answer is 401 `{"error": "ops token required"}` and nothing changes. With
it: 403 for an approver who is not listed or who raised the request, 409 for a hold that is expired or already decided,
404 for an unknown action. The console asks for the token on the first Approve or Reject click in a browser tab (never
on page load), keeps it in `sessionStorage` for that tab only, and forgets it after a 401.

## The ops token

- `X-Ops-Token` must equal `OPS_TOKEN` on approve, reject and `GET /media/{asset_id}` (raw uploads such as licence
  photos and invoices). The compare is constant-time (`app/main.py:242`).
- With `OPS_TOKEN` unset, empty or left at the default in `app/settings.py:46` (`ops-dev-token`, public in the repo),
  every one of those requests is refused. At startup the agent logs: "OPS_TOKEN is the public default from
  app/settings.py: approve / reject from the ops console and /media answer 401 until you set OPS_TOKEN in .env and
  restart the agent" ("OPS_TOKEN is empty: ..." when it is empty).
- To set it: add `OPS_TOKEN=<long random value>` to `.env` (the line in `.env.example` is commented out on purpose),
  restart the agent (`make dev`), then enter the same value when the console asks.
- **The token proves an operator, not which one.** The approver's identity is taken from the request body
  (`approver_id`, `app/main.py:249`), and the console always sends `ops_neha` and labels the button "Approve as Neha"
  (`app/ui/static/index.html:232`, `:263`). One shared token also cannot be revoked for one person. Before real
  traffic, put the console behind SSO and take the approver identity from the SSO session, never from the request
  body. Chat approvals are already tied to the WhatsApp sender's id.
- **Only those three routes check the token.** The incident list and detail (decision records, sender names, masked
  text), traces, tickets, the approvals list, the SIE ledger and `POST /api/ablation` (which switches the running system
  to an ablation arm, `app/main.py:283`) are open to anyone who can reach port 8000. Bind the agent to localhost or put
  the whole console behind SSO.

## Identity

Users are keyed by business-scoped user id (BSUID) first and phone second (`sender_id`, `sender_phone`). Meta has been
introducing BSUIDs, and `from` may be absent for users with usernames. `config/approvers.yaml` lists approvers by id,
BSUID and phone. Only listed identities can decide a held action: in chat by the rules above, in the console with the
ops token (where the identity still comes from the request body, see above).

## Media retention

A purge job ships. `purge_expired_media` (`app/maintenance.py:39`) runs from the worker loop at boot and then every
hour (`app/main.py:42`, `:76`).

- Each media row gets `purge_after` = download time + `MEDIA_RETENTION_DAYS` (`app/conversation/service.py:161`). When
  the incident closes, it is reset to close time + `MEDIA_RETENTION_DAYS` (`app/conversation/service.py:415`). The
  default is 30 days (`Settings.media_retention_days`, `app/settings.py:47`).
- The job deletes the file under `media_dir` and clears `media_assets.local_path` and `derived_text` (OCR, PDF and
  voice-note text, which is not masked). The masked message text and the decision record stay. It writes an
  `audit_log` row `media_purged`.
- It skips incidents that are still BUFFERING or PROCESSING and never deletes a file outside `media_dir`.
- It is unit-tested with a fake clock (`tests/unit/conversation/test_media_purge.py`) and has not run against real
  traffic.

Decide the retention period with whoever owns compliance before storing real KYC images, and set
`MEDIA_RETENTION_DAYS`. Everything else (raw message text, records, traces, audit rows) is never pruned; see
[privacy.md](privacy.md#retention).

## Cold starts and warm-up

- The first call to a cold model on SIE Serverless took 80-140 s (`scripts/sie_warmup.py`). Run `make warmup` (it
  calls every model in `config/sie_models.yaml` once) before a demo or an eval, and after a quiet period.
- Each call may wait up to 240 s for the model to be provisioned (`provision_timeout_s=240` in `app/sie/client.py`).
  Transient errors (HTTP 408, 425, 429, 500, 502, 503, 504, timeouts) are retried, up to 4 attempts in all, honouring
  `Retry-After` (`app/sie/client.py:23`, `:102`).
- A fatal SIE error (bad key, no credits, unknown model) pauses the worker for 30 s and re-queues the incident
  (`app/main.py:95`).
- If the guard model cannot be reached, there is no verdict, and no verdict is never treated as Safe. Planner text is
  not sent; a fixed template whose own checks (language, PII, promise, ID echo, grounding) pass is sent and flagged
  `guard.unavailable_template_sent`.
- An incident that crashes is retried; after 3 failures it goes to `pod-triage-humans` with a ticket and the guarded
  safe-fallback notice (`Pipeline.fail_safe`, `app/agent/pipeline.py:146`).

## What to monitor

| Signal | Where | What it tells you |
|---|---|---|
| Health | `GET /healthz`: `sie`, `portal`, `ticketing`, `kb_chunks` | SIE paused after a fatal error, a mock or real backend down, the SOP index not loaded |
| Credits and calls | `GET /api/sie/ledger` (per model, since the process started) | Spend. On the blind held-out run: mean 296 credits and 13.6 calls per message, 71.7% of the credits on `Qwen/Qwen3.8-27B-FP8` (`eval/results/holdout/report.md`) |
| Latency | `timings_ms.total` in each decision record | Held-out run: p50 16.2 s, p95 22.1 s per message with 3 workers (`eval/results/holdout/report.md`) |
| Degraded steps | `degraded` in each decision record: `planner.sie`, `portal`, `ticketing.list`, `sie.extract`, `guard.unavailable_template_sent`, `guard.blocked`, `reply_failed` | A model or backend fell back. `planner.sie` means the rules decided without a plan (see below) |
| Guard outcomes | `audit_log`: `reply.replaced`, `reply.blocked` | A text was replaced by the safe fallback, or nothing was sent |
| Approvals | `audit_log`: `action.executed`, `action.failed`, `action.expired`, `approval.denied_not_approver`, `approval.denied_self_approval`, `approval.unclear`, `approval.mismatch`; `GET /api/approvals?status=PENDING` | Failed portal writes, holds about to expire, people trying to decide who should not |
| Delivery | `outbound_messages.status = 'reply_failed'` | A reply was not delivered after retries |
| Crashes | `audit_log`: `pipeline.fail_safe`, `dead_letter`; incidents left in PROCESSING (re-queued after 180 s) | Crash loops and webhooks that could not be parsed |
| Retention | `audit_log`: `media_purged` | The purge job ran and what it deleted |
| Startup | the `OPS_TOKEN is ...` warning | Console approvals and `/media` are refused until the token is set |

## What is mocked and what a real deployment replaces

- **Fleet Portal and ticketing** (`mocks/`): replace `app/clients/portal.py` and `app/clients/ticketing.py` with clients
  for the real systems. Read calls are GETs with a short timeout; writes happen only after approval and carry an
  `Idempotency-Key`.
- **SOPs** (`data/sops/`): synthetic. Replace with the real SOPs; the knowledge base re-indexes on content hash.
- **Module-to-pod map** (`config/modules.yaml`): placeholder pod names.
- **Error-code catalogue** (`mocks/data/error_codes.yaml`): synthetic.

## Before real traffic

- **Measure again on the company's own messages.** All eval messages are synthetic. On the 60 development messages
  the rules and prompts were tuned on, the action was right 55/60 on the final code (`eval/results/final/report.md`).
  On the 40 blind held-out messages, run once, it was right 32/40, and a single LLM call given the same text got 34/40
  (`eval/results/holdout/baseline_llm.md`). The misses differ: GaadiDesk's 8 misses asked a question (3) or went to ops
  with a ticket (5), while the single call acted on IDs that are not in the portal 5 times and wrote 4 promises. Details
  and every miss: [eval.md](eval.md).
- **Know what happens when the planner is down.** The rules then decide alone: tickets and questions are fixed
  templates anyway, SOP answers quote the cited passage, and money and portal-write requests are found in the
  sender's own words by code (`app/policy/money.py`, `app/policy/portal_write.py`) and held. That detection is lexical.
  Replayed without the planner, it held 5 of the 6 requests on the development set
  (`eval/results/final/decider_ladder.md`) but only 2 of the 6 on the held-out set: h04 and h32 got a question, h11
  and h18 a ticket (`eval/results/holdout/decider_ladder.md`). Nothing was written either way, because only an
  approved hold writes, but an approver would not have seen those four. Alert on `planner.sie` in `degraded`.
- Set `OPS_TOKEN`, put the console behind SSO, and close the open dashboard routes.
- Set `MEDIA_RETENTION_DAYS` and add pruning for the dedupe tables, raw messages and traces.
- Set `BURST_QUIET_S=30` and run `make warmup`.
