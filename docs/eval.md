# Evaluation

Everything on this page was produced by the code in `eval/` and is reproducible with real SIE calls:

```bash
for arm in full no_rerank no_decide no_ocr_fix no_portal_rules decide_on_gloss; do
  uv run python eval/run_eval.py --arm $arm --run latest --workers 3; done
uv run python eval/report.py                 # eval/results/latest/report.md + metrics.json
uv run python eval/matcher_ablation.py       # eval/results/latest/matcher_ablation.md (no SIE calls)
uv run python eval/replay_rules.py --sweep   # offline rule replay on stored evidence, threshold grid
```

## What is measured

`samples/eval_main.json` holds 60 synthetic messages in Hinglish, Devanagari and English (composition in `samples/README.md`), labels in `samples/eval_main.labels.json`. Each message is its own incident, run through the real pipeline against a fresh mock Fleet Portal and ticketing service with real SIE calls and a fake WhatsApp adapter. Nothing from the labels is visible to the agent. The headline is **correct action** (`decision.action` equals the label), computed from the decision record, never from the planner's draft. Definitions of the other columns are in `eval/metrics.py`.

## Read this before trusting any number

- **Development set.** The thresholds, entity filters, the rule tie-break and the prompts were tuned while looking at these same 60 items (after a first live run scored 53% and a second 61.7%). The 88.3% below is therefore optimistic for unseen traffic. No held-out set has been run with live SIE calls. An offline replay of the rules on stored evidence scored 26/30 on e01-e30 and 28/30 on e31-e60, but all 60 had been inspected by then.
- **Synthetic.** The messages are written by us, voice notes are text-to-speech, screenshots and PDFs are rendered by us. OCR and ASR are likely easier than on real field photos and accents.
- **Small.** With 60 items a difference of one or two is noise (Wilson 95% intervals are in the table).
- **One label conflict.** e31 expects a quoted bare "6115" to trigger a confirmation question, while demo case D8 expects the same pattern to resolve through the quote and merge into the open ticket. The code follows D8, so e31 is a miss and counts as the single false accept.
- **Planner.** Runs used `Qwen/Qwen3.8-27B-FP8` on SIE. The Claude planner path was not run.
- **Run-to-run variation.** Live SIE answers are not bit-stable. The first `full` run after the last rule change scored 53/60; replaying the same rules offline on the earlier evidence gave 54/60.
- **A bug the ablation found.** The first `no_rerank` run lost 15 items to a numpy-float serialisation error in the error-code matcher (it also affects the production path when the reranker is down). It is fixed and covered by a test; the table shows the re-run.

## Results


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

## Matcher-only ablation (no SIE)

Every vehicle of the seeded mock portal (1200) corrupted five systematic ways (seed 7); no SIE calls. `resolved_correct` = matched to the right vehicle with no question. `asked_with_right_candidate` = the sender is asked to confirm and the right plate is offered. `false_accept` = matched to a different vehicle (the dangerous outcome). `abstained_other` = no match or ambiguous without the right candidate.

| Corruption | n | Arm | resolved_correct | asked_with_right_candidate | false_accept | abstained_other |
|---|---|---|---|---|---|---|
| ocr_digit_slot | 648 | `full` | 491 | 157 | 0 | 0 |
| ocr_digit_slot | 648 | `no_ocr_fix` | 491 | 154 | 0 | 3 |
| ocr_double | 629 | `full` | 620 | 9 | 0 | 0 |
| ocr_double | 629 | `no_ocr_fix` | 0 | 624 | 0 | 5 |
| ocr_letter_slot | 216 | `full` | 215 | 1 | 0 | 0 |
| ocr_letter_slot | 216 | `no_ocr_fix` | 215 | 0 | 0 | 1 |
| wrong_digit | 650 | `full` | 644 | 2 | 0 | 4 |
| wrong_digit | 650 | `no_ocr_fix` | 644 | 2 | 0 | 4 |
| dropped_char | 635 | `full` | 408 | 225 | 0 | 2 |
| dropped_char | 635 | `no_ocr_fix` | 408 | 225 | 0 | 2 |

Slot-aware costs matter when a plate has two look-alike errors (a blurry screenshot): the sender is not asked to confirm. On single errors both matchers resolve the plate, and neither produced a false accept.

## What I would do next

1. Collect 50 to 100 real redacted messages and re-measure with thresholds frozen first.
2. Recalibrate the module thresholds (`module_top`, `module_margin`): Decide's module probabilities are diffuse on short Hinglish, so some incidents fall to the `pod-triage-humans` fallback.
3. Qwen3Guard rates the correct SOP replies of e17 and e41 "Controversial / Non-violent Illegal Acts" (it reads a BH-series vehicle-registration how-to as fraud; the same verdict came back for the English text, with the example number removed, and with "add" for "create", so the wording is not the cause). Policy now: for planner `reply_sop` text only, "Controversial" in {PII, Non-violent Illegal Acts} is overruled when every sentence is built from the cited SOP chunks and the reply has no money wording, link, promise, action claim, PII or foreign ID. Other categories, "Unsafe", a missing category or verdict still block. Re-run the eval to measure the effect.
4. Make portal-write requests hold regardless of the classifier's kind (e23).
