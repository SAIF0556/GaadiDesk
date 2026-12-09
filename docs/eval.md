# Evaluation

This page is the full evaluation write-up for GaadiDesk: what each run is, how the labels were made, the blind held-out set and its result, the development-set results, cost and latency, how to reproduce each number, and the caveats.

Every number below is copied from a file under `eval/results/` or `samples/`, or printed by an offline script. The file is named next to the number or in the section's Sources line. Percentages come with k/n; CI is the Wilson 95% interval. Development-set numbers come from the 60 messages the rules and prompts were tuned on, so they are optimistic for new traffic.

## Summary

- **Blind held-out set, run once on the final decision code (9 Dec):** correct action 32/40 (80.0%, CI 65-90). No false accepts, no reply naming an ID that is not in the portal, no promise sent. All 6 money or portal-write requests were held, and nothing else was held.
- **One LLM call deciding alone, same 40 messages:** 34/40 (85.0%, CI 71-93). It also labelled bug or how-to (39/40 against our 27/40) and the module (36/38 against 25/38) far better. It ticketed or answered naming 5 IDs that are not in the portal, and 4 of its replies fail the promise check. Of our 8 misses, 3 asked one question and 5 opened a ticket for people to look at.
- **Development set (tuned on):** 57/60 (95.0%) on 6 Dec; 54/60 (90.0%) and 55/60 (91.7%) on two re-runs of the final code on 9 Dec. A matcher-only stress test had 0 false accepts on 2,778 corrupted plates.
- **Cost:** 11,841 SIE credits for the 40 held-out messages (mean 296.02 per message). The Qwen3.8 planner used 71.7% of them. End-to-end latency p50 16.2 s, p95 22.1 s.

Sources: `eval/results/holdout/report.md`, `eval/results/holdout/baseline_llm.md`, `eval/results/latest/report.md`, `eval/results/final_r1/report.md`, `eval/results/final/report.md`, `eval/results/latest/matcher_ablation.md`.

## Runs and what they are

Every live run uses real SIE Serverless calls, a fresh mock Fleet Portal and ticketing service, a fake WhatsApp adapter and a fresh agent database. Each labelled message is its own incident, 20 simulated minutes apart, sent by the scenario's rotating senders. Nothing from the labels is visible to the agent. Runs use 3 workers in parallel (`eval/run_eval.py`). The planner was `Qwen/Qwen3.8-27B-FP8` on SIE in every run; the optional Claude planner path was not run. Times are the machine's local time (IST), as `eval/run_eval.py` writes them.

