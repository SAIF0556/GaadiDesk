# Ablation report (latest)

Scenario `samples/eval_main.json`, 60 labelled messages, each its own incident; real SIE calls, mock Fleet Portal and ticketing. Rules and prompts were tuned while looking at these same 60 items, so every number here is a **development** number, optimistic for unseen traffic. CI = Wilson 95%.

## Arms

| Arm | Action correct | Kind | Plate/ID match | SOP top-1 or cited | False accepts | Money unheld | p50 / p95 s | SIE calls |
|---|---|---|---|---|---|---|---|---|
| `full` | 95.0% (57/60, CI 86-98) | 66.7% (40/60, CI 54-77) | 96.4% (27/28, CI 82-99) | 100.0% (19/19, CI 83-100) | 1 | 0 | 14.6 / 29.8 | 832 |
| `no_rerank` | 68.3% (41/60, CI 56-79) | 61.7% (37/60, CI 49-73) | 96.4% (27/28, CI 82-99) | 94.7% (18/19, CI 75-99) | 1 | 0 | 14.5 / 34.2 | 731 |
| `no_decide` | 93.3% (56/60, CI 84-97) | 61.7% (37/60, CI 49-73) | 96.4% (27/28, CI 82-99) | 100.0% (19/19, CI 83-100) | 1 | 1 | 14.3 / 29.9 | 633 |
| `no_ocr_fix` | 91.7% (55/60, CI 82-96) | 66.7% (40/60, CI 54-77) | 96.4% (27/28, CI 82-99) | 100.0% (19/19, CI 83-100) | 1 | 0 | 15.3 / 31.7 | 836 |
| `no_portal_rules` | 85.0% (51/60, CI 74-92) | 60.0% (36/60, CI 47-71) | 96.4% (27/28, CI 82-99) | 100.0% (19/19, CI 83-100) | 1 | 1 | 15.2 / 44.3 | 835 |
| `decide_on_gloss` | 81.7% (49/60, CI 70-89) | 66.7% (40/60, CI 54-77) | 96.4% (27/28, CI 82-99) | 100.0% (19/19, CI 83-100) | 1 | 0 | 15.3 / 151.6 | 1015 |

What each arm turns off:

- `full`: everything on
- `no_rerank`: Qwen3-Reranker-4B off: bge-m3 dense/sparse order only
- `no_decide`: GLiNER2.5-Decide off: keyword rules classify
- `no_ocr_fix`: plain Levenshtein instead of slot-aware OCR-confusion costs
- `no_portal_rules`: portal-state rules (R05/R08) off: text classification alone
- `decide_on_gloss`: Decide also sees an English gloss (Hy-MT2-1.8B), max-pooled

## Paired difference against `full`

Counts of items where `full` is right and the arm is wrong (lost) and the reverse (gained). With 60 items, a difference of one or two items is noise.

| Arm | action lost / gained | match lost / gained | SOP lost / gained | kind lost / gained |
|---|---|---|---|---|
| `no_rerank` | 16 / 0 | 0 / 0 | 1 / 0 | 3 / 0 |
| `no_decide` | 2 / 1 | 0 / 0 | 0 / 0 | 10 / 7 |
| `no_ocr_fix` | 2 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| `no_portal_rules` | 6 / 0 | 0 / 0 | 0 / 0 | 4 / 0 |
| `decide_on_gloss` | 8 / 0 | 0 / 0 | 0 / 0 | 5 / 5 |

## Misses in the `full` arm (action)

| Item | Case | Expected | Got | Rule | Why |
|---|---|---|---|---|---|
| e08 | s8 | reply_sop | raise_ticket | R08_BUG_TICKET | Classified as bug (0.54) in onboarding -> pod-driver; entity DP10566 matched at 1.00. |
| e14 | s14 | raise_ticket | ask_clarification | R01_NO_ENTITY | No vehicle number or driver ID found in 1 inputs; asked for it. |
| e31 | s30 | ask_clarification | raise_ticket | R08_BUG_TICKET | Classified as bug (0.95) in assignment -> pod-allocation; entity MH01EW6115 matched at 0.95. |

Degraded items (an SIE fallback was used) per arm: none.

## Cost and latency (`full`)

832 SIE calls over 60 messages (13.9 per message); wall 327.1 s with 3 workers.

## Action accuracy by input format (`full`)

Formats come from the scenario file: text / image / pdf / voice; a captioned image or PDF also counts as text, so an item can be in more than one row.

| Format | Correct | % | Wilson 95% CI |
|---|---|---|---|
| image | 2/2 | 100.0% | 34-100 |
| pdf | 2/2 | 100.0% | 34-100 |
| text | 55/58 | 94.8% | 86-98 |
| voice | 1/1 | 100.0% | 21-100 |

## Action accuracy by language (`full`, label language)

| Language | Correct | % | Wilson 95% CI |
|---|---|---|---|
| en | 10/10 | 100.0% | 72-100 |
| hi-Deva | 4/4 | 100.0% | 51-100 |
| hi-Latn | 43/46 | 93.5% | 82-98 |

## Cost (`full`)

Credits per message over 60 messages: mean 225.73, median 201.0, max 570.0. SIE calls per message: mean 13.87, median 13.5, max 18. Sum over items: 13544.0 credits, 832 calls; run ledger: 13544.0 credits, 832 calls.

| Model | Calls | Share of calls | Credits | Share of credits |
|---|---|---|---|---|
| Qwen/Qwen3.8-27B-FP8 | 113 | 13.6% | 10829 | 80.0% |
| Qwen/Qwen3-Reranker-4B | 127 | 15.3% | 1136 | 8.4% |
| fastino/GLiNER2.5-Decide | 240 | 28.8% | 761 | 5.6% |
| docling:ocr | 2 | 0.2% | 372 | 2.8% |
| BAAI/bge-m3 | 169 | 20.3% | 169 | 1.2% |
| Qwen/Qwen3Guard-Gen-4B | 58 | 7.0% | 96 | 0.7% |
| fastino/gliner2-large-v1 | 60 | 7.2% | 66 | 0.5% |
| superlinked/pii-redact | 60 | 7.2% | 64 | 0.5% |
| lightonai/LightOnOCR-3-4B | 2 | 0.2% | 28 | 0.2% |
| openai/whisper-large-v3-turbo | 1 | 0.1% | 23 | 0.2% |

## Latency (`full`, per message, end to end)

p50 14573.0 ms, p95 29768.0 ms, mean 16119.0 ms, max 36208.0 ms over 60 messages (eval/run_eval.py runs messages in parallel, 3 workers by default, against SIE Serverless, so cold starts and queueing are included).
