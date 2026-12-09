# Architecture

One incident, end to end, as the code runs it today. The model ids are the ones in `config/sie_models.yaml`. Read the
diagram in four bands: the WhatsApp message becomes an incident (deterministic code), SIE models read it and code grounds
it in the Fleet Portal, an LLM proposes and the rule table decides, and the guard checks every outgoing message.

![GaadiDesk architecture](diagrams/architecture.png)

Slide version (16:9, simplified): [`diagrams/architecture-slide.png`](diagrams/architecture-slide.png).
Sources: [`diagrams/architecture.mmd`](diagrams/architecture.mmd), [`diagrams/approval.mmd`](diagrams/approval.mmd),
[`diagrams/architecture-slide.html`](diagrams/architecture-slide.html); the Mermaid blocks below are copies of the `.mmd` files.

## One incident

Colours: blue is an SIE model call, grey is deterministic code, orange is the LLM (it only proposes), green is the code
that decides, yellow needs a human approver, the dark-blue box is the guard.

```mermaid
flowchart TB
  %% GaadiDesk: one incident end to end. Source for docs/architecture.md and architecture.svg/png.
  %% Re-render: uv run python docs/diagrams/render.py   (theme and spacing: docs/diagrams/mermaid-config.json)
  subgraph R1["1 · WhatsApp message to incident (deterministic code)"]
    direction LR
    WA("Field agent in the<br/>WhatsApp group:<br/>text, screenshot,<br/>PDF, voice note")
    HOOK["Webhook<br/>Cloud API shape (simulator)<br/>signature check, 200 fast"]
    DEDUPE["Dedupe on wamid<br/>at-least-once delivery"]
    THREAD["Thread or new incident<br/>quote, open question,<br/>same sender and plate"]
    BURST["Burst buffer<br/>8 s quiet (30 s prod),<br/>90 s cap"]
    CLAIM["Worker claims<br/>the incident"]
    APPQ{{"Approve or reject<br/>for a held action?"}}
    WA --> HOOK --> DEDUPE --> THREAD --> BURST --> CLAIM --> APPQ
  end

  subgraph MID["2 · Triage the incident"]
    direction LR
    subgraph READ["read, then extract"]
      direction TB
      NORM["Read media<br/>OCR LightOnOCR-3-4B<br/>PDF docling:ocr<br/>voice whisper-large-v3-turbo"]
      LANG["Language + script<br/>en, hi-Latn, hi-Deva<br/>(lexicon, Devanagari ratio)"]
      PII["Mask PII<br/>regex first,<br/>+ superlinked/pii-redact"]
      PAR["In parallel on SIE<br/>Entities: regex + gliner2-large-v1<br/>Bug or how-to, module, urgency:<br/>GLiNER2.5-Decide<br/>Injection shield (R14): Decide + regex<br/>Error codes: exact, else<br/>bge-m3 + Qwen3-Reranker-4B<br/>SOP passages: bge-m3,<br/>then Qwen3-Reranker-4B"]
      NORM --> LANG --> PII --> PAR
    end
    subgraph GROUND["ground in the Fleet Portal"]
      direction TB
      MATCH["Match IDs to the portal<br/>plates: slot-aware OCR-<br/>confusion edit distance<br/>DP ids: exact"]
      TH{{"conf ≥ 0.90 and the<br/>runner-up a full<br/>edit behind?"}}
      PORTAL["Portal state read<br/>assignment, work orders,<br/>documents, onboarding"]
      NOGUESS["ambiguous or no_match<br/>never a guessed entity"]
      EVID["Evidence (code)<br/>module, money signal,<br/>open tickets via bge-m3"]
      MATCH --> TH
      TH -- "matched" --> PORTAL --> EVID
      TH -- "no" --> NOGUESS --> EVID
    end
    subgraph DECIDE["3 · LLM proposes, code decides"]
      direction LR
      subgraph LLMBOX["LLM proposes"]
        PLAN["Planner<br/>Qwen3.8-27B-FP8 on SIE<br/>max 4 read-only tool calls,<br/>then submit_plan<br/>(asked again for an SOP<br/>draft if code overrides)"]
      end
      subgraph CODEBOX["code decides"]
        RULES["Rule table R00-R16<br/>fixed order, first match:<br/>accept, override,<br/>hold or block"]
        SOPA["SOP answer<br/>planner text, cited chunk"]
        TKT["Ticket for the owning pod<br/>new, or merged (R09)"]
        ASK["Ask one question<br/>fixed template"]
        HOLD["Hold for an approver<br/>R10 money, R11 portal write"]
        IGN["Ignore (R16)<br/>no reply, record only"]
        RULES --> SOPA & TKT & ASK & HOLD & IGN
      end
      PLAN -- "Plan, or none" --> RULES
    end
    READ --> GROUND -- "evidence" --> DECIDE
  end

  subgraph AP["Approval path"]
    direction TB
    AP1["Sender listed in<br/>config/approvers.yaml?<br/>(or the UI inbox)"]
    AP2["Exactly once:<br/>one DB transaction,<br/>portal write with<br/>an Idempotency-Key"]
    AP1 --> AP2
  end

  subgraph R4["4 · Guard gate: every outgoing message"]
    direction LR
    GUARD["Reply guard<br/>Qwen3Guard-Gen-4B<br/>+ language, PII, promise,<br/>ID-echo, grounding"]
    SAFE["Fail closed<br/>R12 / R13 safe template<br/>+ ticket, guarded again"]
    BLOCK["Block<br/>nothing is sent"]
    SEND["Send in the sender's<br/>language, quoting them<br/>(idempotent outbox)"]
    REC["DecisionRecord JSON<br/>+ SIE trace and ledger"]
    GUARD -- "pass" --> SEND
    GUARD -- "fail" --> SAFE
    SAFE -- "pass" --> SEND
    SAFE -- "fails again" --> BLOCK
    SEND --> REC
    BLOCK --> REC
  end

  R1 -- "no: a support report" --> MID
  R1 -- "yes" --> AP
  MID -- "reply draft" --> R4
  AP -- "result notice" --> R4

  subgraph LEG["Legend"]
    direction LR
    L1["SIE model call"]
    L2["Deterministic code"]
    L3["LLM proposes only"]
    L4["Code decides"]
    L5["Human approver"]
    L6["Guard gate"]
    L1 ~~~ L2 ~~~ L3 ~~~ L4 ~~~ L5 ~~~ L6
  end
  R4 ~~~ LEG

  classDef code fill:#eef2f7,stroke:#64748b,color:#0f172a
  classDef sie fill:#dbeafe,stroke:#2563eb,color:#0b1f44
  classDef llm fill:#ffedd5,stroke:#ea580c,color:#431407,stroke-width:2px
  classDef decide fill:#dcfce7,stroke:#16a34a,color:#052e16,stroke-width:3px
  classDef human fill:#fef9c3,stroke:#ca8a04,color:#422006
  classDef gate fill:#dbeafe,stroke:#1e3a8a,color:#0b1f44,stroke-width:3px
  classDef src fill:#ffffff,stroke:#0f172a,color:#0f172a
  class WA src
  class HOOK,DEDUPE,THREAD,BURST,CLAIM,APPQ,LANG,MATCH,TH,PORTAL,NOGUESS,EVID,SOPA,TKT,ASK,IGN,SAFE,BLOCK,SEND,REC,L2 code
  class NORM,PII,PAR,L1 sie
  class PLAN,L3 llm
  class RULES,L4 decide
  class AP1,AP2,HOLD,L5 human
  class GUARD,L6 gate
```

