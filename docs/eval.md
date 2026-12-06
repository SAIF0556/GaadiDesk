# Evaluation

Everything on this page was produced by the code in `eval/` and is reproducible with real SIE calls:

```bash
for arm in full no_rerank no_decide no_ocr_fix no_portal_rules decide_on_gloss; do
  uv run python eval/run_eval.py --arm $arm --run latest --workers 3; done
uv run python eval/report.py                 # eval/results/latest/report.md + metrics.json
uv run python eval/matcher_ablation.py       # eval/results/latest/matcher_ablation.md (no SIE calls)
uv run python eval/replay_rules.py --sweep   # offline rule replay on stored evidence, threshold grid
uv run python eval/calibrate_thresholds.py   # 2-fold cross-validated module_top / module_margin check (no SIE calls)
```

## What is measured

`samples/eval_main.json` holds 60 synthetic messages in Hinglish, Devanagari and English (composition in `samples/README.md`), labels in `samples/eval_main.labels.json`. Each message is its own incident, run through the real pipeline against a fresh mock Fleet Portal and ticketing service with real SIE calls and a fake WhatsApp adapter. Nothing from the labels is visible to the agent. The headline is **correct action** (`decision.action` equals the label), computed from the decision record, never from the planner's draft. Definitions of the other columns are in `eval/metrics.py`.

## Read this before trusting any number

- **Development set.** The thresholds, entity filters, the rule tie-break and the prompts were tuned while looking at these same 60 items (after a first live run scored 53% and a second 61.7%; the later rule changes below were made after looking at the misses too). The 95.0% below is therefore optimistic for unseen traffic. No held-out set has been run with live SIE calls. An offline replay of the rules on stored evidence scored 26/30 on e01-e30 and 28/30 on e31-e60, but all 60 had been inspected by then.
- **Synthetic.** The messages are written by us, voice notes are text-to-speech, screenshots and PDFs are rendered by us. OCR and ASR are likely easier than on real field photos and accents.
- **Small.** With 60 items a difference of one or two is noise (Wilson 95% intervals are in the table).
- **One label conflict.** e31 expects a quoted bare "6115" to trigger a confirmation question, while demo case D8 expects the same pattern to resolve through the quote and merge into the open ticket. The code follows D8, so e31 is a miss and counts as the single false accept.
- **Planner.** Runs used `Qwen/Qwen3.8-27B-FP8` on SIE. The Claude planner path was not run.
- **Run-to-run variation.** Live SIE answers are not bit-stable. Before the last round of fixes the `full` arm scored 53/60 live while an offline replay of the same rules on the earlier evidence gave 54/60. In the final run, e10 flipped from wrong to right (the planner's draft was caught by R13_PROMISE and ticketed) without any change aimed at it, so of the 4 items `full` gained against the previous run (53/60 to 57/60), 3 are the intended fixes (e17, e41, e23) and 1 is noise. The `no_ocr_fix` arm differs from `full` on e10 and e17, which are the same planner and guard variation, not matching.
- **Arms that hit SIE failures were re-run.** In the first pass of the last run, three arms (`no_ocr_fix`, `no_portal_rules`, `decide_on_gloss`) were run concurrently with others and 6-9 items each fell back to templates (`sie.extract`, planner and guard unavailable, p95 latency near 10 minutes). Those results were discarded and the arms re-run one at a time; the tables show the clean re-runs, with no degraded items in any arm.
- **A bug the ablation found.** The first `no_rerank` run lost 15 items to a numpy-float serialisation error in the error-code matcher (it also affects the production path when the reranker is down). It is fixed and covered by a test; the table shows the re-run.

## Results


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

## Module thresholds: calibration check (no change)

Hypothesis: `module_top` 0.45 / `module_margin` 0.10 are too strict for Decide's diffuse module probabilities, so the agent asks instead of routing. `eval/calibrate_thresholds.py` tests this offline on the stored `full` evidence (60 items, no SIE calls). It replays the exact module condition of `RuleEngine._module` and scores each confident route as correct (labelled module), wrong (another module, or any module when the item has none) or asked. Utility is correct minus 3 x wrong, because a wrong confident route is worse than a question. Money guard: no candidate may have more wrong routes touching payouts or maintenance (invoices) than the current config. Selection: tune on odd-numbered items, report on even, and vice versa; take every grid point within one item of the best (the plateau) and pick the one closest to the current config; reject an optimum that beats a neighbouring `module_top` by more than one item (a spike).

What the evidence shows:

- The distribution is bimodal, not diffuse. Of 52 items with a label module, the 37 where Decide's top module is right have a median top probability of 0.64 (p10 0.50); the 15 where it is wrong have a median of 0.24 (p90 0.49). Wrong tops are mostly near-uniform noise (0.21 to 0.27 over 9 modules); the diffuse cases are mostly items where the module is not decisive anyway (SOP questions, no-label chatter).
- The current 0.45 sits in the middle of the only real gap: the highest wrong top below it is 0.39 (e11, a payouts mis-route of a maintenance item) and the lowest right top above it is 0.496. Anything from 0.40 to 0.45 scores the same on all 60 items; 0.30 to 0.35 costs 3 utility; 0.20 with margin 0.00 costs 58 utility (it routes all 60 items: 37 right but 23 wrong, 8 of them touching payouts or maintenance, against 3 and 2 now) and end-to-end action accuracy by rule replay falls from 54/60 to 51/60. Loosening does not help: 54/60 is flat for `module_top` 0.20 to 0.55 at margin 0.10.
- Cross-validation: both folds independently pick `module_top` 0.50 / `module_margin` 0.10, scoring +5 utility held-out (2 fewer wrong routes across the two held-out folds, both money-related). That is an artefact, not a gain: the cut would sit between e10 (wrong, top 0.4887) and e48 (right, top 0.4957), 0.007 apart, below the run-to-run variation of a live model, and utility at 0.50 beats both 0.45 and 0.55 by 5, so it is an isolated spike. Action accuracy is unchanged at 54/60.

Decision: thresholds left at `module_top` 0.45 and `module_margin` 0.10 (`config/rules.yaml` untouched). The "asks instead of routing" behaviour seen on this set comes mostly from items whose top module probability is 0.2 to 0.3, where a route would be a coin flip among nine modules; the safer way to reduce questions there is a better module signal (a different criteria wording in `config/modules.yaml`, or pooling), not a lower bar. Caveats: one run of 60 synthetic items, labels written by us, development set, only the Decide module question; re-run `eval/calibrate_thresholds.py` on the next live run or on real redacted messages.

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
2. Improve the module signal rather than the thresholds: Decide's module probabilities are diffuse on short Hinglish, so some incidents fall to the `pod-triage-humans` fallback, but the calibration check above found no threshold change that routes more without new wrong routes (see "Module thresholds: calibration check").
3. Qwen3Guard rates the correct SOP replies of e17 and e41 "Controversial / Non-violent Illegal Acts" (it reads a BH-series vehicle-registration how-to as fraud; the same verdict came back for the English text, with the example number removed, and with "add" for "create", so the wording is not the cause). Policy now: for planner `reply_sop` text only, "Controversial" in {PII, Non-violent Illegal Acts} is overruled when every sentence is built from the cited SOP chunks and the reply has no money wording, link, promise, action claim, PII or foreign ID. Other categories, "Unsafe", a missing category or verdict still block. Re-run the eval to measure the effect.
4. Portal-write requests now hold regardless of the classifier's kind (`app/policy/portal_write.py`, rule R11); the detector is regex-based and its Hindi-script coverage is thin, so polite forms such as "kya aap deactivate kar sakte ho?" are not held. Re-test on real messages.
