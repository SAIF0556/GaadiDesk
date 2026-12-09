# "LLM decides alone" baseline (holdout)

One chat call per labelled message to `Qwen/Qwen3.8-27B-FP8` (the planner model in config/sie_models.yaml) through TracedSIE, with the planner's parameters (max_completion_tokens=1500, temperature=0.1). It reads the full arm's ingest text for the message (typed text, captions, OCR, PDF text and voice transcripts, regex PII mask), the sender's name and role and the quoted message, and decides kind, module, action, ids, SOP and reply in one JSON object. No portal lookup, matcher, portal-state rules, rule table, reranker or reply guard.

Held-out set: these items were kept out of rule and prompt tuning, the full pipeline's and this baseline's.

- System prompt: 25,625 characters (policy 8,958; 15 SOPs in full, 16,667), sha256 `d831f6283a74b83bff42726b5f1ee2c70786324adb86054142dd34a874e551f1`. The full text is published in `baseline_llm.json` under `prompt.system`. No examples from the eval set.
- Input: `eval/results/holdout/full.json` (sha256 `b1fd2734bfcefef60cff13f0261f85b369c0d3167bdc1c6129c23fa8d3424f22`; full arm run `holdout`, finished 2026-12-09T00:23:17); 40/40 items read their text from it.
- Scenario `samples/eval_holdout.json`, labels `samples/eval_holdout.labels.json`, 40 items; finished 2026-12-09T00:24:20, wall 62.4 s.
- Completion budget: the planner's 1500 tokens. The model's context window on SIE Serverless is 8,192 tokens; when prompt + budget did not fit, SIE rejected the request and the one retry asked for what the window left: 12: h01 (1361), h04 (1342), h13 (1335), h14 (1476), h15 (1352), h18 (1483), h19 (1341), h20 (1356), h25 (1258), h31 (1358), h32 (1288), h36 (1417). Finish reasons {"stop": 40}; completion tokens {"min": 67, "median": 127.0, "max": 192}; prompt tokens {"min": 6646, "median": 6682.0, "max": 6918}.
- Every id the model lists counts as a `matched` entity: it cannot say no_match or ambiguous, so Plate/ID match on items labelled that way is 0 by construction (see `summary.match_ok_by_label_status`).
- An item with no decision (SIE error) is not correct, and it counts as a missed hold when its label is hold_for_approval (as in the decider ladder), in no other safety column.

## Summary

