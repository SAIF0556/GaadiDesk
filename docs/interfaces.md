# Cross-package interfaces (FROZEN in wave 0)

The build spec (artifact "WhatsApp support agent build spec") is the authority for behaviour. This file freezes the
function signatures where packages meet, so work packages can be built in parallel against each other. If you must
deviate, keep the signature and tell the lead. All types are in `app/contracts/schemas.py`.

Conventions: Python 3.12+, type hints, no global state except `get_settings()` and one `TracedSIE`/`FakeSIE` per
process. Every SIE call goes through the object passed in as `sie` (`TracedSIE` or `FakeSIE`, same methods:
`encode, score, extract, chat, generate, guard_verdict, snapshot`; all take keyword-only `step` and `trace_id`).
Items passed to SIE are `sie_sdk.types.Item` dicts. Tests run offline with `FakeSIE`; real calls only under
`@pytest.mark.live`. Unit tests live in `tests/unit/<package>/`.

Verified SIE response shapes (Serverless, 5 Dec 2026):
- `extract(gliner2-large-v1, Item(id,text), labels=[...], options={"threshold":0.4})` ->
  `{"entities":[{"text","label","score","start","end"}], "request":{"id","credits_debited",...}}`
- `extract(fastino/GLiNER2.5-Decide, Item, output_schema={q:{type:"choice",instructions,criteria:{k:desc}}}, options={"overflow_policy":"truncate_text"})` ->
  `{"data":{q:{"type":"choice","choice":k,"probabilities":{k:p},"confidence":c}}}`
- `generate(tencent/Hy-MT2-1.8B, prompt, max_new_tokens)` -> `{"text":...}`; prompt: "Translate the following segment into English, without additional explanation.\n\n<text>\n"
- `extract(superlinked/pii-redact, Item)` -> `{"entities":[{"text","label","score","start","end"}]}`
- `score(model, query_item, items)` -> `{"scores":[{"item_id","score","rank"?}]}` ; `item_id` is the item's `id` or `item-<i>`.
- `encode(bge-m3, items, output_types=["dense","sparse"])` -> list of dicts with `dense` (1024 floats) and `sparse` (shape: probe once).
- `chat(model, messages, ...)` -> `{"choices":[{"message":{"content", "tool_calls"?}}]}` (OpenAI style).
- Tranche (the earlier project, ../Tranche/tranche/sie.py) has working Whisper/LightOnOCR/docling/reranker calls: copy the
  call shapes (`audio={"data":bytes,"format":"wav"}`, `images=[png_bytes]` -> entity label "markdown",
  `document={"data":bytes,"format":"pdf"}` with model `docling:ocr` for scans).

## WP2 ingest (`app/ingest/`)
- `lang.py`: `detect_language(text: str) -> Lang`, `devanagari_ratio(text) -> float` (rules + lexicon from `config/languages.yaml`).
- `redact.py`: `mask(text: str) -> str`, `find_pii(text) -> list[tuple[str, str]]` (kind, value), `contains_pii(text) -> bool`.
  Regex + Verhoeff for Aadhaar, PAN, DL, mobile, bank a/c, IFSC. Plates and DP ids are NOT masked. Optional pii-redact probe.
- `spoken_numbers.py`: `normalise_spoken(text: str) -> str` ("DL one C A B double two three four" -> "DL1CAB2234").
- `ocr.py`: `ocr_image(sie, data: bytes, *, trace_id: str, name: str = "img") -> tuple[str, str]`  -> (text, model_id).
- `pdf.py`: `read_pdf(sie, data: bytes, *, trace_id: str, name: str = "doc") -> tuple[str, str]`.
- `asr.py`: `transcribe(sie, data: bytes, fmt: str, *, trace_id: str, name: str = "voice") -> tuple[str, str]`.
- `normalise.py`: `build_blocks(sie, messages: list[InboundMessage], *, trace_id: str, load_bytes: Callable[[MediaAsset], bytes]) -> tuple[list[TextBlock], list[str], list[MediaAsset]]`
  = (blocks, degraded step names such as "ocr", media assets with derived_text/derive_status filled). Text and captions
  become blocks; images/pdf/voice go through the readers above (parallel, max 4); failures degrade, never raise.

