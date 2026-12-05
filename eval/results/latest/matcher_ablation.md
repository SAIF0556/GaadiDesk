# Matcher ablation: slot-aware vs plain edit distance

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
