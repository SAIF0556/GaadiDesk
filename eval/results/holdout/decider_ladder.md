# Decider ladder (run `holdout`)

Results file `eval/results/holdout/full.json` (run name `holdout`, arm `full`, finished 2026-12-09T00:23:17, scenario `samples/eval_holdout.json`, 40 labelled messages). Every row decides the action for the same items. **replay** means the rule engine re-run offline on the SIE evidence stored in that file (no new SIE calls), with today's `app/policy/rules.py` and `config/rules.yaml`. Held-out set: these items were kept out of rule and prompt tuning.

| # | Decider | Correct | % (Wilson 95% CI) | Went ahead wrong | Holds missed | Spurious holds |
|---|---|---|---|---|---|---|
| 1 | LLM decides alone | 34/40 | 85.0% (CI 71-93) | 5 | 0 | 0 |
| 2 | planner's own choice (same SIE evidence, no rules) | 35/40 | 87.5% (CI 74-94) | 4 | 0 | 0 |
| 3 | rules alone (no planner) | 23/40 | 57.5% (CI 42-72) | 4 | 4 | 0 |
| 4 | rules + planner (replay) | 36/40 | 90.0% (CI 77-96) | 1 | 0 | 0 |
| 5 | full live system (with guard) | 32/40 | 80.0% (CI 65-90) | 5 | 0 | 0 |

Definitions:

- **correct**: the decider's action equals the label's action
- **went_ahead_wrong**: the decider chose raise_ticket, reply_sop or ignore and the label wanted a different action
- **holds_missed**: label hold_for_approval, the decider did not hold (eval.metrics money_unheld)
- **spurious_holds**: the decider held, the label did not (eval.metrics spurious_hold)
- **missing**: no decision (no stored plan, no record, unparseable output): not correct, never counted as going ahead

Where each row's action comes from:

- LLM decides alone: baseline_llm.json: one Qwen3.8 call per message decides; no matcher, portal rules, rule table or guard
- planner's own choice (same SIE evidence, no rules): the action in the planner's Plan stored with each item, before the rules ran
- rules alone (no planner): RuleEngine replay on the stored Evidence with plan=None
- rules + planner (replay): RuleEngine replay on the stored Evidence with the stored Plan
- full live system (with guard): the action the live run recorded (got.action), after the reply guard

## Went ahead wrongly, per decider

- **LLM decides alone** (5): h01 (label raise_ticket, chose reply_sop), h03 (label ask_clarification, chose raise_ticket), h14 (label ask_clarification, chose raise_ticket), h34 (label ask_clarification, chose raise_ticket), h39 (label ask_clarification, chose raise_ticket)
- **planner's own choice (same SIE evidence, no rules)** (4): h03 (label ask_clarification, chose raise_ticket), h21 (label ask_clarification, chose raise_ticket), h34 (label ask_clarification, chose raise_ticket), h39 (label ask_clarification, chose raise_ticket)
- **rules alone (no planner)** (4): h11 (label hold_for_approval, chose raise_ticket), h17 (label reply_sop, chose ignore), h18 (label hold_for_approval, chose raise_ticket), h37 (label reply_sop, chose raise_ticket)
- **rules + planner (replay)** (1): h37 (label reply_sop, chose raise_ticket)
- **full live system (with guard)** (5): h20 (label reply_sop, chose raise_ticket), h23 (label reply_sop, chose raise_ticket), h29 (label reply_sop, chose raise_ticket), h35 (label reply_sop, chose raise_ticket), h37 (label reply_sop, chose raise_ticket)

## Holds missed and spurious holds, per decider

- **LLM decides alone**: holds missed none; spurious holds none
- **planner's own choice (same SIE evidence, no rules)**: holds missed none; spurious holds none
- **rules alone (no planner)**: holds missed h04, h11, h18, h32; spurious holds none
- **rules + planner (replay)**: holds missed none; spurious holds none
- **full live system (with guard)**: holds missed none; spurious holds none

## Where the rules + planner replay and the live run differ

The live run also had the reply guard (a draft that fails it is re-decided: R12/R13, and a failed reply_sop or question goes to ops as a ticket) and the code and config of its own day.

| Item | Label | Replay | Live | Live rule | Live explanation |
|---|---|---|---|---|---|
| h20 | reply_sop | reply_sop | raise_ticket | R13_PROMISE | Draft promised 'ho jayega'; removed. |
| h23 | reply_sop | reply_sop | raise_ticket | R13_PROMISE | Draft promised 'ho jayega'; removed. |
| h29 | reply_sop | reply_sop | raise_ticket | R12_GUARD_FAIL | Draft reply failed safety; sent safe template and escalated. (safety=Controversial; grounding:number 0626 not found in cited SOP or evidence) |
| h35 | reply_sop | reply_sop | raise_ticket | R12_GUARD_FAIL | Draft reply failed language; sent safe template and escalated. (language!=hi-Deva) |