Notes on the order, from `app/agent/pipeline.py` (`Pipeline._run`):

- Entity extraction, classification (three Decide calls: kind, module, urgency), the injection shield (a fourth Decide
  call plus a regex floor), error-code matching and SOP retrieval run **in parallel**, right after PII masking and
  before matching. Matching, the portal read and the open-ticket lookup come after.
- The planner sees the finished evidence and may call up to four read-only tools (`search_sop`, `lookup_vehicle`,
  `lookup_driver`, `get_error_code`, `find_open_tickets`). It cannot write anywhere: portal writes exist only in
  `ApprovalService._execute`, after an approver says yes.
- The rule table runs in a fixed order (`app/policy/rules.py`): R00, R16 for a bare injection, R10, R11, a tie-break
  that lets planner and evidence settle an unsure classifier toward a low-risk action, R01-R03, R05, R04, R09, R15, R08,
  R06/R07, R16. R14 only flags; R12 and R13 apply after the guard.
- Side effects (ticket create or merge, the pending action) happen before the reply is composed and are idempotent.
  Ticket replies and questions are fixed templates in English, Latin-script Hindi or Devanagari; planner text is sent
  only for SOP answers.
- One `DecisionRecord` JSON per incident, with the rule id, the numbers behind it, every SIE call (model, method,
  latency, request id, credits) and timings. Every SIE call goes through `TracedSIE` (`FakeSIE` offline), which writes
  one trace event per call and keeps a per-model ledger (`GET /api/sie/ledger`).

## Held-invoice approval

Demo case D5: a field agent asks for a ₹18,500 maintenance invoice to be approved; an approver listed in
`config/approvers.yaml` approves it by quoting the held notice. The portal write runs inside one SQLite
`BEGIN IMMEDIATE` transaction with the stored Idempotency-Key, so a repeated or concurrent approval finds the row decided
and never writes twice.