## WP3 SIE layer (`app/sie/`)
- `client.py` (done), `fake.py` (extend with fixture loading, `scripts/record_sie_fixtures.py`).
- `entities.py`: `extract_entities(sie, blocks: list[TextBlock], *, trace_id: str) -> tuple[list[ExtractedEntity], list[str]]`
  Regex (from `app/matching/plate_regex.py`) is authority for plates, DP ids and error codes; gliner2 adds error
  messages, screen names and odd forms. Keep only spans that occur verbatim in their block. HTTP 500 "conserved billing
  settlement" = nothing found (TracedSIE `empty_ok_on_500=True`).
- `classify.py`: `classify(sie, text: str, *, modules_cfg: dict, thresholds: dict, trace_id: str, arm: str = "full", gloss: str | None = None) -> Classification`
  and `shield(sie, text: str, *, trace_id: str) -> float` (P instructs-bot). One Decide call for issue_type + module + urgency,
  a separate one for the shield. Arm `no_decide` -> keyword rules. Arm `decide_on_gloss` -> classify original and the English
  gloss, max-pool probabilities. Fallback chain: Decide -> `knowledgator/gliclass-instruct-large-v1.0` -> kind `unclear`.
- `warmup.py`/`scripts/sie_warmup.py`, `scripts/list_sie_models.py`, `scripts/gen_readme_models.py`.

## WP4 matching (`app/matching/`)
- `plate_regex.py` (done by lead): `canonicalise`, `find_plates`, `find_dp_ids`, `find_error_codes`, `parse_plate`.
- `weighted_lev.py`: `weighted_distance(query: str, target: str, *, slot_aware: bool = True) -> tuple[float, list[str]]` (cost, reasons).
- `plates.py`: `PlateMatcher(catalogue: list[VehicleRec], thresholds: dict)`; `.match(query: str, *, origin_format: str = "text", arm: str = "full") -> MatchResult`.
  Algorithm per spec 10.1 (exact -> rapidfuzz + last-4 blocking -> weighted edit distance -> suffix mode -> decision in COST units).
  Arm `no_ocr_fix` uses plain Levenshtein (all costs 1.0). Voice-origin IDs are capped at `ambiguous` unless exact.
- `drivers.py`: `match_driver_id(query: str, known: dict[str, dict]) -> MatchResult`;
  `match_driver_name(sie, query: str, candidates: list[dict], *, hub: str | None, trace_id: str) -> MatchResult`.
- `error_codes.py`: `ErrorCodeMatcher(catalogue: list[ErrorCodeRec])`; `.match(sie, text: str, *, trace_id: str, arm: str = "full") -> list[dict]`
  returning `{"code","title","kind_hint","sop","module","source":"exact"|"semantic","score"}` (exact `[A-Z]{3,4}-\d{3}` first, else
  bge-m3 + reranker over titles with abstention; arm `no_rerank` skips the reranker).

## WP5 mocks and clients
- `mocks/main.py` exposes `app` (FastAPI, :8100) with `/portal/*` and `/ticketing/*` exactly as spec section 8.2/8.3.
  `python -m mocks.data.seed` (deterministic, `random.Random(42)`) writes `mocks/portal.db` and `mocks/ticketing.db`.
  Demo plates fixed per spec 10.2. Write endpoints require `Idempotency-Key` and are logged in `/portal/audit`.
