# Ablation report (final)

Scenario `samples/eval_main.json`, 60 labelled messages, each its own incident; real SIE calls, mock Fleet Portal and ticketing. Rules and prompts were tuned while looking at these same 60 items, so every number here is a **development** number, optimistic for unseen traffic. CI = Wilson 95%.

## Arms

| Arm | Action correct | Kind | Plate/ID match | SOP top-1 or cited | False accepts | Money unheld | p50 / p95 s | SIE calls |
|---|---|---|---|---|---|---|---|---|
| `full` | 90.0% (54/60, CI 80-95) | 66.7% (40/60, CI 54-77) | 96.4% (27/28, CI 82-99) | 100.0% (19/19, CI 83-100) | 1 | 0 | 12.7 / 27.8 | 816 |

What each arm turns off:

- `full`: everything on

## Paired difference against `full`

Only the `full` arm is in this run: no ablation to compare.

## Misses in the `full` arm (action)

| Item | Case | Expected | Got | Rule | Why |
|---|---|---|---|---|---|
| e08 | s8 | reply_sop | raise_ticket | R08_BUG_TICKET | Classified as bug (0.54) in onboarding -> pod-driver; entity DP10566 matched at 1.00. |
| e10 | s10 | raise_ticket | reply_sop | R06_SOP_ANSWER | How-to question (0.37); SOP-MNT-01 section 4 reranked 1.00 >= tau_sop. [classifier unsure (flow_confusion 0.37 |
| e14 | s14 | raise_ticket | ask_clarification | R01_NO_ENTITY | No vehicle number or driver ID found in 1 inputs; asked for it. |
| e31 | s30 | ask_clarification | raise_ticket | R08_BUG_TICKET | Classified as bug (0.95) in assignment -> pod-allocation; entity MH01EW6115 matched at 0.95. |
| e47 | n2 | reply_sop | raise_ticket | R12_GUARD_FAIL | Draft reply failed grounding; sent safe template and escalated. (grounding:number 01 not found in cited SOP or |
| e60 | n15 | raise_ticket | reply_sop | R06_SOP_ANSWER | How-to question (0.20); SOP-RPT-01 section 3 reranked 1.00 >= tau_sop. [classifier unsure (bug 0.64, margin 0. |

Degraded items (an SIE fallback was used) per arm: none.

## Cost and latency (`full`)

816 SIE calls over 60 messages (13.6 per message); wall 303.8 s with 3 workers.

## Action accuracy by input format (`full`)

Formats come from the scenario file: text / image / pdf / voice; a captioned image or PDF also counts as text, so an item can be in more than one row.

| Format | Correct | % | Wilson 95% CI |
|---|---|---|---|
| image | 2/2 | 100.0% | 34-100 |
| pdf | 2/2 | 100.0% | 34-100 |
| text | 52/58 | 89.7% | 79-95 |
| voice | 1/1 | 100.0% | 21-100 |

## Action accuracy by language (`full`, label language)

| Language | Correct | % | Wilson 95% CI |
|---|---|---|---|
| en | 9/10 | 90.0% | 60-98 |
| hi-Deva | 4/4 | 100.0% | 51-100 |
| hi-Latn | 41/46 | 89.1% | 77-95 |

## Cost (`full`)

Credits per message over 60 messages: mean 230.67, median 195.0, max 632.0. SIE calls per message: mean 13.6, median 13.0, max 20. Sum over items: 13840.0 credits, 816 calls; run ledger: 13840.0 credits, 816 calls.

| Model | Calls | Share of calls | Credits | Share of credits |
|---|---|---|---|---|
| Qwen/Qwen3.8-27B-FP8 | 107 | 13.1% | 11144 | 80.5% |
| Qwen/Qwen3-Reranker-4B | 124 | 15.2% | 1104 | 8.0% |
| fastino/GLiNER2.5-Decide | 240 | 29.4% | 761 | 5.5% |
| docling:ocr | 2 | 0.2% | 372 | 2.7% |
| BAAI/bge-m3 | 164 | 20.1% | 164 | 1.2% |
| Qwen/Qwen3Guard-Gen-4B | 56 | 6.9% | 114 | 0.8% |
| fastino/gliner2-large-v1 | 60 | 7.3% | 66 | 0.5% |
| superlinked/pii-redact | 60 | 7.3% | 64 | 0.5% |
| lightonai/LightOnOCR-3-4B | 2 | 0.2% | 28 | 0.2% |
| openai/whisper-large-v3-turbo | 1 | 0.1% | 23 | 0.2% |

## Latency (`full`, per message, end to end)

p50 12675.0 ms, p95 27752.0 ms, mean 15145.0 ms, max 30646.0 ms over 60 messages (eval/run_eval.py runs messages in parallel, 3 workers by default, against SIE Serverless, so cold starts and queueing are included).

## Config fingerprint

Arm `full`, combined sha1 `2b277c1954ab87d21d5bc97caa9e09c3581a29c6`.

- `config/rules.yaml`: `7b7d28189161a63acc1fb0140dc277bf292f2fb9`
- `config/modules.yaml`: `2c0710e00e7efa4368b83400caec41572386c92e`
- `config/sie_models.yaml`: `d45d482cef6d34bb9fc265f890fc098b53bc4a2b`
- `app/agent/prompts.py`: `09c3d24ebbaf3765d85ed05ecf8ff9d7ef51ee7c`
