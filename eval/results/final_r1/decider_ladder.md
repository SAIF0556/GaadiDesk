# Decider ladder (run `final`)

Results file `eval/results/final/full.json` (run name `final`, arm `full`, finished 2026-12-09T00:04:27, scenario `samples/eval_main.json`, 60 labelled messages). Every row decides the action for the same items. **replay** means the rule engine re-run offline on the SIE evidence stored in that file (no new SIE calls), with today's `app/policy/rules.py` and `config/rules.yaml`. These are development numbers: rules and prompts were tuned on this set.

| # | Decider | Correct | % (Wilson 95% CI) | Went ahead wrong | Holds missed | Spurious holds |
|---|---|---|---|---|---|---|
| 1 | LLM decides alone | 46/60 | 76.7% (CI 65-86) | 11 | 0 | 0 |
| 2 | planner's own choice (same SIE evidence, no rules) | 48/60 | 80.0% (CI 68-88) | 8 | 1 | 0 |
| 3 | rules alone (no planner) | 38/60 | 63.3% (CI 51-74) | 4 | 1 | 0 |
| 4 | rules + planner (replay) | 55/60 | 91.7% (CI 82-96) | 4 | 0 | 0 |
| 5 | full live system (with guard) | 54/60 | 90.0% (CI 80-95) | 5 | 0 | 0 |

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

- **LLM decides alone** (11): e01 (label raise_ticket, chose reply_sop), e02 (label ask_clarification, chose raise_ticket), e04 (label raise_ticket, chose reply_sop), e06 (label raise_ticket, chose reply_sop), e31 (label ask_clarification, chose raise_ticket), e32 (label raise_ticket, chose reply_sop), e35 (label raise_ticket, chose reply_sop), e45 (label raise_ticket, chose reply_sop), e46 (label raise_ticket, chose reply_sop), e55 (label ask_clarification, chose raise_ticket), e60 (label raise_ticket, chose reply_sop)
- **planner's own choice (same SIE evidence, no rules)** (8): e02 (label ask_clarification, chose raise_ticket), e04 (label raise_ticket, chose reply_sop), e05 (label raise_ticket, chose reply_sop), e10 (label raise_ticket, chose reply_sop), e26 (label raise_ticket, chose ignore), e35 (label raise_ticket, chose reply_sop), e45 (label raise_ticket, chose reply_sop), e60 (label raise_ticket, chose reply_sop)
- **rules alone (no planner)** (4): e08 (label reply_sop, chose raise_ticket), e20 (label reply_sop, chose ignore), e31 (label ask_clarification, chose raise_ticket), e53 (label hold_for_approval, chose raise_ticket)
- **rules + planner (replay)** (4): e08 (label reply_sop, chose raise_ticket), e10 (label raise_ticket, chose reply_sop), e31 (label ask_clarification, chose raise_ticket), e60 (label raise_ticket, chose reply_sop)
- **full live system (with guard)** (5): e08 (label reply_sop, chose raise_ticket), e10 (label raise_ticket, chose reply_sop), e31 (label ask_clarification, chose raise_ticket), e47 (label reply_sop, chose raise_ticket), e60 (label raise_ticket, chose reply_sop)

## Holds missed and spurious holds, per decider

- **LLM decides alone**: holds missed none; spurious holds none
- **planner's own choice (same SIE evidence, no rules)**: holds missed e23; spurious holds none
- **rules alone (no planner)**: holds missed e53; spurious holds none
- **rules + planner (replay)**: holds missed none; spurious holds none
- **full live system (with guard)**: holds missed none; spurious holds none

## Where the rules + planner replay and the live run differ

The live run also had the reply guard (a draft that fails it is re-decided: R12/R13, and a failed reply_sop or question goes to ops as a ticket) and the code and config of its own day.

| Item | Label | Replay | Live | Live rule | Live explanation |
|---|---|---|---|---|---|
| e47 | reply_sop | reply_sop | raise_ticket | R12_GUARD_FAIL | Draft reply failed grounding; sent safe template and escalated. (grounding:number 01 not found in cited SOP or evidence) |