```mermaid
sequenceDiagram
  %% Held-invoice approval path (demo case D5). Source for docs/architecture.md and approval.svg/png.
  %% Re-render: uv run python docs/diagrams/render.py
  autonumber
  actor FA as Field agent
  participant WA as WhatsApp group (simulator)
  participant GD as GaadiDesk worker
  participant PA as pending_actions (SQLite)
  actor OP as Ops approver
  participant FP as Mock Fleet Portal

  FA->>WA: invoice PDF + "MH12QW4471 ka maintenance invoice ₹18,500 approve kar do"
  WA->>GD: webhook, dedupe on wamid, burst buffer, worker
  Note over GD: planner proposes approve_maintenance_invoice,<br/>rule R10 (money) holds it<br/>(R11 holds portal writes the same way)
  GD->>PA: hold(): PENDING, key = hash(incident, type, target)
  GD->>WA: held notice with Ref act_... (through the guard)
  alt in chat
    OP->>WA: "approve WO-311", quoting the held notice
    WA->>GD: webhook, dedupe, burst buffer, worker
    Note over GD: approve or reject words + quoted notice,<br/>sender listed in config/approvers.yaml
  else in the ops UI
    OP->>GD: POST /api/approvals/ID/approve
  end
  GD->>PA: BEGIN IMMEDIATE: still PENDING? set APPROVED
  GD->>FP: approve_work_order(WO-311, Idempotency-Key)
  FP-->>GD: result (a repeated key returns the first result)
  GD->>PA: EXECUTED or FAILED + audit row, COMMIT
  GD->>WA: result notice in the report's language, quoting (through the guard)
  Note over GD: held incident closed<br/>(chat: DecisionRecord APPROVAL_CHAT)
  opt the same approval again, or a second approver
    OP->>WA: "approve" again
    WA->>GD: webhook, dedupe, burst buffer, worker
    GD->>PA: no longer PENDING: AlreadyDecided
    GD->>WA: "already decided" notice, no second portal write
  end
```

- A sender who is not listed gets the `not_approver` notice and nothing executes. A portal error marks the action
  `FAILED`, never half done.
- Money actions without a portal endpoint (reimbursement, waiver, payout, deposit) are recorded as approved and
  simulated; money is never moved.
- The diagrams draw the intended design, in which the guard checks every outgoing message, approval results included.
  Safety fixes on this path are being finished and verified: [[PENDING: safety fixes]]

## Stages, files, SIE models and fallbacks