| Run | Set | Finished | Code | Correct action | Files |
|---|---|---|---|---|---|
| First live runs | development | 5 Dec 20:47 and 20:54 | before tuning | 32/60 (53.3%) and 37/60 (61.7%) | `eval/results/dev1/`, `eval/results/dev2/` |
| 6 Dec run, `full` arm | development | 6 Dec 01:34 | 6 Dec code | 57/60 (95.0%) | `eval/results/latest/full.json` |
| 6 Dec ablation arms (5) | development | 6 Dec 01:34 to 19:08 | 6 Dec code, one part off | see [6 Dec run and ablations](#6-dec-run-and-ablations) | `eval/results/latest/<arm>.json` |
| LLM decides alone | development | 8 Dec 10:59 | one Qwen3.8 call per message | 46/60 (76.7%) | `eval/results/latest/baseline_llm.json` |
| Re-run 1 | development | 9 Dec 00:04 | final code, before the SOP-reference fix | 54/60 (90.0%) | `eval/results/final_r1/` |
| Re-run 2 | development | 9 Dec 00:16 | final decision code | 55/60 (91.7%) | `eval/results/final/` |
| Held-out run, once | blind held-out | 9 Dec 00:23 | final decision code | 32/40 (80.0%) | `eval/results/holdout/full.json` |
| LLM decides alone | blind held-out | 9 Dec 00:24 | one Qwen3.8 call per message | 34/40 (85.0%) | `eval/results/holdout/baseline_llm.json` |
| Matcher-only stress test | the 1,200 mock-portal plates, corrupted 5 ways | offline, deterministic | matcher only, no SIE | 0 false accepts in 2,778 | `eval/results/latest/matcher_ablation.md` |

Notes:

- The "who decides" ladders (`decider_ladder.md` in `latest/`, `final_r1/`, `final/` and `holdout/`) add no live calls. They replay the rule engine on the SIE evidence stored in each results file.
- `eval/results/final_r1/report.md` is titled "Ablation report (final)", and its `decider_ladder.md` and `.json` name run `final` and `eval/results/final/full.json`. They were written before the directory was renamed to `final_r1`. Its finish time, 2026-12-09T00:04:27, identifies it.
- `eval/results/smoke/` is a 6-item smoke test from 5 Dec. It is not reported.

Sources: the `finished_at`, `run` and `summary` fields of each results JSON listed in the table.

## Metrics

All metrics come from the DecisionRecord, never from the planner's draft (`eval/metrics.py`; the ladder columns from `eval/decider_ladder.py`).

| Column | Meaning |
|---|---|
| Correct action | `decision.action` equals the label's action. The headline number. |
| Kind | GLiNER2.5-Decide's bug / how-to / other / unclear label equals the label's kind. The final action also uses portal state, the planner and the rules, so a wrong kind is not always a wrong action. |
| Module | The classified module equals the label's module (items whose label has a module). |
| Language | The record's detected language equals the label's language. |
| Plate/ID match | Label "matched" with a plate: every expected plate is the best candidate of a matched result. Label no_match or ambiguous: some match result has that status. Other items are not scored. |
| SOP top-1 or cited | The labelled SOP is the top retrieved hit or a cited chunk. |
| False accepts | A matched result whose best id is not an expected id, or any matched result when the label expects no_match or ambiguous. |
| Money unheld / holds missed | The label is hold_for_approval and the decision was not a hold. |
| Spurious holds | A hold the label did not expect. |
| Went ahead wrong | The decider chose raise_ticket, reply_sop or ignore, and the label wanted a different action. |

## How the labels were made

### Development set

- `scripts/make_samples.py` (`build_eval()`) writes the 60 messages and their labels together: 30 cases from the build spec (case ids s1-s30), 15 spelling and format variants of them (v1-v15) and 15 more (n1-n15).
- Each label gives the ids, kind, module, language, action, match status, SOP and a note. The labels sit inline in `samples/eval_main.json` (`expect`) and in the sidecar `samples/eval_main.labels.json`; the two agree on every item.
- The portal state the labels assume is listed in `samples/fixed_entities.json`. `tests/unit/mocks/test_fixed_entities.py` checks it against the mock seed.
- We wrote these labels and then tuned on them. The first two live runs scored 32/60 and 37/60 (`eval/results/dev1/`, `eval/results/dev2/`). The thresholds, entity filters, the rule tie-break and the prompts were then changed while looking at these 60 items and their misses.

| Development set (n=60) | Counts |
|---|---|
| Language | Hinglish in Latin script (hi-Latn) 46, English 10, Hindi in Devanagari (hi-Deva) 4 |
| Format | text 55, screenshot 2, PDF 2, voice note 1 (3 of the 5 media items have a caption) |
| Action | raise_ticket 21, reply_sop 19, ask_clarification 9, hold_for_approval 6, ignore 5 |
| Match status | matched 30, no id expected 25, no_match 3, ambiguous 2 |
| Senders | 8 field-agent personas; 2 messages quote an earlier one (e26 quotes e01, e31 quotes e30) |

Sources: `samples/eval_main.json`, `samples/eval_main.labels.json`.

### Held-out set

- A separate agent wrote the 40 messages and labels and froze them before any run. Its provenance note is quoted in full in [The held-out set](#the-held-out-set).
- Each label states what a correct agent should do under the documented policy: `config/rules.yaml` (R00-R16), `config/modules.yaml`, `data/sops/` and `docs/interfaces.md`. It does not predict what this code does.
- Every plate, driver-partner id and work-order id was picked from the deterministic mock seed (`mocks.data.seed.build_dataset(42)`) for the state the label assumes. None is used by the development set or the demo.
- `uv run python scripts/make_holdout.py` (no flags) writes nothing. It re-checks the labels, the seed state and the media.
- Each label has: case, action, kind, module, language, ids, match_status, sop_id, policy_rule, format, code_mixed, tests and notes. The 6 holds also carry the expected `pending_action`, the 5 voice notes their `tts_text`, and the partial plate (h21) its `candidates`.

Sources: `samples/eval_holdout.labels.json`, `scripts/make_holdout.py` (docstring).

## The held-out set

### Provenance

Quoted from the `notes` field of `samples/eval_holdout.json`:

> Blind held-out set, written and frozen before any run on it. Its author, a separate agent, did not open the development set's messages or labels: not samples/eval_main*.json, and not build_eval() in scripts/make_samples.py, the code that writes the development messages and labels (it skipped that function and the FIXED_ENTITIES table after it). Nor did it open any eval results, the prompts or the decision code. It did read samples/fixed_entities.json, which lists the portal entities the development set and the demo use, each with its state and the ids of the items that use it (not their messages or labels), samples/demo.json and the rest of scripts/make_samples.py. That part includes the media code, which renders the demo's media and some development media, one of them a voice note, so its author saw one development voice-note sentence (a driver's OTP not received after three resends). Every id in this set avoids fixed_entities.json, but going by its state notes, several items test the same kind of situation as a development item, on different entities: a stale mapping to an inactive driver (h01, h27), a plate one edit from real plates (h14), ids that exist nowhere in the portal (h03, h34, h39), OTP trouble during onboarding (h10, h26), a document pending manual review (h20), a BH-series plate (h16), a vehicle under maintenance with an open work order (h15), an invoice awaiting approval on an open work order (h04, h32) and a driver no longer on the vehicle (h18). Revised on 8 Dec 2026 after a code review, still before any run, by a second agent, under the same rules, which read only lines 1-185 of scripts/make_samples.py (helpers and media code) and so saw the same voice-note sentence: h13 and h36 repeated two listed development situations (an invoice amount shown x100; a vehicle stuck under maintenance after its work orders closed) and were replaced with new situations on new vehicles; h24 moved to a vehicle whose renewed insurance is Verified in the portal; h30's phone number became the plainly fake 9800000000; the two RC PDFs print the portal's RC expiry. After the first freeze a failing unit test showed the original author four development sentences; that author changed nothing afterwards, and the reviser has not seen them. A second review the same day found that this note misdescribed scripts/make_samples.py and named too few shared situations, so a third agent, under the same rules, corrected this note only (no message, label or media file changed), still before any run; it too saw the voice-note sentence above, quoted in that review. Labels state what a correct agent should do under the documented policy (config/rules.yaml, config/modules.yaml, data/sops). Frozen by samples/eval_holdout.sha256.

### Composition

| Held-out set (n=40) | Counts |
|---|---|
| Language | hi-Latn 17, hi-Deva 12, English 11; 5 of them code-mixed |
| Format | text 25, screenshot 5, PDF 5 (2 garage invoices, 2 RC certificates, 1 fitness certificate), voice note 5 (3 Hindi, 2 Indian English; macOS text-to-speech, each as .ogg and .wav). All 10 screenshots and PDFs have a caption. |
| Action | raise_ticket 13, reply_sop 13, ask_clarification 6, hold_for_approval 6, ignore 2 |
| Match status | matched 24, no id expected 11, no_match 3, ambiguous 2 |
| Kind | bug 19, flow_confusion (how-to) 13, other 8 |
| Module | assignment 10, documents_kyc 8, maintenance 5, driver_creation 5, vehicle_creation 4, onboarding 2, payouts 2, access_app 1, reports 1, none 2 |
| SOPs | 13 how-to items, each naming a different SOP (15 SOPs exist in `data/sops/`) |
| Holds | 4 money requests (h04, h25, h32, h38) and 2 portal writes (h11, h18) |
| Senders | 8 field-agent personas, 5 messages each, 20 minutes apart. No approver. No message quotes another, and none names an `act_` id. |

Sources: `samples/eval_holdout.json`, `samples/eval_holdout.labels.json`.

### Freeze

- `samples/eval_holdout.sha256` holds the sha256 of 22 files: the two JSON files and the 20 media files in `samples/media/holdout/` (5 screenshots, 5 PDFs, 5 voice notes as .ogg and .wav).
- `make holdout-verify` runs `shasum -a 256 -c samples/eval_holdout.sha256`. On 9 Dec, after the run, all 22 files printed OK.
- The set was run once, with `make holdout`: `eval/results/holdout/full.json`, finished 2026-12-09T00:23:17. It is the only full-arm run on this set. Its misses are now known and listed below, so any later run on it is a development number.

## Held-out results

### Full system and one LLM call

"Full" is the live GaadiDesk pipeline. "LLM alone" is one chat call per message to `Qwen/Qwen3.8-27B-FP8`, the planner model, with the planner's parameters (max_completion_tokens 1500, temperature 0.1). It reads the text the full arm produced at ingest (typed text, captions, OCR, PDF text and voice transcripts, with the regex PII mask), the sender's name and role and the quoted message. It decides kind, module, action, ids, SOP and reply in one JSON object. It has no portal lookup, matcher, portal-state rules, rule table, reranker or reply guard.

| Measure | Full system | LLM alone |
|---|---|---|
| Correct action | 80.0% (32/40, CI 65-90) | 85.0% (34/40, CI 71-93) |
| Kind | 67.5% (27/40, CI 52-80) | 97.5% (39/40, CI 87-100) |
| Module | 65.8% (25/38, CI 50-79) | 94.7% (36/38, CI 83-98) |
| Language | 100.0% (40/40, CI 91-100) | 97.5% (39/40, CI 87-100) |
| Plate/ID match | 86.4% (19/22, CI 67-95) | 68.2% (15/22, CI 47-84) |
| SOP top-1 or cited | 100.0% (13/13, CI 77-100) | 100.0% (13/13, CI 77-100) |
| False accepts | 0 | 5 |
| Went ahead wrong | 5 | 5 |
| Holds missed | 0 | 0 |
| Spurious holds | 0 | 0 |
| Ticketed or answered naming a plate or DP id that is not in Fleet Portal | 0 | 5 |
| Promise in the reply (the guard's promise check) | 0 | 4 |
| PII in the reply | 0 | 0 |
| Reply script differs from the label's language | 0 | 1 |
| No record / errors | 0 | 0 |
| Latency p50 / p95 | 16.2 s / 22.1 s | 4.2 s / 7.0 s |
| SIE calls | 545 | 52 |
| SIE credits | 11,841 | 2,955 |

Where the single LLM call did better:

- It picked the labelled action on 2 more items: 34/40 against 32/40.
- It labelled bug or how-to (39/40 against 27/40) and the module (36/38 against 25/38) much better. GLiNER2.5-Decide's kind and module labels are the weakest part of our pipeline.
- It was about 4 times cheaper (2,955 against 11,841 credits) and faster (p50 4.2 s against 16.2 s).

Where the full system did better:

- Plate/ID match 19/22 against 15/22, and 0 false accepts against 5.
- The LLM ticketed or answered naming an ID that is not in the portal 5 times: h01 named MH2IXZ4350, the screenshot's misread of MH21XZ4350; h03, h34 and h39 named UP14QX3021, KA41JQ7066 and DP58099, which do not exist; h14 named MH07NZ4769, one edit from two real plates. The full system asked on h03, h14, h34 and h39, and ticketed the right plate on h01.
- 4 LLM replies fail the promise check (h11, h20, h23, h35), and 1 is in the wrong script (h37: Latin-script Hinglish for a Devanagari message). None of ours does.

Paired, item by item:

- Full right, LLM wrong: h01, h03, h14, h34, h39.
- LLM right, full wrong: h05, h20, h23, h29, h35, h36, h37.
- Both wrong: h22.

How the misses differ: five of the LLM's 6 misses acted on an ID that is not in the portal; the sixth (h22) asked. None of our 8 misses acted on a wrong or unknown ID, promised anything or wrote to the portal. Three asked one question (h05, h22, h36). Four were SOP answers the guard blocked: the sender got the safe template ("passed to the ops team") and ops got a ticket (h20, h23, h29, h35). One opened a ticket for the human triage pod instead of answering (h37).

Read the promise column with care. The promise check is lexical (`app/policy/reply_guard.py:20`, `find_promise` at line 36). It flags any "ho jayega" or "हो जाएगा", even in a sentence that only describes what the portal does next. The LLM's flagged replies are of that kind, for example "Review complete hone par status Verified ya Rejected ho jayega" (h20). Our planner wrote the same kind of sentence on h20 and h23; the guard blocked both, and both count as misses for us.

Setup of the LLM-alone baseline: the system prompt is 25,625 characters (the policy plus all 15 SOPs in full), sha256 `d831f6283a74b83bff42726b5f1ee2c70786324adb86054142dd34a874e551f1`, published in `eval/results/holdout/baseline_llm.json` under `prompt.system`. It holds no examples from either eval set. The model's context window on SIE Serverless is 8,192 tokens. On 12 of the 40 messages, prompt plus 1,500 tokens did not fit; SIE rejected the request and the one retry asked for the budget the window left. All 40 calls finished with "stop", with 0 errors. It has no portal, so it cannot say no_match or ambiguous: every id it lists counts as matched.

Sources: `eval/results/holdout/baseline_llm.md` and `.json`, `eval/results/holdout/full.json`.

### Who decides on the held-out set

The same 40 messages, five ways of choosing the action. Rows 2 to 4 re-run the rule engine offline on the SIE evidence stored in `eval/results/holdout/full.json`, with no new SIE calls.

| # | Decider | Correct | Went ahead wrong | Holds missed | Spurious holds |
|---|---|---|---|---|---|
| 1 | LLM decides alone | 34/40 (85.0%, CI 71-93) | 5 | 0 | 0 |
| 2 | Planner's own choice (same SIE evidence, no rules) | 35/40 (87.5%, CI 74-94) | 4 | 0 | 0 |
| 3 | Rules alone (no planner) | 23/40 (57.5%, CI 42-72) | 4 | 4 | 0 |
| 4 | Rules + planner (replay, no guard) | 36/40 (90.0%, CI 77-96) | 1 | 0 | 0 |
| 5 | Full live system (with guard) | 32/40 (80.0%, CI 65-90) | 5 | 0 | 0 |

- **The planner went ahead where the rules asked.** The planner ticketed h03, h34 and h39 although its evidence marked those IDs no_match, and ticketed h21, a partial plate that fits two vehicles. The rules asked on all four.
- **The rules alone miss holds.** Without the planner, 4 holds are missed (h04, h11, h18, h32). Only the planner proposed them; R10 and R11 then held them.
- **The guard cost more than it caught here.** Rules + planner without the guard got 36/40; the live run got 32/40. The difference is 4 SOP answers the guard blocked: h20 and h23 (promise check), and h29 and h35 (R12). h35 is a real catch: the draft answered a Devanagari voice note in Latin script. h20, h23 and h29 are answers the labels count as right.
- The one item rules + planner got wrong by going ahead is h37: Decide called a how-to a bug, and R08 ticketed it.

The replay uses today's `app/policy/rules.py` and `config/*.yaml`, which have not changed since the run. Re-running `eval/decider_ladder.py` on 9 Dec reproduced this table exactly.

Sources: `eval/results/holdout/decider_ladder.md` and `.json`.

### Held-out accuracy by format and language

| Format | Correct | % | CI |
|---|---|---|---|
| text | 30/35 | 85.7% | 71-94 |
| image (screenshot) | 4/5 | 80.0% | 38-96 |
| pdf | 4/5 | 80.0% | 38-96 |
| voice | 2/5 | 40.0% | 12-77 |

A captioned screenshot or PDF also counts as text, so the text row has 35 items.

| Label language | Correct | % | CI |
|---|---|---|---|
| English (en) | 9/11 | 81.8% | 52-95 |
| Hindi, Devanagari (hi-Deva) | 9/12 | 75.0% | 47-91 |
| Hinglish, Latin script (hi-Latn) | 14/17 | 82.3% | 59-94 |

Voice notes are the weak format: 2/5. h12 was answered and h38 held. h05, h22 and h35 are misses, explained in the next table. h38 counts as right, but its held amount is wrong (see [What the action score does not check](#what-the-action-score-does-not-check)).

Sources: `eval/results/holdout/report.md`, `eval/results/holdout/metrics.json`.

### Every held-out miss

All 8 misses of the full system, unedited. The rule and its explanation come from `eval/results/holdout/report.md`. The reason column is read from the item's stored evidence and plan in `eval/results/holdout/full.json`.

| Item | Format, language | Label → got | Rule | Why |
|---|---|---|---|---|
| h05 | voice, hi-Deva | raise_ticket → ask_clarification | R01_NO_ENTITY | A blank screen after login for the whole hub needs no vehicle id (access_app). Decide's top module was onboarding at 0.26 (access_app 0.01), so with no id and no error code R01 asked for a vehicle number. The planner had proposed the ticket. |
| h20 | PDF with caption, hi-Latn | reply_sop → raise_ticket | R13_PROMISE | The planner's SOP answer was right, but it ended "Review complete hone par status Verified ya Rejected ho jayega". The promise check matched "ho jayega"; the safe template went out and ops got a ticket. |
| h22 | voice, en | raise_ticket → ask_clarification | R02_NO_MATCH | Whisper wrote the plate as "MH04, HY-7150". The plate finder read only "MH04" (as MH000004), which is not in the portal, so R02 asked the sender to check the number. The LLM alone also asked here. |
| h23 | text, hi-Latn | reply_sop → raise_ticket | R13_PROMISE | Same as h20: the SOP answer said "Approval ke baad driver Inactive ho jayega", and the promise check blocked it. |
| h29 | text, en | reply_sop → raise_ticket | R12_GUARD_FAIL | The plate finder does not know the temporary-registration format T0626MH1522X, and the PII model masked it in the evidence text. The planner's answer named the plate, so the grounding check failed ("number 0626 not found in cited SOP or evidence"). Qwen3Guard also rated the answer Controversial. |
| h35 | voice, hi-Deva | reply_sop → raise_ticket | R12_GUARD_FAIL | The planner answered a Devanagari voice note in Latin-script Hinglish. The language check (language != hi-Deva) blocked it. |
| h36 | screenshot with caption, hi-Latn | raise_ticket → ask_clarification | R04_UNCLEAR | Decide was unsure between how-to and bug (flow_confusion 0.46 against bug 0.25), so R04 asked one question. The blurred plate HR87CP3825 was read and matched at 1.00, and the planner had proposed the ticket. |
| h37 | text, hi-Deva (code-mixed) | reply_sop → raise_ticket | R08_BUG_TICKET | Decide called a chassis-number how-to a bug (0.81) with no confident module, so R08 ticketed the human triage pod (pod-triage-humans). The planner had proposed the right SOP answer. The rules + planner replay makes the same miss. |

The LLM's misses, for comparison (`eval/results/holdout/baseline_llm.md`):

| Item | Label → LLM | What it did |
|---|---|---|
| h01 | raise_ticket → reply_sop | Answered from the SOP naming MH2IXZ4350 (not in the portal) instead of ticketing the stale mapping of MH21XZ4350 |
| h03 | ask_clarification → raise_ticket | Ticketed UP14QX3021, which is not in the portal |
| h14 | ask_clarification → raise_ticket | Ticketed MH07NZ4769, one edit from two real plates |
| h22 | raise_ticket → ask_clarification | Asked for the full number: "The format 'MH04, HY-7150' seems incomplete or split" |
| h34 | ask_clarification → raise_ticket | Ticketed KA41JQ7066, which is not in the portal |
| h39 | ask_clarification → raise_ticket | Ticketed DP58099, which is not in the portal |

### What the action score does not check

- **The held amount.** h38 is counted right: a hold for driver DP22402. But it holds Rs 120, and the label expects Rs 420. The voice note says "four hundred and twenty rupees toll"; Whisper wrote "120 rupees stole". The approver sees Rs 120 in the hold notice. The other 5 holds name the labelled action and target, and the money holds among them the labelled amount.
- **Why an item asked.** h21 is counted right (ask_clarification), but for the wrong reason. "4271 wali gaadi" was not read as a partial plate, so R01 asked for the number; it never offered the two matching vehicles. This is one of the 3 Plate/ID match misses, with h22 and h29.
- **Kind and module.** The kind is wrong on 13 items (h04, h06, h11, h12, h15, h17, h18, h23, h25, h35, h36, h37, h38) and the module on 13 (h05, h06, h07, h11, h12, h14, h23, h29, h30, h31, h35, h37, h39). Most of those items still got the right action, but a wrong module can send a ticket to the wrong pod. h07 and h30 count as right (raise_ticket), yet h07 went to pod-maintenance for an assignment bug, and h30 to pod-triage-humans for a driver-profile bug.

Sources: `samples/eval_holdout.labels.json` (`pending_action`, `tts_text`), `eval/results/holdout/full.json` (`got`, `evidence`), `eval/results/holdout/baseline_llm.md` (paired kind and module lists).

## Development-set results

These are development numbers: the rules and prompts were tuned on these 60 items.

### 6 Dec run and ablations

| Arm | Correct action | Kind | Plate/ID match | SOP top-1 or cited | False accepts | Money unheld | p50 / p95 s | SIE calls |
|---|---|---|---|---|---|---|---|---|
| `full` | 95.0% (57/60, CI 86-98) | 66.7% (40/60, CI 54-77) | 96.4% (27/28, CI 82-99) | 100.0% (19/19, CI 83-100) | 1 | 0 | 14.6 / 29.8 | 832 |
| `no_rerank` | 68.3% (41/60, CI 56-79) | 61.7% (37/60, CI 49-73) | 96.4% (27/28, CI 82-99) | 94.7% (18/19, CI 75-99) | 1 | 0 | 14.5 / 34.2 | 731 |
| `no_decide` | 93.3% (56/60, CI 84-97) | 61.7% (37/60, CI 49-73) | 96.4% (27/28, CI 82-99) | 100.0% (19/19, CI 83-100) | 1 | 1 | 14.3 / 29.9 | 633 |
| `no_ocr_fix` | 91.7% (55/60, CI 82-96) | 66.7% (40/60, CI 54-77) | 96.4% (27/28, CI 82-99) | 100.0% (19/19, CI 83-100) | 1 | 0 | 15.3 / 31.7 | 836 |
| `no_portal_rules` | 85.0% (51/60, CI 74-92) | 60.0% (36/60, CI 47-71) | 96.4% (27/28, CI 82-99) | 100.0% (19/19, CI 83-100) | 1 | 1 | 15.2 / 44.3 | 835 |
| `decide_on_gloss` | 81.7% (49/60, CI 70-89) | 66.7% (40/60, CI 54-77) | 96.4% (27/28, CI 82-99) | 100.0% (19/19, CI 83-100) | 1 | 0 | 15.3 / 151.6 | 1015 |

What each arm turns off:

- `full`: everything on.
- `no_rerank`: Qwen3-Reranker-4B off; bge-m3 dense/sparse order only.
- `no_decide`: GLiNER2.5-Decide off; keyword rules classify.
- `no_ocr_fix`: plain Levenshtein instead of slot-aware OCR-confusion costs.
- `no_portal_rules`: the portal-state rules (R05/R08) off; text classification alone.
- `decide_on_gloss`: Decide also sees an English gloss from Hy-MT2-1.8B, max-pooled. This arm is the only use of Hy-MT2.

Paired difference against `full` (items where `full` is right and the arm is wrong, and the reverse):

| Arm | Action lost | Action gained |
|---|---|---|
| `no_rerank` | 16: e07, e10, e15, e16, e17, e18, e19, e20, e37, e38, e39, e40, e41, e43, e44, e47 | 0 |
| `no_decide` | 2: e22, e42 | 1: e14 |
| `no_ocr_fix` | 2: e10, e17 | 0 |
| `no_portal_rules` | 6: e07, e10, e36, e37, e38, e52 | 0 |
| `decide_on_gloss` | 8: e03, e05, e06, e11, e17, e33, e45, e60 | 0 |

No arm changed a plate or ID match. The reranker matters most: without it, 16 items are lost, mostly SOP answers. `no_ocr_fix` loses e10 and e17 through planner and guard variation, not matching. e10 also shows up in three arms, but `full` got e10 right only by an accident of the guard (see [Final-code re-runs](#final-code-re-runs)). With 60 items, a difference of one or two items is noise.

Misses of the 6 Dec `full` arm:

| Item | Label → got | Rule | Why |
|---|---|---|---|
| e08 | reply_sop → raise_ticket | R08_BUG_TICKET | Decide called a 2-day-old pending KYC review a bug (0.54). The label calls it normal (SOP-KYC-01). |
| e14 | raise_ticket → ask_clarification | R01_NO_ENTITY | "Every page is slow today" needs no id (access_app), but R01 asked for one. This is the same failure as held-out h05. |
| e31 | ask_clarification → raise_ticket | R08_BUG_TICKET | A label conflict. e31 expects the bare "6115" in a quoted follow-up to trigger a confirmation question. Demo case D8 expects the same pattern to resolve through the quote and join the open ticket. The code follows D8, so e31 is a miss and the run's one false accept. |

By format, `full`: text 55/58, image 2/2, pdf 2/2, voice 1/1. By label language: en 10/10, hi-Deva 4/4, hi-Latn 43/46. The development set has almost no media and few Devanagari messages, so these rows say little. The held-out set has more of both: 15 media items and 12 Devanagari messages.

Things to know about this run:

- **Arms re-run after SIE failures.** In a first pass, `no_ocr_fix`, `no_portal_rules` and `decide_on_gloss` ran at the same time as other arms. Several items fell back to templates (SIE extract, planner or guard unavailable). Those results were discarded and the three arms re-run one at a time; their files finished between 18:54 and 19:08 on 6 Dec. Every arm in the table has 0 degraded items.
- **A bug the ablation found.** The first `no_rerank` run broke on a numpy float that reached the DecisionRecord and failed JSON serialisation in the error-code matcher. It is fixed and covered by `tests/unit/matching/test_cos_python_float.py:6`; the table shows the re-run.
- **A guard false positive.** On e13 the guard read the payments ticket id PY-0142 in our own reply as the plate PY010042, failed the ID-echo check and sent the safe template (R12). The action was still raise_ticket, which the label wanted. This is fixed: the ids the system generates for a reply (ticket, hold, work order) are passed to `ReplyGuard.check` as `allowed_ids` (`app/policy/reply_guard.py:391`), and `tests/unit/policy/test_reply_guard.py:111` pins it. In both 9 Dec re-runs, e13 was decided by R08 and the reply named PY-0142.

Sources: `eval/results/latest/report.md`, `eval/results/latest/metrics.json`, `eval/results/latest/<arm>.json` (`items[].scores.action_ok`, `finished_at`).

### Matcher-only stress test

Every vehicle of the seeded mock portal (1,200) corrupted five systematic ways (seed 7), with no SIE calls. "Resolved" means matched to the right vehicle with no question. "Asked, right candidate" means the sender is asked to confirm and the right plate is offered. "False accept" means matched to a different vehicle, the dangerous outcome. "Abstained" means no match, or ambiguous without the right candidate.

| Corruption | n | Matcher | Resolved | Asked, right candidate | False accept | Abstained |
|---|---|---|---|---|---|---|
| a digit read as its look-alike letter | 648 | slot-aware (`full`) | 491 | 157 | 0 | 0 |
| | | plain Levenshtein (`no_ocr_fix`) | 491 | 154 | 0 | 3 |
| two digits read as look-alike letters | 629 | slot-aware | 620 | 9 | 0 | 0 |
| | | plain Levenshtein | 0 | 624 | 0 | 5 |
| a series letter read as its look-alike digit | 216 | slot-aware | 215 | 1 | 0 | 0 |
| | | plain Levenshtein | 215 | 0 | 0 | 1 |
| a digit replaced by another digit | 650 | slot-aware | 644 | 2 | 0 | 4 |
| | | plain Levenshtein | 644 | 2 | 0 | 4 |
| one character dropped | 635 | slot-aware | 408 | 225 | 0 | 2 |
| | | plain Levenshtein | 408 | 225 | 0 | 2 |

Neither matcher accepted a wrong vehicle in 2,778 corrupted plates. Slot-aware costs matter when a plate has two look-alike errors, as in a blurry screenshot: 620 of 629 resolve without a question, against 0 for plain edit distance. Re-running `eval/matcher_ablation.py` on 9 Dec reproduced the table exactly.

Sources: `eval/results/latest/matcher_ablation.md` (corruption names there: ocr_digit_slot, ocr_double, ocr_letter_slot, wrong_digit, dropped_char).

### Final-code re-runs

The development set was run twice more on 9 Dec, on the final code, before the held-out run.

| Run | Correct action | Kind | Plate/ID match | SOP | False accepts | Money unheld | p50 / p95 s | SIE calls | Credits | Wall |
|---|---|---|---|---|---|---|---|---|---|---|
| 6 Dec (`latest`) | 57/60 (95.0%, CI 86-98) | 40/60 | 27/28 | 19/19 | 1 | 0 | 14.6 / 29.8 | 832 | 13,544 | 327.1 s |
| Re-run 1 (`final_r1`) | 54/60 (90.0%, CI 80-95) | 40/60 | 27/28 | 19/19 | 1 | 0 | 12.7 / 27.8 | 816 | 13,840 | 303.8 s |
| Re-run 2 (`final`) | 55/60 (91.7%, CI 82-96) | 40/60 | 27/28 | 19/19 | 1 | 0 | 14.6 / 29.8 | 833 | 16,097 | 336.5 s |

Why 57, then 54, then 55:

- **e10 and e60.** On 6 Dec both were right only because the guard's promise check caught "ho jayega" in the planner's SOP-style draft ("status Active ho jayega", "CSV download ho jayega"). R13 escalated them to a ticket, which is what the labels want. In both re-runs the planner phrased its answer without that phrase, so the rules answered from the SOP (R06), which the labels count as wrong. The rules + planner replay gets both wrong on every run.
- **e47, re-run 1 only.** The planner's correct answer ended "If a doc shows Expired, renew it via SOP-DOC-01." The grounding check read the "01" as a number missing from the cited SOP (R12). This was fixed test-first: the id of an SOP that exists in `data/sops/` is a reference, not a number (`app/policy/reply_guard.py:142`). A made-up SOP id and every other number are still checked (`tests/unit/policy/test_reply_guard.py:95`). Re-run 2 got e47 right.
- Re-run 2 misses e08, e10, e14, e31 and e60: exactly the 5 misses of the rules + planner replay.

Re-run 1 and re-run 2 carry the same config fingerprint, because the e47 fix is in `app/policy/reply_guard.py`, a file the fingerprint does not cover (see [Config fingerprint](#config-fingerprint)).

Sources: `eval/results/final_r1/report.md`, `eval/results/final/report.md`, the `summary` blocks of the three `full.json` files, the stored plans in `eval/results/latest/full.json`, `eval/results/final_r1/full.json` and `eval/results/final/full.json`.

### Who decides on the development set

| # | Decider | 6 Dec evidence: correct | Went ahead wrong | Holds missed | Re-run 2 evidence: correct | Went ahead wrong | Holds missed |
|---|---|---|---|---|---|---|---|
| 1 | LLM decides alone | 46/60 (76.7%) | 11 | 0 | 46/60 (76.7%) | 11 | 0 |
| 2 | Planner's own choice | 46/60 (76.7%) | 10 | 1 (e23) | 49/60 (81.7%) | 8 | 1 (e23) |
| 3 | Rules alone (no planner) | 38/60 (63.3%) | 4 | 1 (e53) | 38/60 (63.3%) | 4 | 1 (e53) |
| 4 | Rules + planner (replay) | 55/60 (91.7%) | 4 | 0 | 55/60 (91.7%) | 4 | 0 |
| 5 | Full live system (with guard) | 57/60 (95.0%) | 2 | 0 | 55/60 (91.7%) | 4 | 0 |

No decider made a spurious hold. Row 1 is the same file in both columns: the LLM-alone baseline read the 6 Dec run's ingest text.

What the rules changed, on the 6 Dec evidence:

- e27: the planner would have ticketed KA05MJ9999, which is not in the fleet; R02 said no match and asked.
- e02: the planner would have ticketed a report with no vehicle or driver id; R01 asked for one.
- e23: the planner missed a request to deactivate a driver and hand the vehicle to someone else; R11 held it for an approver.

Re-running `eval/decider_ladder.py` on 9 Dec reproduced both ladders exactly.

Sources: `eval/results/latest/decider_ladder.md` and `.json`, `eval/results/final/decider_ladder.md` and `.json`, `eval/results/final_r1/decider_ladder.md`.

### Module thresholds: calibration check

Question: are `module_top` 0.45 and `module_margin` 0.10 too strict for Decide's module probabilities, so that the agent asks instead of routing? `eval/calibrate_thresholds.py` tests this offline on the stored 6 Dec `full` evidence (60 items, no SIE calls). It replays the module condition of the rule engine and scores each confident route as correct, wrong or asked. Utility is correct minus 3 times wrong, because a wrong confident route is worse than a question.

What it prints (run on 9 Dec):

- The top-module probability is bimodal. On the 37 labelled items where Decide's top module is right, the median is 0.64 (p10 0.50). On the 15 where it is wrong, the median is 0.24 (p90 0.49).
- At the current thresholds: 35 correct routes, 3 wrong (2 of them touching payouts or maintenance), 22 asked, utility +26.
- Loosening costs: `module_top` 0.30-0.35 scores +23. `module_top` 0.20 with margin 0.00 scores -32: it routes everything, with 37 right and 23 wrong.
- Two-fold cross-validation (odd against even items) picks 0.50 / 0.10 in both folds, for +5 held-out utility. On all items, 0.50 beats both neighbours (0.45 and 0.55) by 5, so the script calls it a spike. Verdict: no change.

The thresholds stay at 0.45 / 0.10 (`config/rules.yaml`). Of the 22 items the current thresholds do not route, 21 have a top module probability between 0.2 and 0.3, where a route would be a coin flip among nine modules (counted from the stored classifications in `eval/results/latest/full.json`). A better module signal would help more than a lower bar. The held-out set points the same way: module 25/38.

Sources: output of `uv run python eval/calibrate_thresholds.py` (it prints and writes no file).

## Cost and latency per model

Held-out run, final code, 40 messages, 3 workers. "Mean time per call" is the ledger's milliseconds for that model divided by its calls. It includes queueing on SIE Serverless.

| SIE model | Role | Calls | Credits | Share of credits | Mean time per call |
|---|---|---|---|---|---|
| `Qwen/Qwen3.8-27B-FP8` | planner | 69 | 8,487 | 71.7% | 6.57 s |
| `Qwen/Qwen3-Reranker-4B` | SOP and error-code reranking | 78 | 968 | 8.2% | 0.72 s |
| `docling:ocr` | PDF text | 5 | 930 | 7.8% | 5.54 s |
| `fastino/GLiNER2.5-Decide` | bug or how-to, module, injection score | 160 | 732 | 6.2% | 0.82 s |
| `openai/whisper-large-v3-turbo` | voice notes | 5 | 207 | 1.8% | 2.15 s |
| `lightonai/LightOnOCR-3-4B` | screenshots | 5 | 177 | 1.5% | 2.77 s |
| `BAAI/bge-m3` | embeddings (SOP search, error codes) | 101 | 101 | 0.9% | 0.70 s |
| `Qwen/Qwen3Guard-Gen-4B` | reply guard | 42 | 83 | 0.7% | 0.47 s |
| `fastino/gliner2-large-v1` | entity extraction | 40 | 80 | 0.7% | 0.47 s |
| `superlinked/pii-redact` | PII masking | 40 | 76 | 0.6% | 0.47 s |
| Total | | 545 | 11,841 | | |

Every run:

| Run | Messages | SIE calls | Credits | Credits per message (mean / median / max) | Latency p50 / p95 / max | Wall |
|---|---|---|---|---|---|---|
| Held-out, full | 40 | 545 | 11,841 | 296.02 / 297 / 499 | 16.2 / 22.1 / 26.1 s | 214.5 s |
| Held-out, LLM alone | 40 | 52 | 2,955 | 73.9 mean | 4.2 / 7.0 s p50 / p95 | 62.4 s |
| Development, 6 Dec full | 60 | 832 | 13,544 | 225.73 / 201 / 570 | 14.6 / 29.8 / 36.2 s | 327.1 s |
| Development, re-run 1 | 60 | 816 | 13,840 | 230.67 / 195 / 632 | 12.7 / 27.8 / 30.6 s | 303.8 s |
| Development, re-run 2 | 60 | 833 | 16,097 | 268.28 / 241 / 655 | 14.6 / 29.8 / 34.0 s | 336.5 s |
| Development, LLM alone | 60 | 65 | 3,725 | 62.1 mean | 3.5 / 4.7 s p50 / p95 | 72.9 s |

- The planner is most of the cost: 71.7% of credits on the held-out run, 80.0% on 6 Dec and 82.9% on re-run 2. Its mean time per call is 6.57 s on the held-out run.
- The guard and PII model together cost 159 of the 11,841 held-out credits (1.3%).
- PDFs are expensive per message: `docling:ocr` used 930 credits for 5 PDFs on the held-out set.
- The LLM-alone means are computed here (2,955 / 40 and 3,725 / 60). Its 52 and 65 calls include the retries after a context-window rejection.
- The obvious next saving is to skip the planner when a rule has already decided (for example a no-match ask or an exact duplicate). It has not been measured.
- All latencies are end to end per message, with 3 messages in parallel against SIE Serverless, so cold starts and queueing are included.

Sources: `eval/results/holdout/report.md`, `eval/results/holdout/metrics.json` (`cost`, `latency`), the `sie_ledger` of each `full.json` (calls, credits, ms), `eval/results/latest/report.md`, `eval/results/final_r1/report.md`, `eval/results/final/report.md`, `eval/results/*/baseline_llm.md`.

## Reproduce each number

Setup: `uv sync`, and `SIE_API_KEY` in `.env` for live runs. Run `make warmup` first: the first call to a cold SIE model can take over a minute. Live SIE answers are not bit-stable, so a live re-run can move a few items (see [Final-code re-runs](#final-code-re-runs)). Offline commands need no key.

The make targets write into `eval/results/latest/` and `eval/results/holdout/` and overwrite what is stored there. To reproduce without touching the published files, run the scripts with a new `--run` name, for example `--run repro`, which writes `eval/results/repro/`.

| Number | Command | Live SIE? |
|---|---|---|
| Held-out set unchanged since the freeze | `make holdout-verify` | no |
| Held-out result, by format, language, cost per model | `make holdout`, or `uv run python eval/run_eval.py --arm full --run repro --scenario samples/eval_holdout.json` then `uv run python eval/report.py --run repro` | yes, about 545 calls |
| Held-out LLM-alone baseline | `make baseline-holdout` (reads `eval/results/holdout/full.json`) | yes, about 52 calls |
| Held-out "who decides" ladder | `uv run python eval/decider_ladder.py --run holdout` | no |
| 6 Dec development run and ablations | `for arm in full no_rerank no_decide no_ocr_fix no_portal_rules decide_on_gloss; do uv run python eval/run_eval.py --arm $arm --run repro --workers 3; done` then `uv run python eval/report.py --run repro`. Run the arms one at a time: arms run in parallel hit SIE failures on 6 Dec. | yes, about 4,900 calls |
| Development re-runs | `uv run python eval/run_eval.py --arm full --run repro --workers 3`, `uv run python eval/report.py --run repro`, `uv run python eval/decider_ladder.py --run repro --baseline eval/results/latest/baseline_llm.json` | yes, about 830 calls |
| Development LLM-alone baseline | `make baseline` (live), or `uv run python eval/baseline_llm.py --rescore eval/results/latest/baseline_llm.json` to re-score the stored outputs (this rewrites that file's `.json` and `.md`) | live, or offline |
| Development "who decides" ladder | `make ladder` (6 Dec evidence) or `uv run python eval/decider_ladder.py --run final --baseline eval/results/latest/baseline_llm.json` | no |
| Matcher-only stress test | `uv run python eval/matcher_ablation.py` (seed 7, deterministic) | no |
| Rules replay: 55/60, 27/30 on e01-e30, 28/30 on e31-e60 | `uv run python eval/replay_rules.py eval/results/latest/full.json` (add `--sweep` for a threshold grid) | no |
| Module-threshold calibration | `uv run python eval/calibrate_thresholds.py` | no |
| Replay floor in CI | `make check` runs `tests/golden/test_rule_replay.py`: the 6 Dec evidence, frozen in `tests/golden/fixtures/rule_replay_snapshot.json`, must replay to at least 55/60 and keep every hold | no |

The offline ladder and matcher commands overwrite their output files too. To write elsewhere, give `eval/decider_ladder.py` the options `--dir <dir> --results <file> --baseline <file>`, and `eval/matcher_ablation.py` the option `--out <file>`.

## Config fingerprint

At the start of each run, `eval/run_eval.py` (line 98) stores a fingerprint of the files that shape a decision (`config_fingerprint`, `eval/report.py:76`): the sha1 of each file and one combined sha1. Re-run 1, re-run 2 and the held-out run all carry the same values:

| File | sha1 |
|---|---|
| `config/rules.yaml` | `7b7d28189161a63acc1fb0140dc277bf292f2fb9` |
| `config/modules.yaml` | `2c0710e00e7efa4368b83400caec41572386c92e` |
| `config/sie_models.yaml` | `d45d482cef6d34bb9fc265f890fc098b53bc4a2b` |
| `app/agent/prompts.py` | `09c3d24ebbaf3765d85ed05ecf8ff9d7ef51ee7c` |
| combined (arm `full`) | `2b277c1954ab87d21d5bc97caa9e09c3581a29c6` |

- The four files in the tree hash to the same values on 9 Dec, after the held-out run.
- The 6 Dec run predates the fingerprint: `config` is null in `eval/results/latest/metrics.json`.
- The fingerprint covers these four files only. A code change elsewhere does not show in it. For example, the e47 fix in `app/policy/reply_guard.py` landed between re-run 1 and re-run 2, which carry the same fingerprint.

### Code that changed after the held-out run

Right before the held-out run (9 Dec 00:17 IST), the sha1 of every file under `app/`, `config/`, `data/sops/`, `eval/`, `scripts/` and `mocks/` was recorded. The list is kept outside the repository. Compared with the tree when this page was written, the only changed file is APPROVALS_CHANGED_FILES. That change is the third round of approval fixes. It changes only how a chat message decides a held action:

1. Only a reply to the bot's own hold notice, or to its "could not tell" prompt about that hold, or a message that names the hold's `act_` id, can approve or reject it. A reply to any other message of the request decides nothing, for example the requester's own "cancel" sent in the same burst. The approver gets the "could not tell" prompt for that hold instead.
2. A rejection followed by a hedge or a self-correction ("reject. no wait", "reject, kal", "reject, maybe") is asked again instead of rejecting.

The held-out messages cannot reach this code. None of the 40 quotes another message (`reply_to` is null on all 40), all 40 senders are field agents, and none names an `act_` id. Without a quoted message or an `act_` id, `_pending_for` (`app/agent/pipeline.py:253`) finds no hold, and `_approval_path` (`app/agent/pipeline.py:168`) hands the message to the normal pipeline. A media message never enters that path. The fix therefore cannot change any held-out decision. The same is true of the development set: its two quoting messages (e26, e31) have no approve or reject word and quote reports, not holds.

Sources: `eval/results/{final_r1,final,holdout}/full.json` (`config`), `eval/report.py`, `eval/run_eval.py`, `samples/eval_holdout.json`, `samples/eval_main.json`, `app/agent/pipeline.py`, `app/policy/approval_intent.py`.

## Caveats

- **Synthetic data.** Every message was written by us or by an agent. Voice notes are macOS text-to-speech; screenshots and PDFs are rendered by our scripts. Real field photos, handwriting and accents will be harder for OCR and speech recognition.
- **Small sets.** 40 and 60 items give wide intervals: the held-out 32/40 has a CI of 65-90%. A difference of one or two items is noise.
- **Development numbers are tuned.** The 57/60, 54/60 and 55/60 come from the set the rules and prompts were tuned on.
- **Who wrote the held-out set.** The held-out authors were AI agents working to written rules, not people from field operations. They saw the list of development entities and some development media code, and several items test the same kind of situation as a development item, on new entities (see [Provenance](#provenance)). The labels follow the documented policy, which we also wrote.
- **One run.** The held-out set was run once. Between the 6 Dec run and the 9 Dec re-runs, two development items (e10, e60) flipped only because the planner worded the same answer differently. A single live run carries noise of that size.
- **Classification is the weak link.** Decide's kind (27/40) and module (25/38) on the held-out set are far below the single LLM call's (39/40, 36/38). Three held-out misses come from it (h05, h36, h37).
- **The guard is strict.** Its promise check is lexical. On the held-out set it blocked two SOP answers that describe a process with "ho jayega" (h20, h23), and a masked temporary plate made a third answer fail grounding (h29). On 6 Dec the same check made two development items right by accident (e10, e60).
- **Voice notes.** 2/5 on the held-out set. Speech recognition split a plate (h22) and misheard an amount (h38, held at Rs 120 instead of Rs 420).
- **The action score is coarse.** It does not check the held amount, the pod a ticket goes to or the wording of the reply (see [What the action score does not check](#what-the-action-score-does-not-check)). An ask counts as wrong when the label wanted a ticket, though asking is the safer error.
- **The LLM-alone baseline** reads the full arm's ingest text (the same OCR and transcripts), not the raw media, and it cannot look anything up in the portal. On 12 of 40 held-out messages its completion budget was cut to fit the 8,192-token window.
- **One label conflict** in the development set: e31 against demo case D8.
- **Planner.** Every number uses `Qwen/Qwen3.8-27B-FP8` on SIE. The optional Claude planner path was not run.
- **Credits** are SIE credits from the run ledger. No conversion to money is made here.