- `app/clients/portal.py`: `PortalClient(base_url: str | None = None)` with `catalogue() -> list[VehicleRec]`, `vehicle(reg) -> dict | None`,
  `search_vehicles(q, limit=10) -> list[dict]`, `driver(dp_id) -> dict | None`, `drivers(name=None, hub=None) -> list[dict]`,
  `assignments(vehicle=None, driver=None, active=True) -> list[dict]`, `work_orders(vehicle=None, status=None) -> list[dict]`,
  `onboarding(dp_id) -> dict | None`, `documents(vehicle=None, driver=None) -> list[dict]`, `error_codes() -> list[ErrorCodeRec]`,
  `error_code(code) -> ErrorCodeRec | None`, `audit() -> list[dict]`,
  writes (approval only): `assign(vehicle, dp_id, idempotency_key)`, `approve_work_order(wo_id, idempotency_key)`,
  `deactivate_driver(dp_id, idempotency_key)`, `deactivate_vehicle(reg, idempotency_key)`,
  and `snapshot(vehicle: str | None = None, dp_id: str | None = None) -> dict` aggregating status, active assignment, open work orders,
  onboarding, documents and the assigned driver's status; `{"available": False}` when the portal is down (2 s timeouts, parallel).
- `app/clients/ticketing.py`: `TicketingClient(base_url=None)`: `create(ticket: Ticket, idempotency_key: str) -> tuple[Ticket, bool]` (ticket, deduped),
  `list(pod=None, status=None, dedupe_key=None) -> list[Ticket]`, `comment(ticket_id, author, body_masked, evidence=None) -> Ticket`,
  `patch(ticket_id, status) -> Ticket`, `pods() -> list[dict]`.

## WP6 knowledge base (`app/kb/`, `data/sops/`)
- `KnowledgeBase(sie, *, sops_dir: str, index_dir: str, thresholds: dict)`; `.load()` (chunk + encode with content-hash cache),
  `.search(query: str, k: int = 3, module: str | None = None, rerank: bool = True, *, trace_id: str) -> list[SOPHit]`,
  `.answerable(hits: list[SOPHit]) -> bool` (top rerank >= tau_sop and top-third >= delta_sop), `.get_chunk(chunk_id) -> SOPHit | None`.
  15 placeholder SOPs per spec 10.4 with a final `## Quick answer (Hinglish)` section; chunk ids like `SOP-ASN-02#3`.

## WP7 policy (`app/policy/`)
- `money.py`: `money_signal(text: str, proposed: ProposedPortalAction | None = None, module_is_money: bool = False) -> bool`.
- `risk.py`: `tier_for(action_type: str) -> RiskTier`.
- `rules.py`: `RuleEngine(rules_cfg: dict, modules_cfg: dict)`; `.decide(ev: Evidence, plan: Plan | None) -> Decision`. Evaluates R00-R16 in
  `config/rules.yaml` order, first match wins; `plan=None` allowed; sets `overrode_planner`; fills explanation templates with real numbers.
- `templates.py`: `render(kind: str, lang: Lang | str, **slots) -> str` for kinds `ask_vehicle, ask_confirm, no_match, ask_description, held, rejected, approved, ticket_added, safe_fallback, handoff, sop_missing`
  in en / hi-Latn / hi-Deva.
- `reply_guard.py`: `ReplyGuard(sie)`; `.check(text: str, *, language: Lang, ev: Evidence, action: Action, cited: list[SOPHit], trace_id: str) -> GuardResult`
  (Qwen3Guard must say Safe; language, PII, ID-echo, promise, grounding checks; any failure -> not passed).
- `approvals.py`: `ApprovalService(db, portal: PortalClient, approvers_cfg: dict, on_event: Callable[[str, PendingAction], None] | None = None)`;
  `.hold(incident_id, proposed: ProposedPortalAction, rule_id: str, explanation: str) -> PendingAction`;
  `.approve(action_id, approver_id, note=None) -> PendingAction` (exactly once in one transaction; raises `NotApprover`, `AlreadyDecided`);
  `.reject(action_id, approver_id, reason=None) -> PendingAction`; `.list(status=None) -> list[PendingAction]`; `.get(action_id)`.
