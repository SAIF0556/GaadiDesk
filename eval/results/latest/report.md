# Ablation report (latest)

Scenario `samples/eval_main.json`, 60 labelled messages, each its own incident; real SIE calls, mock Fleet Portal and ticketing. Rules and prompts were tuned while looking at these same 60 items, so every number here is a **development** number, optimistic for unseen traffic. CI = Wilson 95%.

## Arms

| Arm | Action correct | Kind | Plate/ID match | SOP top-1 or cited | False accepts | Money unheld | p50 / p95 s | SIE calls |
|---|---|---|---|---|---|---|---|---|
| `full` | 88.3% (53/60, CI 78-94) | 66.7% (40/60, CI 54-77) | 96.4% (27/28, CI 82-99) | 100.0% (19/19, CI 83-100) | 1 | 1 | 15.4 / 39.0 | 834 |
| `no_rerank` | 66.7% (40/60, CI 54-77) | 61.7% (37/60, CI 49-73) | 96.4% (27/28, CI 82-99) | 94.7% (18/19, CI 75-99) | 1 | 1 | 16.9 / 43.2 | 738 |
| `no_decide` | 90.0% (54/60, CI 80-95) | 61.7% (37/60, CI 49-73) | 96.4% (27/28, CI 82-99) | 100.0% (19/19, CI 83-100) | 1 | 1 | 14.3 / 35.7 | 638 |
| `no_ocr_fix` | 88.3% (53/60, CI 78-94) | 66.7% (40/60, CI 54-77) | 96.4% (27/28, CI 82-99) | 100.0% (19/19, CI 83-100) | 1 | 1 | 16.0 / 31.7 | 831 |
| `no_portal_rules` | 81.7% (49/60, CI 70-89) | 60.0% (36/60, CI 47-71) | 96.4% (27/28, CI 82-99) | 100.0% (19/19, CI 83-100) | 1 | 1 | 14.9 / 29.3 | 849 |
| `decide_on_gloss` | 90.0% (54/60, CI 80-95) | 68.3% (41/60, CI 56-79) | 96.4% (27/28, CI 82-99) | 100.0% (19/19, CI 83-100) | 1 | 1 | 18.2 / 40.3 | 1047 |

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
| `no_rerank` | 13 / 0 | 0 / 0 | 1 / 0 | 3 / 0 |
| `no_decide` | 1 / 2 | 0 / 0 | 0 / 0 | 10 / 7 |
| `no_ocr_fix` | 1 / 1 | 0 / 0 | 0 / 0 | 0 / 0 |
| `no_portal_rules` | 5 / 1 | 0 / 0 | 0 / 0 | 4 / 0 |
| `decide_on_gloss` | 0 / 1 | 0 / 0 | 0 / 0 | 2 / 3 |

## Misses in the `full` arm (action)

| Item | Case | Expected | Got | Rule | Why |
|---|---|---|---|---|---|
| e08 | s8 | reply_sop | raise_ticket | R08_BUG_TICKET | Classified as bug (0.54) in onboarding -> pod-driver; entity DP10566 matched at 1.00. |
| e10 | s10 | raise_ticket | reply_sop | R06_SOP_ANSWER | How-to question (0.37); SOP-MNT-01 section 4 reranked 1.00 >= tau_sop. [classifier unsure (flow_confusion 0.37 |
| e14 | s14 | raise_ticket | ask_clarification | R01_NO_ENTITY | No vehicle number or driver ID found in 1 inputs; asked for it. |
| e17 | s17 | reply_sop | raise_ticket | R12_GUARD_FAIL | Draft reply failed safety; sent safe template and escalated. (safety=Controversial) |
| e23 | s23 | hold_for_approval | raise_ticket | R08_BUG_TICKET | Classified as bug (0.73) in other -> pod-triage-humans; entity MH02AB7781 matched at 1.00. |
| e31 | s30 | ask_clarification | raise_ticket | R08_BUG_TICKET | Classified as bug (0.95) in assignment -> pod-allocation; entity MH01EW6115 matched at 0.95. |
| e41 | v11 | reply_sop | raise_ticket | R12_GUARD_FAIL | Draft reply failed safety; sent safe template and escalated. (safety=Controversial) |

Degraded items (an SIE fallback was used) per arm: none.

## Cost and latency (`full`)

834 SIE calls over 60 messages (13.9 per message); wall 446.5 s with 3 workers.