| Stage | File | SIE model + method | Fallback |
|---|---|---|---|
| Webhook in | `app/channels/webhook.py`, `app/channels/whatsapp_cloud.py` | none | bad signature: 401; unparsable body: 200 plus a dead-letter row |
| Dedupe, thread, burst buffer | `app/conversation/service.py` | none | duplicate wamid dropped (audit `R00_DUPLICATE`); incidents stuck in PROCESSING are re-queued (`recover_stuck`) |
| Worker, approval check | `app/main.py` (`Worker`), `app/agent/pipeline.py` (`_approval_path`) | none | after 3 failures `fail_safe`: ticket to `pod-triage-humans` and the safe template; `SIEFatal` pauses the worker for 30 s |
| Read media | `app/ingest/normalise.py`, `ocr.py`, `pdf.py`, `asr.py` | `lightonai/LightOnOCR-3-4B` extract; `Qwen/Qwen3.8-27B-FP8` chat_completions (vision re-read when the OCR text has no ID or contains Devanagari); `docling:ocr` extract; `openai/whisper-large-v3-turbo` extract | OCR: the vision text alone; PDF: pypdfium2 text layer, then LightOnOCR per page; voice: ffmpeg to WAV, one retry. An empty read leaves no ID, so R01 asks |
| Language and script | `app/ingest/lang.py`, `config/languages.yaml` | none (lexicon and Devanagari ratio) | `other` is answered in English |
| Mask PII | `app/ingest/redact.py`, `Pipeline._redact` | `superlinked/pii-redact` extract | the regex masker is primary; a model error adds nothing |
| Entities | `app/sie/entities.py`, `app/matching/plate_regex.py` | `fastino/gliner2-large-v1` extract | regex only; HTTP 500 "conserved billing settlement" means nothing found |
| Classify, injection shield | `app/sie/classify.py` | `fastino/GLiNER2.5-Decide` extract, 3 calls (kind, module, urgency) and 1 shield call | `knowledgator/gliclass-instruct-large-v1.0`, then kind `unclear` (R04 asks); the shield keeps its regex floor |
| Error codes | `app/matching/error_codes.py` | `BAAI/bge-m3` encode, `Qwen/Qwen3-Reranker-4B` score (only when no exact code is found) | exact code by regex; on failure no code |
| SOP retrieval | `app/kb/search.py`, `app/kb/index.py` | `BAAI/bge-m3` encode (dense and sparse), `Qwen/Qwen3-Reranker-4B` score | dense order with a stricter bar (`tau_dense` 0.60); search failure: no SOP, so a how-to goes to R07 handoff |
| Match | `app/matching/plates.py`, `weighted_lev.py`, `drivers.py` | none for plates and DP ids; driver names: `BAAI/bge-m3` encode, `Qwen/Qwen3-Reranker-4B` score | below the thresholds in `config/rules.yaml`: `ambiguous` or `no_match`, then ask; IDs heard in a voice note are capped at `ambiguous` |
| Portal state | `app/clients/portal.py` (`snapshot`) | none | `{"available": false}`; triage continues without portal facts |
| Signals, dedupe candidates | `app/policy/money.py`, `app/policy/dedupe.py`, `Pipeline._open_tickets` | `BAAI/bge-m3` encode (similarity to open tickets) | the exact dedupe key only |
| Planner | `app/agent/planner.py`, `tools_impl.py`, `prompts.py` | `Qwen/Qwen3.8-27B-FP8` chat_completions with tools (at most 4 read-only calls, 90 s) | no plan: the rules act alone with templates. The Claude path (`PLANNER_PROVIDER=anthropic`) is implemented but was never run |
| Rules | `app/policy/rules.py`, `app/policy/portal_write.py`, `config/rules.yaml` | none | always returns a decision |
| Act | `Pipeline._deliver`, `Pipeline._ticket`, `app/clients/ticketing.py`, `ApprovalService.hold` | `BAAI/bge-m3` encode (ticket vector cache) | idempotency keys on ticket, hold and outbox; an error re-runs the incident, then `fail_safe` |
| Compose | `Pipeline._compose`, `app/policy/templates.py` | `Qwen/Qwen3.8-27B-FP8` again when the rules changed the action (`regenerate:` hint) | SOP answer: the cited passage itself; everything else: fixed templates |
| Guard | `app/policy/reply_guard.py` (verdict call in `app/sie/client.py`) | `Qwen/Qwen3Guard-Gen-4B` chat_completions | fails closed: R12 or R13, safe template and a ticket, then block. Guard unreachable on a fixed template whose own checks pass: sent and flagged `guard.unavailable_template_sent` |
| Send | `ConversationService.send_reply`, `WhatsAppCloudAdapter.send_text` | none | retries; `reply_failed` in the record |
| Record and trace | `Pipeline._record`, `app/agent/trace.py`, `TracedSIE` | every call above, one trace event each | tracing never blocks a decision |
| Approval | `app/policy/approvals.py`, `Pipeline._approval_path`, `/api/approvals/*` in `app/main.py` | none | not an approver: refused; already decided: `already_decided` notice; portal error: `FAILED` |

## Where the SIE credits go

Computed from `eval/results/latest/full.json` (the `full` arm on the 60 development messages): the sum of
`items[*].credits` equals the `sie_ledger` total, 13,544 credits for 832 calls, so about 226 credits and 14 calls per
message. End-to-end latency p50 14.6 s, p95 29.8 s (`summary.latency_ms`).

| Model | Calls | Credits | Share |
|---|---:|---:|---:|
| `Qwen/Qwen3.8-27B-FP8` (planner rounds; 2 of the calls were OCR re-reads) | 113 | 10,829 | 80.0% |
| `Qwen/Qwen3-Reranker-4B` | 127 | 1,136 | 8.4% |
| `fastino/GLiNER2.5-Decide` | 240 | 761 | 5.6% |
| `docling:ocr` | 2 | 372 | 2.7% |
| `BAAI/bge-m3` | 169 | 169 | 1.2% |
| `Qwen/Qwen3Guard-Gen-4B` | 58 | 96 | 0.7% |
| `fastino/gliner2-large-v1` | 60 | 66 | 0.5% |
| `superlinked/pii-redact` | 60 | 64 | 0.5% |
| `lightonai/LightOnOCR-3-4B` | 2 | 28 | 0.2% |
| `openai/whisper-large-v3-turbo` | 1 | 23 | 0.2% |
| **Total** | **832** | **13,544** | **100%** |

The specialised models that do most of the steps cost little; the planner is the expensive part, and the guard plus
the PII model are about 1%.

## Re-rendering

```bash
uv run python docs/diagrams/render.py              # architecture.svg/.png, approval.svg/.png, architecture-slide.png
uv run python docs/diagrams/render.py architecture.mmd
```

The renderer drives a headless Chromium through Playwright (a dev dependency) and loads Mermaid 11 from jsDelivr, so it
needs network. Theme and spacing are in `docs/diagrams/mermaid-config.json`. After editing a `.mmd` file, paste it into
the matching block above so GitHub shows the same diagram.