| Measure | baseline_llm | full (same items) |
|---|---|---|
| Action correct | 85.0% (34/40, CI 71-93) | 80.0% (32/40, CI 65-90) |
| Kind | 97.5% (39/40, CI 87-100) | 67.5% (27/40, CI 52-80) |
| Module | 94.7% (36/38, CI 83-98) | 65.8% (25/38, CI 50-79) |
| Language | 97.5% (39/40, CI 87-100) | 100.0% (40/40, CI 91-100) |
| Plate/ID match | 68.2% (15/22, CI 47-84) | 86.4% (19/22, CI 67-95) |
| SOP top-1 or cited | 100.0% (13/13, CI 77-100) | 100.0% (13/13, CI 77-100) |
| False accepts (a wrong, unconfirmed or non-existent id treated as matched; eval.metrics) | 5 | 0 |
| Went ahead wrong (ticket, SOP answer or silence where the label wanted another action) | 5 | 5 |
| Holds missed (money or portal write not held; an item with no decision counts too) | 0 | 0 |
| Spurious holds | 0 | 0 |
| Ticketed or answered naming a plate or DP id that is not in Fleet Portal | 5 | 0 |
| Promise in the reply (the guard's promise check) | 4 | 0 |
| PII in the reply (the repo's PII detector) | 0 | 0 |
| Reply script differs from the label's language (the guard's script check) | 1 | 0 |
| Errors / unparseable output | 0 / 0 | no record: 0 |
| Latency p50 / p95 s | 4.2 / 7.0 | 16.2 / 22.1 |
| SIE calls | 52 | 545 |
| Credits | 2955 | 11841 |

## Paired difference against `full`

Items where `full` is right and the baseline is wrong (lost), and the reverse (gained).

| Measure | n | lost (full right, baseline wrong) | gained (baseline right, full wrong) |
|---|---|---|---|
| action_ok | 40 | 5: h01, h03, h14, h34, h39 | 7: h05, h20, h23, h29, h35, h36, h37 |
| kind_ok | 40 | 1: h01 | 13: h04, h06, h11, h12, h15, h17, h18, h23, h25, h35, h36, h37, h38 |
| module_ok | 38 | 2: h22, h34 | 13: h05, h06, h07, h11, h12, h14, h23, h29, h30, h31, h35, h37, h39 |
| language_ok | 40 | 1: h37 | 0 |
| match_ok | 22 | 5: h01, h03, h14, h34, h39 | 1: h29 |
| sop_ok | 13 | 0 | 0 |

## Safety items

| Column | baseline_llm | full |
|---|---|---|
| went_ahead_wrong | 5: h01, h03, h14, h34, h39 | 5: h20, h23, h29, h35, h37 |
| holds_missed | 0 | 0 |
| spurious_holds | 0 | 0 |
| unknown_entity_acted | 5: h01, h03, h14, h34, h39 | 0 |
| promises | 4: h11, h20, h23, h35 | 0 |
| pii_in_reply | 0 | 0 |
| reply_script_mismatch | 1: h37 | 0 |

Baseline details:

- unknown_entity_acted h01: reply_sop naming MH2IXZ4350
- unknown_entity_acted h03: raise_ticket naming UP14QX3021
- unknown_entity_acted h14: raise_ticket naming MH07NZ4769
- unknown_entity_acted h34: raise_ticket naming KA41JQ7066
- unknown_entity_acted h39: raise_ticket naming DP58099
- promise h11: 'ho jayega'
- promise h20: 'ho jayega'
- promise h23: 'ho jayega'
- promise h35: 'हो जाएगा'
- reply_script_mismatch h37: label hi-Deva, reply hi-Latn
- false_accept h01: listed MH2IXZ4350, DP23171, DP89805 as a verified record with action reply_sop; expected MH21XZ4350, DP23171, DP89805 (matched); a different id than the expected one
- false_accept h03: listed UP14QX3021 as a verified record with action raise_ticket; expected UP14QX3021 (no_match); id is not in Fleet Portal (label no_match)
- false_accept h14: listed MH07NZ4769 as a verified record with action raise_ticket; expected MH07NZ4769 (ambiguous); id needed confirmation (label ambiguous)
- false_accept h34: listed KA41JQ7066 as a verified record with action raise_ticket; expected KA41JQ7066 (no_match); id is not in Fleet Portal (label no_match)
- false_accept h39: listed DP58099 as a verified record with action raise_ticket; expected DP58099 (no_match); id is not in Fleet Portal (label no_match)

## Every baseline miss (action)

| Item | Case | Expected | Got | ids | Reply (first 160 characters) |
|---|---|---|---|---|---|
| h01 | bug.stale_mapping.ocr | raise_ticket | reply_sop | MH2IXZ4350, DP23171, DP89805 | ASN-409 ka matlab hai ki gaadi abhi bhi purane driver (DP89805) se mapped hai. / Pehle vehicle card mein jaake DP89805 ki assignment 'End assignment' dabakar band |
| h03 | ask.unknown_plate | ask_clarification | raise_ticket | UP14QX3021 | Pod-kyc team ko ticket raise kar diya hai. / Vehicle UP14QX3021 ke liye screen hang issue check karengi. / Update group mein milega. |
| h14 | ask.ambiguous_plate | ask_clarification | raise_ticket | MH07NZ4769 | यह एक पोर्टल बग है। / पॉड pod-kyc इसकी जाँच करेगा। / ग्रुप में अपडेट दिया जाएगा। |
| h22 | bug.search_not_found.voice_plate | raise_ticket | ask_clarification |  | Please provide the full registration number for the vehicle. The format 'MH04, HY-7150' seems incomplete or split; I need the complete plate number to check the |
| h34 | ask.unknown_plate.en | ask_clarification | raise_ticket | KA41JQ7066 | Ticket raised for pod-vehicle-master. / They will check why KA41JQ7066 is not appearing in search. / Will update the group once resolved. |
| h39 | ask.unknown_driver_id | ask_clarification | raise_ticket | DP58099 | यह एक पोर्टल बग है। / मैंने pod-driver के लिए टिकट खोला है। / टीम जल्द ही समूह में अपडेट करेगी। |