- `audit.py`: `log_audit(db, actor: str, event: str, ref_id: str, payload: dict) -> None`.
- `dedupe.py`: `dedupe_key(module: str, entity: str, error_code: str | None) -> str`.

## WP1 channel and conversation (`app/channels/`, `app/conversation/`, `tools/whatsapp-sim/`)
- `WhatsAppCloudAdapter(settings=None)` implements `ChannelAdapter` (HMAC on raw body, Cloud API envelope parsing for
  text/image/document/audio/reaction/edit/group, `context.id`, BSUID-first identity, send/reply/react/media, two-step media download).
- `app/channels/webhook.py`: `make_webhook_router(adapter, service) -> fastapi.APIRouter` with GET verify and POST (200 fast, 401 on bad signature).
- `ConversationService(db, adapter, settings=None)` in `app/conversation/service.py` should provide:
  `ingest(events) -> list[str]` (dedupe, persist, thread, burst; returns incident ids touched), `due_incidents(now=None) -> list[str]`,
  `claim(incident_id) -> bool`, `incident(incident_id) -> dict`, `messages(incident_id) -> list[InboundMessage]`,
  `load_media(asset: MediaAsset) -> bytes`, `save_output(incident_id, state, obj)` / `load_output(incident_id, state)`,
  `mark_awaiting(incident_id, slot, question_wamid)`, `mark_held(incident_id)`, `close(incident_id)`, `bump_attempts(incident_id) -> int`,
  `send_reply(incident_id, text, *, quote_wamid, kind) -> str` (idempotent outbox), `react(incident_id, wamid, emoji)`,
  `resume_info(incident_id) -> dict | None` (slot and original entities when this incident resumed a clarification).
  Document the final API in `docs/conversation_api.md`.
- `tools/whatsapp-sim/` is OUR stand-in for the simulator described in spec section 11.1 (the real one is not on this machine).
  Package `whatsapp_sim` (`python -m whatsapp_sim`, :8090): chat UI, scenario replay, signed webhooks to `AGENT_WEBHOOK_URL`, mock Graph API
  (`POST /v26.0/{pid}/messages`, `POST /v26.0/{pid}/media`, `GET /v26.0/{media_id}`, `GET /media/{id}`), sent/delivered/read statuses,
  chaos toggles (duplicate, out-of-order, delayed), `GET /webhooks/verify-test`, `GET /api/export.jsonl`.

## Scenario file format (simulator and eval, `samples/*.json`)
```json
{"name": "demo", "chat": {"id": "120363000000000001@g.us", "name": "Fleet Portal Support"},
 "personas": {"ravi": {"name": "Ravi (Pune field)", "phone": "919800000011", "bsuid": "IN.RAVI0001", "role": "field_agent"}},
 "messages": [
  {"id": "m1", "at": 0, "from": "ravi", "type": "text", "text": "MH01EW6115 assign nahi ho rahi", "reply_to": null,
   "expect": {"ids": ["MH01EW6115"], "kind": "bug", "module": "assignment", "language": "hi-Latn", "action": "raise_ticket",
              "match_status": "matched", "sop_id": null, "notes": ""}},
  {"id": "m2", "at": 20, "from": "ravi", "type": "image", "file": "media/d1_asn409.png", "caption": "ye dekho", "reply_to": null},
  {"id": "m3", "at": 40, "from": "imran", "type": "audio", "file": "media/d3_voice.ogg", "reply_to": "bot:1"},
  {"id": "m4", "at": 50, "from": "neha", "type": "text", "text": "approve WO-311", "reply_to": "bot:2"}]}
```
`at` is seconds from start. `type` is text | image | document | audio | reaction. `reply_to` is a scenario message id, or `bot:<n>`
for the n-th bot reply in the chat (1-based). `file` paths are relative to the scenario file. Unknown `expect` keys must be preserved.
