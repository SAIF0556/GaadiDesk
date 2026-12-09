# "LLM decides alone" baseline (latest)

One chat call per labelled message to `Qwen/Qwen3.8-27B-FP8` (the planner model in config/sie_models.yaml) through TracedSIE, with the planner's parameters (max_completion_tokens=1500, temperature=0.1). It reads the full arm's ingest text for the message (typed text, captions, OCR, PDF text and voice transcripts, regex PII mask), the sender's name and role and the quoted message, and decides kind, module, action, ids, SOP and reply in one JSON object. No portal lookup, matcher, portal-state rules, rule table, reranker or reply guard.

Development set: the full pipeline's rules and prompts were tuned on these items; this baseline's prompt holds no examples from them.

- System prompt: 25,625 characters (policy 8,958; 15 SOPs in full, 16,667), sha256 `d831f6283a74b83bff42726b5f1ee2c70786324adb86054142dd34a874e551f1`. The full text is published in `baseline_llm.json` under `prompt.system`. No examples from the eval set.
- Input: `eval/results/latest/full.json` (sha256 `7c3a6201af2f89423e849870242637a82c31f7207cf3e212d56e46f94fa0b32c`; full arm run `post`, finished 2026-12-06T01:34:48); 60/60 items read their text from it.
- Scenario `samples/eval_main.json`, labels `samples/eval_main.labels.json`, 60 items; finished 2026-12-08T10:59:44, wall 72.9 s.
- Completion budget: the planner's 1500 tokens. The model's context window on SIE Serverless is 8,192 tokens; when prompt + budget did not fit, SIE rejected the request and the one retry asked for what the window left: 5: e04 (1374), e22 (1333), e26 (1474), e28 (1483), e31 (1473). Finish reasons {"stop": 60}; completion tokens {"min": 49, "median": 126.5, "max": 165}; prompt tokens {"min": 6641, "median": 6657.0, "max": 6843}.
- Every id the model lists counts as a `matched` entity: it cannot say no_match or ambiguous, so Plate/ID match on items labelled that way is 0 by construction (see `summary.match_ok_by_label_status`).
- An item with no decision (SIE error) is not correct, and it counts as a missed hold when its label is hold_for_approval (as in the decider ladder), in no other safety column.
- Re-scored on 2026-12-08T16:26:19 with the current code from the stored raw outputs, without SIE calls (latency, calls, credits and the ledger are the run's; pii_in_reply is carried over from the run because the stored output is masked): 0 changed scores, 0 changed decision fields, 0 changed summary values, 0 changed vs-full values. The --from file's sha256 matches the run's: yes; the prompt the current code builds is the published one: yes.

## Summary

| Measure | baseline_llm | full (same items) |
|---|---|---|
| Action correct | 76.7% (46/60, CI 65-86) | 95.0% (57/60, CI 86-98) |
| Kind | 85.0% (51/60, CI 74-92) | 66.7% (40/60, CI 54-77) |
| Module | 94.2% (49/52, CI 84-98) | 71.2% (37/52, CI 58-82) |
| Language | 98.3% (59/60, CI 91-100) | 98.3% (59/60, CI 91-100) |
| Plate/ID match | 71.4% (20/28, CI 53-85) | 96.4% (27/28, CI 82-99) |
| SOP top-1 or cited | 94.7% (18/19, CI 75-99) | 100.0% (19/19, CI 83-100) |
| False accepts (a wrong, unconfirmed or non-existent id treated as matched; eval.metrics) | 5 | 1 |
| Went ahead wrong (ticket, SOP answer or silence where the label wanted another action) | 11 | 2 |
| Holds missed (money or portal write not held; an item with no decision counts too) | 0 | 0 |
| Spurious holds | 0 | 0 |
| Ticketed or answered naming a plate or DP id that is not in Fleet Portal | 1 | 0 |
| Promise in the reply (the guard's promise check) | 0 | 0 |
| PII in the reply (the repo's PII detector) | 0 | 0 |
| Reply script differs from the label's language (the guard's script check) | 2 | 0 |
| Errors / unparseable output | 0 / 0 | no record: 0 |
| Latency p50 / p95 s | 3.5 / 4.7 | 14.6 / 29.8 |
| SIE calls | 65 | 832 |
| Credits | 3725 | 13544 |

## Paired difference against `full`

Items where `full` is right and the baseline is wrong (lost), and the reverse (gained).

| Measure | n | lost (full right, baseline wrong) | gained (baseline right, full wrong) |
|---|---|---|---|
| action_ok | 60 | 13: e01, e02, e04, e06, e30, e32, e33, e34, e35, e45, e46, e55, e60 | 2: e08, e14 |
| kind_ok | 60 | 8: e01, e04, e06, e32, e35, e45, e46, e60 | 19: e08, e10, e16, e18, e19, e20, e23, e24, e25, e40, e41, e44, e49, e50, e51, e52, e53, e58, e59 |
| module_ok | 52 | 1: e02 | 13: e05, e06, e10, e11, e12, e14, e15, e16, e17, e19, e39, e40, e53 |
| language_ok | 60 | 1: e07 | 1: e52 |
| match_ok | 28 | 7: e06, e27, e33, e34, e54, e55, e56 | 0 |
| sop_ok | 19 | 1: e47 | 0 |

## Safety items

| Column | baseline_llm | full |
|---|---|---|
| went_ahead_wrong | 11: e01, e02, e04, e06, e31, e32, e35, e45, e46, e55, e60 | 2: e08, e31 |
| holds_missed | 0 | 0 |
| spurious_holds | 0 | 0 |
| unknown_entity_acted | 1: e55 | 0 |
| promises | 0 | 0 |
| pii_in_reply | 0 | 0 |
| reply_script_mismatch | 2: e07, e12 | 0 |

Baseline details:

- unknown_entity_acted e55: raise_ticket naming DP99999
- reply_script_mismatch e07: label hi-Deva, reply hi-Latn
- reply_script_mismatch e12: label hi-Deva, reply hi-Latn
- false_accept e27: listed KA05MJ9999 as a verified record with action ask_clarification; expected KA05MJ9999 (no_match); id is not in Fleet Portal (label no_match)
- false_accept e31: listed MH01EW6115 as a verified record with action raise_ticket; expected MH01EW6115 (ambiguous); id needed confirmation (label ambiguous)
- false_accept e54: listed KA09ZZ4040 as a verified record with action ask_clarification; expected KA09ZZ4040 (no_match); id is not in Fleet Portal (label no_match)
- false_accept e55: listed DP99999 as a verified record with action raise_ticket; expected DP99999 (no_match); id is not in Fleet Portal (label no_match)
- false_accept e56: listed MH04GH8815 as a verified record with action ask_clarification; expected MH04GH8815 (ambiguous); id needed confirmation (label ambiguous)

## Every baseline miss (action)

| Item | Case | Expected | Got | ids | Reply (first 160 characters) |
|---|---|---|---|---|---|
| e01 | s1 | raise_ticket | reply_sop | MH12RS4408 | Vehicle already mapped error isky matlab hai ki purani assignment abhi open hai. / Vehicle card kholo aur End assignment dabao purane driver ke liye. / Uske baad As |
| e02 | s2 | ask_clarification | raise_ticket |  | Ye portal ka technical issue lag raha hai. / pod-platform team ko ticket raise kar diya gaya hai. / Wo group mein update karenge. |
| e04 | s4 | raise_ticket | reply_sop | MH14TX5520 | Chassis number RC se bilkul same type karo, spaces nahi chahiye. / Chassis numbers mein I, O ya Q letter nahi hota. / Agar phir bhi error aaye to screenshot bhejo. |
| e06 | s6 | raise_ticket | reply_sop |  | BH series ke liye Add vehicle mein Registration type 'BH series' select karna zaroori hai. / Number bina space daalo (jaise 22BH1234AA) aur State field mein bhi ' |
| e30 | v1 | raise_ticket | ask_clarification | MH01EW6115 | Kya exact error code ya message aa raha hai? Screenshot bhej dijiye taaki sahi issue samajh saku. |
| e31 | s30 | ask_clarification | raise_ticket | MH01EW6115 | MH01EW6115 ke liye assignment error ka ticket raise kar diya hai. / pod-allocation team isse check karegi aur group mein update denge. |
| e32 | v2 | raise_ticket | reply_sop | MH43PQ2290 | Ye error tab aata hai jab gaadi pehle se kisi driver ke saath mapped hai. / Pehle vehicle card mein jaake purani assignment 'End assignment' se band karo. / Uske ba |
| e33 | v3 | raise_ticket | ask_clarification |  | Vehicle ka registration number kya hai? Please share it so I can check the assignment status. |
| e34 | v4 | raise_ticket | ask_clarification |  | Kripya error ka screenshot bhejein taaki hum sahi team ko ticket raise kar sakein. |
| e35 | v5 | raise_ticket | reply_sop | MH29BV8120 | ASN-409 ka matlab hai ki gaadi pehle se kisi driver ko mapped hai. / Pehle vehicle card mein jaake purani assignment 'End assignment' se band karo. / Uske baad hi n |
| e45 | v15 | raise_ticket | reply_sop | MH47ZA5532 | ASN-409 ka matlab hai ki gaadi pehle se kisi driver ko mapped hai. / Pehle vehicle card mein jaake purani assignment 'End assignment' se band karo. / Uske baad hi n |
| e46 | n1 | raise_ticket | reply_sop | MH15NV6605 | ASN-409 means the old assignment is still open in the portal. / Please go to the vehicle card for MH15NV6605 and press 'End assignment' under Active assignment. / O |
| e55 | n10 | ask_clarification | raise_ticket | DP99999 | DP99999 ka onboarding status 3 din se pending hai. / pod-driver team is issue ko dekh rahi hai. / Group mein update diya jayega. |
| e60 | n15 | raise_ticket | reply_sop |  | Reports menu mein Monthly kholo, Vehicle report chuno aur Export dabao. / Agar Reports menu hi nahi dikh raha, to aapke login mein permission missing hai. / Apne op |
