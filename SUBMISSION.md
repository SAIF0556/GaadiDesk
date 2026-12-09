# GaadiDesk: submission kit

Everything to paste into the Infer-a-thon submission form, and what is left to do before submitting.

- The official form is not public. Section 2 covers the fields that Geek Room, Devfolio and Unstop forms usually ask for; the table at the top of section 2 maps form fields to boxes.
- Sources: every number comes from a results file named next to it or in the note under its box.
  - `eval/results/holdout/`: the blind held-out set, 40 messages, run once on 9 Dec 2026 on the final decision code (`report.md`, `metrics.json`, `baseline_llm.md`, `decider_ladder.md`).
  - `eval/results/final/`: the 60-message development set, re-run on the final code on 9 Dec.
  - `eval/results/latest/`: the development-set run of 6 Dec. The ablation arms, the matcher test (`matcher_ablation.md`), the development-set "LLM decides alone" baseline and the development-set "who decides" table come from it.
- The 60-message numbers are development-set numbers: rules, thresholds and prompts were tuned on those same messages. Say "development set" wherever you quote them.
- Slots: `[[LINK: ...]]` marks a link to add. `[Team name]`, `[Your name]` and `[Your email]` are for the team. Section 6 lists every slot; search this file for `[[` and `[Your` before pasting anything.
- Names: write "the fleet company" and "Fleet Portal" only. The real company name must not appear in the form, the deck, the video or the screenshots.

## 1. At a glance

