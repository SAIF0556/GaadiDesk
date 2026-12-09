# Ablation report (holdout)

Scenario `samples/eval_holdout.json`, 40 labelled messages, each its own incident; real SIE calls, mock Fleet Portal and ticketing. Held-out set: these items were kept out of rule and prompt tuning. CI = Wilson 95%.

## Arms

| Arm | Action correct | Kind | Plate/ID match | SOP top-1 or cited | False accepts | Money unheld | p50 / p95 s | SIE calls |
|---|---|---|---|---|---|---|---|---|
| `full` | 80.0% (32/40, CI 65-90) | 67.5% (27/40, CI 52-80) | 86.4% (19/22, CI 67-95) | 100.0% (13/13, CI 77-100) | 0 | 0 | 16.2 / 22.1 | 545 |

What each arm turns off:

- `full`: everything on

## Paired difference against `full`

Only the `full` arm is in this run: no ablation to compare.

## Misses in the `full` arm (action)

| Item | Case | Expected | Got | Rule | Why |
|---|---|---|---|---|---|
| h05 | bug.access_blank_screen.voice | raise_ticket | ask_clarification | R01_NO_ENTITY | No vehicle number or driver ID found in 1 inputs; asked for it. |
| h20 | howto.kyc412_pending_review | reply_sop | raise_ticket | R13_PROMISE | Draft promised 'ho jayega'; removed. |
| h22 | bug.search_not_found.voice_plate | raise_ticket | ask_clarification | R02_NO_MATCH | 'MH000004' matched nothing in Fleet Portal (best none at 0.00 < 0.75); not guessing. |
| h23 | howto.deactivate_process | reply_sop | raise_ticket | R13_PROMISE | Draft promised 'ho jayega'; removed. |
| h29 | howto.temp_plate | reply_sop | raise_ticket | R12_GUARD_FAIL | Draft reply failed safety; sent safe template and escalated. (safety=Controversial; grounding:number 0626 not  |
| h35 | howto.close_work_order.voice | reply_sop | raise_ticket | R12_GUARD_FAIL | Draft reply failed language; sent safe template and escalated. (language!=hi-Deva) |
| h36 | bug.mnt409_without_work_order.blurry_plate | raise_ticket | ask_clarification | R04_UNCLEAR | Unsure whether bug or how-to (flow_confusion 0.46 vs bug 0.25); asked one question. |
| h37 | howto.chassis_no_letter_o | reply_sop | raise_ticket | R08_BUG_TICKET | Classified as bug (0.81) in other -> pod-triage-humans; entity n/a matched at 0.00. |

Degraded items (an SIE fallback was used) per arm: none.

## Cost and latency (`full`)

545 SIE calls over 40 messages (13.6 per message); wall 214.5 s with 3 workers.

## Action accuracy by input format (`full`)

Formats come from the scenario file: text / image / pdf / voice; a captioned image or PDF also counts as text, so an item can be in more than one row.

| Format | Correct | % | Wilson 95% CI |
|---|---|---|---|
| image | 4/5 | 80.0% | 38-96 |
| pdf | 4/5 | 80.0% | 38-96 |
| text | 30/35 | 85.7% | 71-94 |
| voice | 2/5 | 40.0% | 12-77 |

## Action accuracy by language (`full`, label language)

| Language | Correct | % | Wilson 95% CI |
|---|---|---|---|
| en | 9/11 | 81.8% | 52-95 |
| hi-Deva | 9/12 | 75.0% | 47-91 |
| hi-Latn | 14/17 | 82.3% | 59-94 |

## Cost (`full`)

Credits per message over 40 messages: mean 296.02, median 297.0, max 499.0. SIE calls per message: mean 13.62, median 13.0, max 18. Sum over items: 11841.0 credits, 545 calls; run ledger: 11841.0 credits, 545 calls.

| Model | Calls | Share of calls | Credits | Share of credits |
|---|---|---|---|---|
| Qwen/Qwen3.8-27B-FP8 | 69 | 12.7% | 8487 | 71.7% |
| Qwen/Qwen3-Reranker-4B | 78 | 14.3% | 968 | 8.2% |
| docling:ocr | 5 | 0.9% | 930 | 7.8% |
| fastino/GLiNER2.5-Decide | 160 | 29.4% | 732 | 6.2% |
| openai/whisper-large-v3-turbo | 5 | 0.9% | 207 | 1.8% |
| lightonai/LightOnOCR-3-4B | 5 | 0.9% | 177 | 1.5% |
| BAAI/bge-m3 | 101 | 18.5% | 101 | 0.9% |
| Qwen/Qwen3Guard-Gen-4B | 42 | 7.7% | 83 | 0.7% |
| fastino/gliner2-large-v1 | 40 | 7.3% | 80 | 0.7% |
| superlinked/pii-redact | 40 | 7.3% | 76 | 0.6% |

## Latency (`full`, per message, end to end)

p50 16169.0 ms, p95 22103.0 ms, mean 15945.0 ms, max 26121.0 ms over 40 messages (eval/run_eval.py runs messages in parallel, 3 workers by default, against SIE Serverless, so cold starts and queueing are included).

## Config fingerprint

Arm `full`, combined sha1 `2b277c1954ab87d21d5bc97caa9e09c3581a29c6`.

- `config/rules.yaml`: `7b7d28189161a63acc1fb0140dc277bf292f2fb9`
- `config/modules.yaml`: `2c0710e00e7efa4368b83400caec41572386c92e`
- `config/sie_models.yaml`: `d45d482cef6d34bb9fc265f890fc098b53bc4a2b`
- `app/agent/prompts.py`: `09c3d24ebbaf3765d85ed05ecf8ff9d7ef51ee7c`