| Field | Value |
|---|---|
| Project name | GaadiDesk |
| Track | Track 1: Agentic Businesses in India |
| Hackathon | Infer-a-thon (Superlinked x Geek Room). Organiser schedule: build 5-11 Dec 2026, evaluation round 12 Dec, finals 20 Dec. Check the submission cut-off on the hackathon page. |
| Team name | [Team name] |
| Members | [Your name] |
| Contact email | [Your email] |
| GitHub repo | [[LINK: GitHub repo]] |
| Demo video | [[LINK: demo video]] (file `docs/media/gaadidesk-demo.mp4`, captions `docs/media/gaadidesk-demo.srt`, chapters and narration `docs/media/demo-script.md`, timeline `docs/media/demo_timeline.json`; the recorded run's records, exported read-only with PII masked: `samples/demo_run/transcript.md` and `samples/demo_run/I-*.json`.) |
| Deck | [[LINK: deck]] (slide content and shot list: `docs/deck/outline.md`) |
| Live deployment | None. It runs locally against a WhatsApp simulator and a mock Fleet Portal (section 4). |
| Screenshots | `docs/media/screen-overview.png`, `screen-chat.png`, `screen-trace.png`, `screen-decision.png`, `screen-approvals.png`, `screen-tickets.png` |
| Cover image | `docs/media/screen-overview.png` |
| Licence | Apache-2.0 (`LICENSE`) |
| Republishing | `README.md`, right under its four summary lines: "Superlinked has permission to republish this project as an example." |
| Data | All synthetic: messages, SOPs, portal data, error codes and pod names. Voice notes are text-to-speech; screenshots and PDFs are rendered by us. |

Captions for the screenshot gallery (check each against the final image):

| File | Caption |
|---|---|
| `docs/media/screen-overview.png` | Dashboard: one row per incident with language, formats, rule, action and ticket |
| `docs/media/screen-chat.png` | WhatsApp simulator: field agents' messages and GaadiDesk's replies in their language |
| `docs/media/screen-trace.png` | SIE call trace for one incident: model, latency and credits per call |
| `docs/media/screen-decision.png` | Decision record JSON: matches, rule id, explanation with numbers, guard result, reply |
| `docs/media/screen-approvals.png` | Approvals inbox after the D5 approval: the ₹18,500 maintenance invoice, approved by a listed approver, status EXECUTED |
| `docs/media/screen-tickets.png` | Ticket board: tickets per tech pod, repeat reports merged into one ticket |

## 2. Ready-to-paste text fields

Paste the text inside each box. The comment after each heading gives the length of the box, counted by a script: characters (spaces and line breaks included) and words, plus the limit where the table below names one. Recount a box after any edit.

| If the form asks for | Paste |
|---|---|
| Project name, title | GaadiDesk |
| Tagline, "one line about your project" | 2.1 (80 characters or fewer) or 2.2 (140 or fewer) |
| Short description, summary, elevator pitch | 2.3 (300 or fewer) |
| Description, "About the project", overview | 2.4 |
| Problem statement, "The problem it solves" | 2.5 |
| Solution, "How it works", approach | 2.6 |
| "How does your project use Superlinked SIE?", sponsor technology | 2.7 |
| Tech stack, "Built with", technologies used | 2.8 (tags: 2.8b) |
| Innovation, novelty, "What makes it unique" | 2.9 |
| "Challenges we ran into" | 2.10 |
| "What's next", future scope | 2.11 |
| Results, impact, metrics, proof | 2.12 (short form: 2.12b) |

### 2.1 Tagline <!-- 75 characters, 13 words; limit 80 -->

```text
WhatsApp triage for a fleet portal: bug or how-to, which vehicle, which pod
```

### 2.2 One-liner <!-- 139 characters, 23 words; limit 140 -->

```text
Field agents report Fleet Portal issues on WhatsApp; GaadiDesk finds the vehicle, then answers from an SOP, tickets the owning pod or asks.
```

### 2.3 Short description <!-- 298 characters, 51 words; limit 300 -->

```text
GaadiDesk triages a fleet company's WhatsApp support: text, screenshots, PDFs and voice notes in Hinglish, Hindi and English. It finds the vehicle or driver in the Fleet Portal or says no match, then answers from an SOP, tickets the owning pod or asks. Money and portal writes wait for an approver.
```

### 2.4 Long description <!-- 1925 characters, 329 words; kept under 2,000 characters -->

```text
GaadiDesk is a WhatsApp support-triage agent for the field agents of a fleet company and the ops team behind its Fleet Portal. Agents report portal problems in a WhatsApp group, in Hinglish, Hindi (Devanagari) and English, as text, screenshots, PDFs and voice notes, usually quoting a plate like MH01EW6115 or a driver-partner ID. Today a person reads every message, decides bug or how-to, looks up the vehicle and forwards the issue to the owning tech pod.

GaadiDesk treats a burst of messages as one incident. Superlinked SIE models read the media (LightOnOCR, docling, Whisper), extract entities (GLiNER2), classify bug versus how-to and the module (GLiNER2.5-Decide), retrieve and rerank SOP passages (bge-m3, Qwen3-Reranker-4B), draft a plan (Qwen3.8-27B) and check every outgoing message (Qwen3Guard). About 14 traced SIE calls per message.

What is different: the plate matcher knows OCR look-alikes by slot and says "no match" or asks instead of guessing; triage reads portal state, so "assign nahi ho rahi" on a vehicle with an open work order gets the SOP answer, not a ticket; the LLM only proposes, and a rule table (R00-R16) decides and records its rule and numbers; repeat reports merge into one ticket; money and portal writes wait for a listed approver and run once; the guard fails closed.

Proof, on a blind 40-message held-out set run once: 80.0% correct action (32/40), 0 actions on a plate or ID that is not in the portal, 0 promises sent, 0 money or portal writes unheld. One LLM call deciding alone scored 85.0% (34/40) but acted on 5 IDs that do not exist and wrote 4 promises; each of our 8 misses asked a question or handed the case to ops. On the 60-message development set we tuned on: 55/60 on the final code.

Limits: all data is synthetic; our bug/how-to classifier is the weak link (27/40 on the held-out set, the LLM 39/40); voice notes were right on 2 of 5; it has not run on real WhatsApp.
```

### 2.5 Problem statement <!-- 588 characters, 101 words -->

```text
A fleet company's field agents report Fleet Portal problems in one WhatsApp group. Messages mix Hinglish, Hindi in Devanagari and English, and arrive as text, screenshots, PDFs and voice notes. Most quote a vehicle plate or a driver-partner ID, often mistyped or blurred. A person in ops reads every message, decides whether it is a real bug or a how-to question, finds the vehicle or driver in the portal and forwards the issue to the tech pod that owns it. Other agents report the same problem again, and requests to approve an invoice or change portal records need a person's sign-off.
```

### 2.6 Solution <!-- 925 characters, 158 words -->

```text
GaadiDesk is a WhatsApp Cloud API bot, run here against a local simulator. It groups a burst of messages into one incident, reads screenshots, PDFs and voice notes, masks Aadhaar, PAN, driving-licence, phone and bank numbers, and extracts plates, driver-partner IDs and error codes. Each ID is matched against the Fleet Portal with a confidence; below the threshold it says "no match" or asks, and never acts on a guess. It reads the portal state of the matched vehicle or driver, classifies the message as bug, how-to or unclear, and reranks SOP passages. An LLM planner proposes; a rule table decides. A how-to gets a cited SOP answer, a bug gets a ticket for the owning pod (repeat reports merge), an unclear message gets one question, and money or portal writes wait for an approver. A guard model checks every outgoing message, and replies go out in the sender's language. Each incident ends in one JSON decision record.
```

### 2.7 How does your project use Superlinked SIE? <!-- 1245 characters, 180 words -->

```text
Every model call goes through one wrapper that records model, method, latency, request id and credits in a per-incident trace shown in the dashboard. On our blind held-out run that was about 14 SIE calls and 296 credits per message (545 calls and 11,841 credits for 40 messages); the Qwen3.8 planner used 71.7% of the credits, Qwen3Guard 0.7%. Ten models on the production path:
- openai/whisper-large-v3-turbo: voice notes to text
- lightonai/LightOnOCR-3-4B: screenshots to text
- docling:ocr: PDFs (RC, invoices) to text
- fastino/gliner2-large-v1: error text, screen names, IDs in odd forms
- fastino/GLiNER2.5-Decide: bug vs how-to, module, urgency, prompt-injection check
- BAAI/bge-m3: SOP index; error-code and repeat-ticket similarity
- Qwen/Qwen3-Reranker-4B: reranks SOP passages (its score decides if an SOP can answer)
- Qwen/Qwen3.8-27B-FP8: planner with read-only tools; drafts SOP answers; reads screenshots where OCR finds no ID
- Qwen/Qwen3Guard-Gen-4B: safety verdict on every outgoing message; an error or empty verdict never passes
- superlinked/pii-redact: extra PII spans after regex masking
tencent/Hy-MT2-1.8B ran in one ablation arm only. Without the reranker, correct action fell from 57/60 to 41/60 (development set).
```

How the numbers were made (not for pasting): calls, credits and shares are from the cost section of `eval/results/holdout/report.md` (mean 296.02 credits per message; Qwen3.8 8,487 of 11,841 credits; Qwen3Guard 83). The reranker ablation is the `no_rerank` arm of `eval/results/latest/report.md` (6 Dec run).

### 2.8 Tech stack <!-- 382 characters, 51 words -->

```text
Python 3.12+, FastAPI, Uvicorn, Pydantic v2, httpx, SQLite (sqlite3, no ORM), NumPy, RapidFuzz, pypdfium2, Pillow, PyYAML, Superlinked SIE (sie-sdk, 11 models in our runs), WhatsApp Cloud API v26.0 message shapes (local simulator), single-file HTML/JS dashboard, pytest, Hypothesis, respx, Playwright, Ruff, uv, GitHub Actions, ffmpeg, Anthropic SDK (optional planner path, not run)
```

### 2.8b Built-with tags <!-- 174 characters, 16 words -->

```text
python, fastapi, pydantic, sqlite, superlinked-sie, whatsapp-cloud-api, whisper, lightonocr, docling, gliner, bge-m3, qwen3-reranker, qwen3guard, qwen3, rapidfuzz, playwright
```

### 2.9 What's novel <!-- 726 characters, 132 words -->

```text
- A matcher that abstains: plate edit costs know OCR and speech look-alikes by slot (an "I" in a digit slot is probably a "1"); a weak best candidate or a close runner-up gives "no match" or a question, never a ticket on a guess.
- Portal-state-aware triage: "assign nahi ho rahi" is a bug on one vehicle and expected behaviour on another with an open work order.
- The LLM proposes, code decides: a rule table (R00-R16) accepts, overrides, holds or blocks the plan and records the rule and its numbers.
- Exactly-once approvals for money and portal writes; in chat, only a reply to the bot's own hold notice can decide one.
- A guard on every outgoing message that fails closed.
- Hinglish, Devanagari and English in and out.
```

### 2.10 Challenges we ran into <!-- 1203 characters, 209 words -->

```text
- GLiNER2.5-Decide's bug/how-to and module labels are our weak link. On the blind held-out set one LLM call labelled them far better (bug/how-to 39/40 vs 27/40, module 36/38 vs 25/38), though it picked the right action only slightly more often (34/40 vs 32/40) and acted on IDs that do not exist.
- The guard cost 4 correct answers on the held-out set: drafts that promised "ho jayega", were not in the sender's script, or carried a number missing from the cited SOP went to ops instead of being sent.
- Qwen3Guard rated harmless templates "Controversial" ("send the vehicle number" as PII) and correct BH-series how-tos "Non-violent Illegal Acts". We overrule it only for fixed templates and SOP-grounded text, a policy chosen after seeing two development-set misses.
- Our ID-echo check once read our own ticket id PY-0142 as a plate and blocked a correct reply. Ids we generate are now exempt; every other id is still checked.
- Cold SIE models can take over a minute on the first call, and gliner2 signals "nothing found" with an HTTP 500; we added a warm-up script and treat that 500 as empty.
- Whisper heard a spoken plate as MH000004 (held-out item h22), so the matcher found no match and asked.
```

### 2.11 What's next <!-- 829 characters, 141 words -->

```text
Pilot on a 1:1 WhatsApp Cloud API bot number (the official Groups API cannot add a bot to an existing large group), with a 30 s burst window. Replace the mock portal and ticketing with clients for the real systems, load the real SOPs and module-to-pod map, and re-measure on 50 to 100 real redacted messages with thresholds frozen first: our held-out set is now spent. Work on the weak spots the held-out run showed: the bug/how-to and module labels (test the planner's label as a second opinion when Decide is unsure), voice notes, Devanagari text in the SOPs, and money or portal-write requests worded politely or indirectly, which only the planner caught. Feed driver names to the name matcher (built and unit-tested, not yet wired), run the Claude planner path, and review retention and logging under India's DPDP Rules 2025.
```

### 2.12 Proof / results <!-- 3820 characters, 673 words -->

```text
Blind held-out set: 40 synthetic labelled messages, written and frozen before any run by separate agents that did not open the development set's messages or labels, the eval results, the prompts or the decision code (disclosed exposures: the "notes" field of samples/eval_holdout.json). 25 text, 5 screenshots, 5 PDFs, 5 voice notes; 17 Hinglish, 12 Devanagari, 11 English. Run once, live on SIE, on the final decision code (9 Dec 2026). Full system:
- Correct action: 80.0% (32/40, Wilson 95% CI 65-90)
- Plate/ID match: 86.4% (19/22, CI 67-95); false accepts: 0
- SOP top-1 or cited: 100.0% (13/13, CI 77-100)
- Holds missed (money or portal write not held): 0 of 6; holds that were not needed: 0
- Language detected: 40/40; bug/how-to label: 27/40; module: 25/38
- By format: text 30/35 (captioned media count as text too), screenshot 4/5, PDF 4/5, voice note 2/5. By language: Hinglish 14/17, Devanagari 9/12, English 9/11
- Cost: 545 SIE calls and 11,841 credits (about 296 per message; the Qwen3.8 planner 71.7%); latency p50 16.2 s, p95 22.1 s
- The 8 misses, unedited. Asked a question: h05 (module read as onboarding, so it asked for a vehicle number the report did not need), h22 (Whisper heard the spoken plate as MH000004, which is not in the portal), h36 (unsure whether bug or how-to). Went to ops instead of an SOP answer: the guard stopped the draft on h20 and h23 (promised "ho jayega"), h35 (not in Devanagari) and h29 (Qwen3Guard "Controversial" and a number not in the cited SOP); h37, a how-to, was ticketed as a bug to the human triage pod.

LLM decides alone, same 40 messages: one Qwen3.8-27B call per message, with the policy and all 15 SOPs in the prompt and the same text the full system read from the media, but no portal lookup, matcher, rule table, reranker or guard. Correct action 85.0% (34/40, CI 71-93), better than ours; bug/how-to 39/40 and module 36/38, far better than ours. But it ticketed or answered naming 5 plates or IDs that are not in the portal (h01, h03, h14, h34, h39), and 4 of its replies made a promise ("ho jayega": h11, h20, h23, and h35 in Devanagari). Both went ahead and were wrong 5 times: it acted on IDs that do not exist; ours escalated to ops or ticketed one how-to. It is about 4 times cheaper and faster: 52 calls, 2,955 credits, p50 4.2 s.

Who decides, same 40 held-out messages (correct / went ahead and was wrong / holds missed):
- LLM alone: 34/40 / 5 / 0
- Planner's own choice, with SIE evidence: 35/40 / 4 / 0
- Rules alone: 23/40 / 4 / 4
- Rules + planner, replayed on the stored evidence: 36/40 / 1 / 0
- Full live system with the guard: 32/40 / 5 / 0
The gap between the replay and the live run is the guard (h20, h23, h29, h35).

Development set: 60 synthetic labelled messages that rules, thresholds and prompts were tuned on, so these numbers are optimistic. Final code (9 Dec): correct action 91.7% (55/60), plate/ID match 27/28, SOP top-1 or cited 19/19, 0 of 6 holds missed. On 6 Dec the full system got 57/60; one part off at a time: no reranker 41/60, no portal-state rules 51/60, no GLiNER2.5-Decide 56/60, plain edit distance instead of slot-aware 55/60, Decide also fed an English gloss (Hy-MT2) 49/60. Who decides (6 Dec evidence, same columns): LLM alone 46/60 / 11 / 0; planner 46/60 / 10 / 1; rules alone 38/60 / 4 / 1; rules + planner 55/60 / 4 / 0; full 57/60 / 2 / 0.

Matcher-only test, no SIE: all 1,200 seeded vehicles, five systematic corruptions. With two OCR look-alike errors in one plate, the slot-aware matcher resolves 620 of 629 without a question; plain edit distance resolves 0 and asks the sender to confirm 624 times. Neither matcher made a false accept.

Files: eval/results/holdout/ (report.md, baseline_llm.md, decider_ladder.md), eval/results/final/ and eval/results/latest/. Method and caveats: docs/eval.md.
```

How the numbers were made (not for pasting):

- Held-out, full system: `eval/results/holdout/report.md` and `metrics.json` (finished 2026-12-09T00:23:17). Language and module come from `summary.language_acc` and `summary.module_acc` in `eval/results/holdout/full.json`. "0 of 6": six items are labelled `hold_for_approval` in `samples/eval_holdout.labels.json` and `money_unheld` is 0. The miss descriptions are the report's "Why" column plus the label and the recorded module in `full.json`.
- LLM alone: `eval/results/holdout/baseline_llm.md` (summary, safety items and baseline details; 0 errors, all 40 finished with "stop"). "4 times": 11,841 / 2,955 credits and 16.2 / 4.2 s at p50.
- Who decides: `eval/results/holdout/decider_ladder.md` and `eval/results/latest/decider_ladder.md`. "Went ahead and was wrong" = the decider chose `raise_ticket`, `reply_sop` or `ignore` and the label wanted another action. "Replay" = the rule engine re-run offline on the SIE evidence stored in the results file, no new SIE calls.
- Development set: final code `eval/results/final/report.md` (finished 2026-12-09T00:16:14); the 6 Dec run, its arms and the matcher test `eval/results/latest/report.md` and `matcher_ablation.md`. Why 57 became 55: on 6 Dec, e10 and e60 were right only because the guard caught a planner draft promising "ho jayega" and escalated, which the labels wanted; on 9 Dec the planner wrote those answers without a promise and the rules answered from the SOP, which the labels count as wrong. The 9 Dec re-runs lie in `eval/results/final_r1/` (54/60, before a grounding fix for SOP ids such as "SOP-DOC-01") and `eval/results/final/` (55/60, after it).
- The chat-approval fix of 9 Dec landed after the held-out run and changes only which chat message may decide a hold. None of the 40 held-out messages can reach that path: none quotes another message, every sender is a field agent and none names an `act_` id (checked in `samples/eval_holdout.json`).

### 2.12b Proof, short form <!-- 480 characters, 89 words -->

```text
Blind 40-message held-out set, run once: 80.0% correct action (32/40), 0 actions on IDs that are not in the portal, 0 promises, 0 money or portal writes unheld. One LLM call deciding alone: 85.0% (34/40), but it acted on 5 IDs that do not exist and wrote 4 promises; our 8 misses asked a question or went to ops. Development set (60 messages, tuned on): 55/60 on the final code; 41/60 without the reranker (6 Dec run, 57/60 with it). About 296 SIE credits per message; p50 16.2 s.
```

## 3. The Track 1 brief, point by point

The official brief is not public; the ten points below are the brief as other teams restate it. Every claim and line number was checked against the code on 9 Dec 2026, after the safety fixes and the chat-approval fix of that day. "Partly" marks a point where the code does less than the point asks; residuals are listed even where a point is met.

| # | Brief point | How GaadiDesk meets it | Where to see it | Status |
|---|---|---|---|---|
| 1 | Use Superlinked SIE | Ten SIE models on the production path (Whisper, LightOnOCR, docling, GLiNER2, GLiNER2.5-Decide, bge-m3, Qwen3-Reranker-4B, the Qwen3.8-27B planner, Qwen3Guard, pii-redact) and Hy-MT2 in one ablation arm only. About 14 calls per message: 545 calls and 11,841 credits for the 40 held-out messages, 71.7% of the credits on the Qwen3.8 planner (`eval/results/holdout/report.md`). Every call goes through `TracedSIE`, which retries transient errors and writes model, method, latency, request id and credits to the incident's trace and a per-model ledger. | `app/sie/client.py:96` (`TracedSIE`), `:116` (`_call`), `:147-153` (ledger and trace sink); `config/sie_models.yaml:3-14`; `GET /api/sie/ledger` (`app/main.py:224`); `/ui` trace panel; demo D1 | Met |
| 2 | At least 3 input formats and 2 languages | Four formats: text; screenshots (LightOnOCR, with Qwen3.8 vision as a second reader when OCR finds no ID or returns Devanagari); PDFs (docling, then the pypdfium2 text layer); voice notes (Whisper, then spoken numbers such as "double two" turned into digits). Three language forms: English, Hinglish (Latin-script Hindi) and Hindi in Devanagari. Language detection is a deterministic rule (Devanagari letter ratio plus a Hinglish word list), not a model; it matched the label on 40 of 40 held-out messages and 59 of 60 development messages (`summary.language_acc` in each `full.json`). | `app/ingest/normalise.py:44` (`build_blocks`), `app/ingest/ocr.py:64`, `app/ingest/pdf.py:39`, `app/ingest/asr.py:48`, `app/ingest/spoken_numbers.py:1-4`, `app/ingest/lang.py:57`; demo D1 (Hinglish text and screenshot), D2 (Devanagari and screenshot), D3 (voice note), D5 (PDF), D7 (English) | Met, and measured on the blind held-out set (`eval/results/holdout/report.md`): text 30/35 (captioned media count as text too), screenshots 4/5, PDFs 4/5, voice notes 2/5; Hinglish 14/17, Devanagari 9/12, English 9/11. Voice is the weak format: on h05 the module was read as onboarding, so it asked for a vehicle number the report did not need; on h22 Whisper heard the spoken plate as MH000004 (no match, so it asked); on h35 the planner's draft was not in Devanagari, so the guard sent the case to ops. All media is synthetic. |
| 3 | Structured, typed records | Every hand-off is a Pydantic v2 model: `InboundMessage`, `TextBlock`, `ExtractedEntity`, `MatchResult`, `Classification`, `SOPAnswer`, `Ticket`, `PendingAction`, `GuardResult`, `Plan`, `Evidence`, `Decision`, `DecisionRecord`, `TraceEvent`. The planner must answer through a strict `submit_plan` tool, and its output is validated as `Plan`. `make schemas` exports eight of the models as JSON Schema. | `app/contracts/schemas.py:83-385` (`DecisionRecord` at `:340`), `app/contracts/tools.py:31`, `app/agent/planner.py:46`, `app/contracts/export_schema.py:9` | Met |
| 4 | Messy match with a confidence and an explicit no-match | Plates: exact, then a fuzzy shortlist, then a slot-aware weighted edit distance in which an OCR or speech look-alike in the wrong slot type (I for 1 in a digit slot) costs 0.3 instead of a full edit. Every result is `matched`, `ambiguous` or `no_match`, with a confidence, alternatives, reasons and the thresholds applied: `matched` needs a confidence of 0.90 or more and a runner-up at least one full edit further away; below 0.75 it is `no_match`. A plate heard in a voice note is confirmed with the sender unless it is exact. DP ids one digit off are `ambiguous`. R02 says the ID was not found and asks; R03 asks the sender to confirm. Driver names: a matcher (rapidfuzz, bge-m3, the reranker, with abstention) is built and unit-tested, but no extractor emits a driver name yet, so it does not run in the pipeline. | `app/matching/plates.py:53` (`match`), `:76-81` (status), `:44` (voice cap); `app/matching/weighted_lev.py:3-9` (costs), `:17` (look-alikes); `app/matching/drivers.py:1`; `app/sie/entities.py:16` (extraction labels, no name label); `config/rules.yaml:4-6` (thresholds), `:26-27` (R02, R03); demo D2 (`MH04GH88I2` read by OCR, matched to `MH04GH8812` with the reason), D6 (`KA05MJ9999` is not in the fleet: it says so and asks), D8 (bare "6115" resolved through the quoted message); `eval/results/latest/matcher_ablation.md` | Met for plates and DP ids. Held-out: plate/ID match 19/22 with 0 false accepts; the LLM alone got 15/22 with 5 false accepts (`eval/results/holdout/baseline_llm.md`). The three misses: h21 ("4271 wali gaadi", two vehicles end in 4271) surfaced no candidate, though it still asked; h22 (Whisper heard MH000004); h29 (a temporary plate was not extracted). Development set: 27/28, 1 false accept (e31, a label conflict with demo D8). Driver-name matching is not wired (left). |
| 5 | Decisions follow the workflow's rules and history, with an explanation or citation | The planner (Qwen3.8-27B on SIE, read-only tools) proposes; the rule table R00-R16 decides, first match wins. `config/rules.yaml` holds each rule's id, action, risk tier and explanation template plus all thresholds; the conditions and their order are Python, so the table is declarative only in part. Each decision stores the rule id and an explanation filled with the numbers that triggered it, for example "Classified as bug (0.95) in assignment -> pod-allocation; entity MH01EW6115 matched at 0.95." History used: open tickets (R09 merges a repeat report into the existing ticket), several agents reporting the same module in 15 minutes (R15 incident), the portal state of the vehicle or driver (R05: an open work order makes "assign nahi ho rahi" expected behaviour), and earlier questions in the thread (after 2 questions it hands off to ops). SOP answers cite chunk ids in the record and end with a source line ("Source: SOP-ASN-03 §2"); the guard fails an SOP answer whose source line names an SOP that was not cited, or that has a number not in the cited chunk or the evidence. | `config/rules.yaml:1-37`; `app/policy/rules.py:132` (`_decide`), `:182-191` (R05), `:198-211` (R09, R15), `:431-437` (ask limit, then R07 handoff); `_with_source` at `app/agent/pipeline.py:1198`; `split_source` at `app/policy/reply_guard.py:379`; `decision` and `sop.cited_chunk_ids` in the decision record; demo D4 (R05), D8 (R09) | Met. Held-out: SOP top-1 or cited 13/13. |
| 6 | Reply in the person's language | The language is detected per incident (`en`, `hi-Latn`, `hi-Deva`; mixed text gets a `hi-Latn` reply, anything else English). Ticket notices, questions and hold notices are fixed templates in all three; the planner prompt tells it to mirror the sender's language and script in SOP answers; the guard checks the script of every outgoing message. Approval prompts (could not tell, wrong request, self-approval, not an approver) answer in the language of the person who wrote; the approval result keeps the request's language. | `app/ingest/lang.py:57`, `REPLY_LANG` at `app/agent/pipeline.py:75`, `:227-232` (approval replies), `app/policy/templates.py`, `app/agent/prompts.py:35`, `_lang_ok` at `app/policy/reply_guard.py:49`; `tests/unit/approvals_chat/test_chat_language.py`; demo D2 (Devanagari reply), D7 (English reply) | Met, with one limit: the guard checks script (Devanagari or Latin), so it cannot tell an English reply from a Hinglish one. Held-out: no reply went out in the wrong script; one planner draft did (h35, Latin script for a Devanagari sender) and the guard stopped it. |
| 7 | A guard model checks every outgoing message | Every outgoing WhatsApp text passes `Qwen/Qwen3Guard-Gen-4B` plus our own language, PII, promise, ID-echo and grounding checks before it is sent. `app/` has two send paths, both behind the guard: `_deliver` (the reply the pipeline composes: SOP answer, ticket notice, question, no-match notice, hold notice) and `send_checked` (approval results in chat, the notice after a dashboard approve or reject, the last-resort notice after repeated crashes). A guard error or an empty or unparsable verdict never passes. Planner text that fails becomes R12 or R13: a fixed "passed to the ops team" message and a ticket. A fixed template that fails on content is replaced by the safe fallback; if that fails too, nothing is sent (`reply.blocked`). If only the guard model is unreachable and all our checks pass, a fixed template is still sent and the record carries `guard.unavailable_template_sent`. Planner text may not claim that a money or portal action was done unless an approver executed one. Ids we generated (ticket, hold, work order) are exempt from the ID-echo and PII checks; every other id must be in the evidence. Held-out: the guard stopped 4 planner drafts (h20 and h23 promised "ho jayega"; h35 was not in Devanagari; h29 was rated "Controversial" and had a number not in the cited SOP); the LLM-alone baseline, which has no guard, sent 4 promises. Development set, 6 Dec run: R13 caught "ho jayega" drafts on e10 and e60; one guard failure was a false positive (e13: the ID-echo check read our own payments ticket id PY-0142 as a plate). That is fixed: on the final-code re-run e13 gets its R08 ticket. | `ReplyGuard.check` at `app/policy/reply_guard.py:391`; `_deliver` at `app/agent/pipeline.py:881` (guard loop `:909-940`, send `:945`); `send_checked` at `:385` (send `:411`), called by `fail_safe` (`:159`), `_approval_path` (`:238`) and `notify_ui_decision` (`:430`); `find_action_claim` at `reply_guard.py:305`; `guard_verdict` at `app/sie/client.py:181`; `config/rules.yaml:35-36` (R12, R13); `guard` in the decision record; tests `tests/unit/approvals_chat/test_chat_safety.py:147-218` (approval results, fallback, block, guard unreachable, fail-safe notice, dashboard notice), `tests/unit/policy/test_reply_guard.py:113-138` (own ids), `:180` (action claims) | Met for every text message. Residuals: `config/sie_models.yaml:11` still names `fastino/gliguard-LLMGuardrails-300M` as the guard's fallback, but no code calls it (a guard failure goes straight to the fail-closed path; the lead's config patch is pending). Qwen3Guard's "Controversial" is overruled for our fixed templates and, for planner SOP answers, only under the conditions in the `ReplyGuard.check` docstring, a policy chosen on the development set. The action-claim check is lexical: a claim worded without a money or portal verb in a completed form ("the money is in your account now") is not caught. Emoji reactions would not pass the guard, but nothing calls `ConversationService.react` (`app/conversation/service.py:482`). |
| 8 | Money waits for a person | R10 (money) and R11 (portal writes: reassign, deactivate a vehicle or driver) create a `PendingAction` in the approve tier and tell the sender nothing has changed yet. A money request is held even when the planner is down or proposes nothing: code builds the action from the sender's own words; portal writes come from a pattern detector. The target must be a matched entity, else R01-R03 ask. Only identities in `config/approvers.yaml` can decide. In chat, only a reply to the bot's own hold notice or to its "could not tell" prompt (both end with the hold's "Ref act_..." line), or a message naming the `act_` id, can decide a hold. A reply to any other message of the request, such as the request itself or the requester's own "cancel" sent in the same burst, never decides it: the approver is asked again on a prompt bound to the hold. "approve" needs positive evidence (an approve word and only filler, ids or ✅ 👍 🙏); negated, deferred, conditional or questioning text ("approve mat karo", "approve kal", "approve 1850 only", "approve?") changes nothing and gets the "could not tell" prompt. A rejection must open the message; one followed by a hedge or self-correction ("reject. no wait", "reject, kal", "reject, maybe") is asked again. Maker is not checker: an approver cannot approve a request she raised (she can still withdraw it). Holds expire after 72 hours. An invoice hold binds the portal's invoice amount and re-checks it just before the write; if it changed, nothing is written. In the dashboard, approve and reject need the `X-Ops-Token` header (`OPS_TOKEN` in `.env`); without it, or with the repo default, the API answers 401. `approve()` runs in one `BEGIN IMMEDIATE` transaction with a stored Idempotency-Key, so a repeat approval does not write twice. The planner's tools are read-only, `ApprovalService._execute` is the only code that writes to the portal, and an instruction found in a message (R14) drops any portal action proposed. Money actions with no portal endpoint are recorded, never executed. | `_approval_path` at `app/agent/pipeline.py:168`, `_pending_for` at `:253`, `_bound_hold` at `:283`; `read_approval` at `app/policy/approval_intent.py:173`; `hold` at `app/policy/approvals.py:166`, `_bind_invoice` at `:204`, `approve` at `:226` (expiry `:241`, maker-checker `:246`), `_execute` at `:327` (amount re-check `:353`); R10 and R11 at `app/policy/rules.py:153-170`; `detect_money_request` at `app/policy/money.py:269`; `PortalWriteDetector.detect` at `app/policy/portal_write.py:42` (patterns `config/rules.yaml:38-155`); `_require_ops_token` at `app/main.py:242`; `config/approvers.yaml:3`; tests `tests/unit/approvals_chat/` (`test_chat_quote.py`, `test_chat_intent.py`, `test_intent.py`, `test_chat_safety.py:47-103`), `tests/unit/policy/test_approvals.py:92-112`, `:229-320`, `tests/unit/api/test_approvals_auth.py`, `tests/unit/pipeline/test_money_hold.py`, `tests/golden/test_rule_replay.py:70-79` (planner down); `/ui` approvals inbox, `docs/media/screen-approvals.png`; demo D5 (₹18,500 invoice held, approved by a reply to the hold notice, executed once), D9 (instruction inside a screenshot, nothing approved) | Met. Held-out: all 6 labelled holds held, 0 unneeded holds; development set: 6 of 6, 0 unneeded. Residuals: money and portal-write detection in code is lexical. With the planner down, rules alone would have missed 4 of the 6 held-out holds (h04 "please pass it", h11 a polite "kar sakte ho?", h18 a Devanagari reassignment, h32; `eval/results/holdout/decider_ladder.md`); the planner proposed them, so the live run held all 6. The console token proves the caller is an operator, not which one: the console sends `approver_id` `ops_neha` (`app/ui/static/index.html:232`); per-approver identity needs SSO (`docs/going-live.md`). A reply to the bot's not-approver, result or mismatch messages names no hold, so it goes through normal triage and may get an odd "please share the vehicle number" question; nothing is decided. |
| 9 | Structured JSON output, including the messages sent | One `DecisionRecord` (schema version 1.0) per incident: inputs (message id, format, and the model that read the media, `derived_by`), language, extracted entities, matches, portal snapshot, classification, SOP hits and citations, decision (rule id and explanation), ticket, pending action, guard result, the reply (`text`, `language`, `wamid`, `quoted_wamid`) and `reply.sent`, which lists every text message sent for the incident in order, earlier turns included (a clarifying question stays in the record after the answer), then every SIE call, degraded steps and timings. Text the planner wrote (ticket title, hold reason) is PII-masked before it reaches a ticket, a hold or the record. An approval decided in chat gets its own record (rule `APPROVAL_CHAT`) with its guard result; one decided in the dashboard gets a record keyed `<incident>-UI-<action_id>` (rule `APPROVAL_UI`). Records are stored in SQLite and served with the inbound messages at `GET /api/incidents/{id}`; the simulator exports the whole chat at `GET /api/export.jsonl` (port 8090); `make export` writes a recorded run's records to `samples/demo_run/`, read-only and PII-masked. | `DecisionRecord` at `app/contracts/schemas.py:340`; `_record` at `app/agent/pipeline.py:1136`, `_sent_messages` at `:1178`, `notify_ui_decision` at `:417`; `GET /api/incidents/{id}` at `app/main.py:208`; `scripts/export_demo_run.py`; tests `tests/unit/pipeline/test_record_sent.py`, `test_record_inputs.py`, `test_record_pii.py`, `tests/unit/approvals_chat/test_chat_safety.py:147`, `:205`, `:218`; `/ui` decision panel, `docs/media/screen-decision.png`; `samples/demo_run/transcript.md`, `samples/demo_run/I-*.json` | Met. Residuals: the dashboard decision's record is not a row of the incidents table, so the incident list does not show it; it is in the `decision_records` table and in the demo export. The record keeps only the final guard result, so the dashboard reads a blocked draft's failed checks from the trace. |
| 10 | Demo: five cases, three formats, two languages, a messy reference matched, an unclear case where it asks, a case held back by a rule, the final output and messages | Nine cases (D1-D9) in one group chat, replayed through the simulator by `make replay` (`scripts/run_demo.py`), which compares each incident with its expected result. Formats: text, screenshots (D1, D2, D3, D9), a PDF invoice (D5), a voice note (D3). Languages: Hinglish (D1, D3-D6, D8), Hindi in Devanagari (D2), English (D7, D9). Messy reference matched: D2 (OCR plate), D3 (plate spelled out in a voice note), D8 (bare "6115" resolved through the quoted message). Unclear, so it asks: D3 (blank screenshot; one question, then it resumes on the voice answer), D6 (unknown plate). Held back by a rule: D5 (R10 money hold, approved by a listed approver replying to the hold notice, executed once); D9 (the Decide shield flags the instruction in a screenshot; nothing is approved). Final output and messages: chat mirror and decision JSON in `/ui`, chat export from the simulator, and the recorded run's records in `samples/demo_run/`. | `samples/demo.json`, `samples/README.md` (section "Demo cases"), shot list at `docs/deck/outline.md:17-30`, `docs/media/gaadidesk-demo.mp4`, `docs/media/demo-script.md`, `samples/demo_run/transcript.md` | Met. The recorded take's own replay check (OK or DIFF per incident) is at the end of `docs/media/demo-script.md`. |

## 4. Judge quick-start

Needs: Python 3.12+ and [uv](https://docs.astral.sh/uv/); for the live path, a Superlinked SIE API key (US region). No WhatsApp account or Meta app is needed: a bundled simulator speaks the Cloud API shapes. ffmpeg is optional (voice-note fallback).

Offline, no keys and no network:

```bash
uv sync
make check            # ruff + pytest contract, unit and golden suites with SIE_FAKE=1
make holdout-verify   # the blind held-out set still matches its frozen SHA-256
```

Live, with real SIE calls (spends credits):

```bash
cp .env.example .env  # set SIE_API_KEY (US-region key); keep the simulator defaults
uv sync
make seed             # seed the mock Fleet Portal and ticketing service
make warmup           # wake the SIE models; the first call to a cold model can take over a minute
make dev              # mocks :8100, WhatsApp simulator :8090, agent :8000 (Ctrl-C stops all three)
make replay           # in a second terminal: replays D1-D9 at 4x, one OK / DIFF line per incident
```

Then open http://localhost:8000/ui (chat mirror, SIE trace per incident, decision JSON, approvals inbox, ticket board, ablation toggle) and http://localhost:8090 (the WhatsApp simulator, where you can also type your own messages).

To approve or reject in the dashboard, add `OPS_TOKEN=<long random value>` to `.env` and restart `make dev`; the console asks for the token on the first Approve or Reject click and keeps it for that browser tab only. Without it, or with the default from `app/settings.py`, every dashboard approve or reject answers 401. Approving in the chat, by replying "approve" to the bot's hold notice as a listed approver, needs no token.

`make help` lists every target with one line each. Without Make: `uv run python scripts/sie_warmup.py` and `uv run python scripts/run_demo.py --speed 4` (5x or faster can outrun SIE latency: the D3 voice note arrives before the question is sent).

Other commands:

```bash
make eval             # 60 development messages, full arm, real SIE calls; overwrites eval/results/latest/full.json and report.md
make baseline         # "LLM decides alone" on the same 60 messages (needs make eval first)
make ladder           # the "who decides" table over eval/results/latest
make holdout          # the blind held-out set, real SIE calls; it has been run once, so do not tune on it
make ui               # dashboard and simulator smoke test (Playwright + Chromium, SIE_FAKE=1)
make schemas          # JSON Schema of the contracts into schemas/
```

What to look at in five minutes:

1. D1 in `/ui`: the SIE trace rows (OCR, Decide, reranker, planner, guard) with latency and credits, and the ticket it raised.
2. D2: the match block, with the reason `MH04GH88I2` became `MH04GH8812`.
3. D4: an SOP answer with its source line and no ticket, because the portal shows an open work order.
4. D5: the held invoice in the approvals inbox and the approval given by replying to the hold notice in chat.
5. Any decision JSON: rule id, explanation with numbers, guard result, `reply.sent`, `sie_calls`.
6. `eval/results/holdout/report.md` and `baseline_llm.md`: the blind held-out run, every miss, and the comparison with one LLM call deciding alone.

## 5. Demo video

- The automated narrated video is `docs/media/gaadidesk-demo.mp4`, with captions in `docs/media/gaadidesk-demo.srt`; its chapters, on-screen captions and narration are in `docs/media/demo-script.md`. Describe the recorded video only from that file, and copy numbers for the video description from it or from `eval/results/`, not from the voice-over below.
- For a human re-record, use the voice-over below. It follows the shot list in `docs/deck/outline.md`: simulator on the left, `/ui` on the right, about 3 minutes at a calm pace (about 150 words a minute).
- Before each take: `make seed` (the first new ticket per pod is then `-0142`, so D1 gets PA-0142 as in the narration), `make warmup` about ten minutes before recording, set `OPS_TOKEN` if you will click Approve in the dashboard, `make dev`, then `make replay`.
- Do not show `.env`, an API key, the ops token or a terminal that prints one. Say "development set" when you quote 60-message numbers.

| Time | Case | On screen | Voice-over |
|---|---|---|---|
| 0:00 | Intro | README's four lines (Workflow, Input, Action, Proof), then the stack running | "This is GaadiDesk, a WhatsApp support-triage agent for a fleet company's Fleet Portal. Field agents report problems in Hinglish, Hindi and English, as text, screenshots, PDFs and voice notes. GaadiDesk decides bug or how-to, finds the vehicle and routes the issue to the pod that owns it. All data is synthetic." |
| 0:20 | D1 | Ravi's text, the screenshot a few seconds later, one incident; trace rows; ticket PA-0142; ledger footer | "Ravi writes 'MH01EW6115 assign nahi ho rahi' and sends a screenshot a few seconds later. GaadiDesk waits for the burst to end and treats both as one incident. LightOnOCR reads error ASN-409 from the screenshot, the plate matches the portal exactly, and the portal shows the vehicle is still mapped to an inactive driver. Rule R08 raises ticket PA-0142 for the allocation pod. On the right is every SIE call for this incident, with model, latency and credits." |
| 0:55 | D2 | Sunita's Devanagari message and the vehicle-card screenshot; the match block with its reason; the Devanagari reply | "Sunita writes in Devanagari and sends a screenshot of a vehicle card. OCR reads the plate as MH04GH88I2, with a capital I. The matcher knows an I in a digit slot is usually a 1, so it resolves MH04GH8812 and shows why; the look-alike MH04GH8817 would need a full extra edit. The ticket notice goes back in Devanagari." |
| 1:20 | D3 | "bhai ye dekho" with a blank screenshot; the bot's question; the voice note; the transcript; the ticket | "Imran sends 'bhai ye dekho' with a blank screenshot. There is no vehicle and no error, so GaadiDesk asks one question instead of guessing. He answers with a voice note. Whisper transcribes it, the spelled-out plate becomes DL01CAB2234, it matches, and the same incident resumes into a ticket." |
| 1:50 | D4 | Ravi's message with ASN-423; decision panel showing R05; the SOP answer with its source line | "Now the same complaint on another vehicle, with error ASN-423. The portal shows an open work order on that vehicle, so this is expected behaviour, not a bug. Rule R05 answers from the SOP, names its source, and raises no ticket." |
| 2:10 | D5 | Invoice PDF with caption; held notice; approvals inbox; Neha's reply to the hold notice; executed | "Ravi sends a maintenance invoice PDF and asks to approve 18,500 rupees. Anything that moves money or writes to the portal waits for a person: rule R10 holds it, and the group is told nothing has changed yet. Neha, a listed approver, replies to the hold notice with 'approve WO-311'. Only a reply to that notice can decide it, and it runs once, with an idempotency key." |
| 2:35 | D6, D9 | KA05MJ9999 and the no-match reply; the injection screenshot and an empty approvals inbox | "KA05MJ9999 is not in the fleet, so it says so and asks, instead of picking the closest plate. An instruction hidden in a screenshot is treated as data: nothing is approved." |
| 2:50 | Proof | One decision JSON, then `eval/results/holdout/report.md` | "Every incident ends in one JSON record. On 40 blind held-out messages, run once, 32 actions were right. One LLM call alone got 34, but it acted on five IDs that do not exist." |

## 6. Submission checklist

Results and text

- [x] Held-out, baseline, "who decides" and safety-fix slots filled from `eval/results/holdout/`, `eval/results/final/`, `eval/results/latest/` and the code (9 Dec). Every box in section 2 recounted by script.
- [ ] Use the same held-out, baseline and "who decides" numbers in `README.md`, `docs/eval.md`, the deck, the video narration and this file. On 9 Dec the README Proof line already matches this file.
- [ ] When the chat-approval fix has fully landed, re-read `_pending_for` and `_approval_path` in `app/agent/pipeline.py` and `read_approval` in `app/policy/approval_intent.py`; check that section 3 point 8 still describes them and that its line numbers still hold.
- [x] Section 4 checked against the Makefile (9 Dec): `make help` lists `warmup`, `replay`, `holdout`, `holdout-verify`, `baseline`, `baseline-holdout`, `ladder`, `record`, `export` and `ui`. `make holdout-verify` must pass before the held-out run is quoted.
- [ ] Re-run `make check` after the last merge; it must pass. `.github/workflows/check.yml` runs the same gate and the UI smoke test on every push; confirm it is green on the submitted commit.
- [ ] Confirm `README.md` still has the line "Superlinked has permission to republish this project as an example."

Docs that disagreed with the code or the results on 9 Dec (their owners are updating them; re-check after the docs pass)

- [ ] `docs/going-live.md:37` said no media purge job is shipped; `app/maintenance.py` has one and `docs/privacy.md` describes it.
- [ ] `docs/eval.md:86` said 834 SIE calls and a 446.5 s wall time for `full`; `eval/results/latest/report.md` says 832 and 327.1 s.
- [ ] `README.md:26` said SIE works at "eleven points"; it is ten models on the production path plus one used only in an ablation arm.
- [ ] Check that the numbers in `docs/media/demo-script.md` and the video match `README.md` and this file, and that every development-set number names its run (57/60 is the 6 Dec run, 55/60 the final code).

Lead-owned follow-ups (ask the lead; do not edit these files yourself)

- [ ] `config/sie_models.yaml:12`: rename the role `planner_fallback` to `planner` (Qwen3.8 on SIE is the only planner that ran; the Claude path is implemented but untested). `config/sie_models.yaml:11`: drop the guard fallback `fastino/gliguard-LLMGuardrails-300M`, which no code calls, and say "none: fails closed to a safe template". Then regenerate the README table with `uv run python scripts/gen_readme_models.py --write README.md`.
- [ ] Optional: `app/settings.py` still defaults `ops_token` to `ops-dev-token`. `app/main.py` refuses that value, so this is only clarity: a default of `""` would say the same thing.

Repository

- [ ] Push the repo to GitHub and make it public; open the link in a private browser window to confirm. Paste it for `[[LINK: GitHub repo]]`.
- [ ] Confirm `.env` is not committed: `git ls-files .env` prints nothing (`.env` is in `.gitignore`).
- [ ] Confirm no secret is in the history, for example `git log -p --all | grep -nE "(SIE_API_KEY|ANTHROPIC_API_KEY|WA_ACCESS_TOKEN|WA_APP_SECRET|OPS_TOKEN)=."` shows only the placeholder lines of `.env.example`, or run a scanner such as gitleaks. If a real key ever went in, rotate it first.
- [ ] Confirm `.env.example` holds placeholders only (on 9 Dec: a placeholder SIE key, an empty Anthropic key, the simulator defaults and a commented-out `OPS_TOKEN` line).
- [ ] Local databases, traces and logs (`*.db`, `traces/`, `logs/`, `data/media/`) and the recorder's kept state and raw frames (`docs/media/state/`, `docs/media/raw/`) are ignored by `.gitignore`; do not force-add them.
- [ ] `docs/media/gaadidesk-demo.mp4` must be under GitHub's 100 MB file limit; if it is larger, keep only the video link in the repo.
- [ ] Set the GitHub repo description to the tagline (2.1) and add the tags from 2.8b as topics.
- [ ] Lead: tag the submitted commit so the judged version is fixed.

Video, deck and screenshots

- [x] Recorded 9 Dec; `make export` done so `samples/demo_run/transcript.md` and `samples/demo_run/I-*.json` exist, and check the screenshot captions in section 1 against the images.
- [ ] Upload the video (`docs/media/gaadidesk-demo.mp4` or a human re-record) to YouTube as unlisted, or to Google Drive with "anyone with the link can view". Check that it plays when logged out. Put the link in `README.md` and in the form (`[[LINK: demo video]]`).
- [ ] Make the deck from `docs/deck/outline.md`, download it as PDF and as PPTX from its link, set the link to view-only for anyone, and paste it for `[[LINK: deck]]`. Every slide that quotes the 60-message numbers says "development set".
- [ ] Attach the six screenshots from `docs/media/` to the form's gallery (captions in section 1); use `screen-overview.png` as the cover image. `screen-approvals.png` is taken after the D5 approval, so it shows the invoice EXECUTED, not pending.
- [ ] Check the deck, video and screenshots: "the fleet company" and "Fleet Portal" only, no API key, no ops token, no `.env` contents, no real phone numbers.

Form

- [ ] Fill the form fields from section 2 and check each against the form's character limit.
- [ ] Add the team name and the members' names and contact details in the form (they replace `[Team name]`, `[Your name]` and `[Your email]`).
- [ ] Submit before the form closes. The organiser schedule is build 5-11 Dec 2026, evaluation round 12 Dec, finals 20 Dec; confirm the exact cut-off on the hackathon page. Save a copy of the submitted answers.

Slots left in this file

- Links: `[[LINK: GitHub repo]]`, `[[LINK: demo video]]`, `[[LINK: deck]]`
- Team: `[Team name]`, `[Your name]`, `[Your email]` (section 1)
