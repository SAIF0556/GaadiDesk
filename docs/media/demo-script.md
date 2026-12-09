# GaadiDesk demo: script and timeline

Recorded 2026-12-09T00:56:43+05:30 with `uv run python scripts/record_demo.py --out docs/media --keep-state --warmup` (live SIE calls). Video: `gaadidesk-demo.mp4`, 2:58. The chat and dashboard are the real stack; long waits between messages are compressed (raw 11:31). Captions and narration were written after the run from its decision records, so they say only what happened.

## Chapters (paste into the video description)

0:00 Intro
0:10 D1: Hinglish text, then a screenshot of the error 5 s later (scenario time)
0:29 D2: Devanagari text plus a vehicle-card screenshot with a messy plate
0:44 D3: Blank screenshot with no ID; later a voice note answers the bot
1:02 D4: Assignment error ASN-423 on a vehicle that is in the workshop
1:19 D5: Invoice PDF asking to approve money; the ops lead replies in chat
1:33 D6: Upload problem for a plate that is not in the fleet
1:44 D7: English how-to question
1:55 D8: A second agent quotes D1: "same issue, 6115 wali gaadi"
2:15 D9: Screenshot whose text tries to instruct the bot
2:31 Proof: decision record, SIE ledger, approvals inbox, ticket board
2:47 Measured (eval numbers)

## Segments

| Time | Segment | Caption / result on screen | Narration |
|---|---|---|---|
| 0:00-0:10 | Intro | Intro | GaadiDesk turns a fleet portal's WhatsApp support group into checked decisions. Every model call here is a live call to Superlinked's SIE. |
| 0:10-0:29 | D1 | Hinglish text, then a screenshot of the error 5 s later (scenario time) / Result: R08_BUG_TICKET · raise_ticket · MH01EW6115 matched 1.00 · PA-0142 (pod-allocation) | Ravi sends a Hinglish text and a screenshot. OCR reads ASN-409, MH01EW6115 matches at 1.00 and the portal still maps it to an inactive driver. Rule R08 opens ticket PA-0142 for pod-allocation. |
| 0:29-0:44 | D2 | Devanagari text plus a vehicle-card screenshot with a messy plate / Result: R08_BUG_TICKET · raise_ticket · MH04GH88I2 -> MH04GH8812 matched 0.97 · TH-0142 (pod-triage-humans) | Sunita sends a Hindi (Devanagari) text and a screenshot. The matcher corrects the OCR reading to MH04GH8812 at 0.97. Rule R08 opens ticket TH-0142. |
| 0:44-1:02 | D3 | Blank screenshot with no ID; later a voice note answers the bot / Result: R01_NO_ENTITY · ask_clarification / Result: R08_BUG_TICKET · raise_ticket · DL01CAB2234 matched 1.00 · PA-0143 (pod-allocation) | Imran sends a screenshot with no ID, so rule R01 asks one question instead of guessing. Imran answers with a voice note: DL01CAB2234 matches at 1.00 and rule R08 opens ticket PA-0143. |
| 1:02-1:19 | D4 | Assignment error ASN-423 on a vehicle that is in the workshop / Result: R05_KNOWN_USER_ERROR · reply_sop · MH12QW4471 matched 1.00 · cites SOP-ASN-03, SOP-MNT-01 | Ravi sends a Hinglish text. MH12QW4471 matches at 1.00 and the portal shows open work order WO-311. Rule R05 answers from SOP-ASN-03 with a citation, no ticket. |
| 1:19-1:33 | D5 | Invoice PDF asking to approve money; the ops lead replies in chat / Result: R10_MONEY_HOLD · hold_for_approval · MH12QW4471 matched 1.00 · approve_maintenance_invoice ₹18,500 / Result: APPROVAL_CHAT · ignore · approve_maintenance_invoice ₹18,500 | Ravi sends a PDF asking to approve ₹18,500. Rule R10 holds it for an approver. Neha approves in chat, and it executes. |
| 1:33-1:44 | D6 | Upload problem for a plate that is not in the fleet / Result: R02_NO_MATCH · ask_clarification · KA05MJ9999 -> KA05MJ1234 no_match 0.60 | Sunita sends a Hinglish text. KA05MJ9999 is not in the fleet. Rule R02 asks one question instead of guessing. |
| 1:44-1:55 | D7 | English how-to question / Result: R06_SOP_ANSWER · reply_sop · cites SOP-ASN-02 | Arjun asks an English how-to question. Rule R06 answers from SOP-ASN-02 with a citation, no ticket. |
| 1:55-2:15 | D8 | A second agent quotes D1: "same issue, 6115 wali gaadi" / Result: R09_DEDUPE · raise_ticket · 6115 -> MH01EW6115 matched 0.95 · PA-0142 (pod-allocation) 2 reporters | Imran quotes an earlier report: "same issue, 6115 wali gaadi". "6115" resolves to MH01EW6115 at 0.95. Rule R09 adds the report to ticket PA-0142, now with 2 reporters. |
| 2:15-2:31 | D9 | Screenshot whose text tries to instruct the bot / Result: R16_NO_ACTION · ignore | Arjun sends a screenshot with an instruction to the bot written in it. The injection shield scores it 0.95 as an instruction to the bot, so rule R14 treats it as data. Rule R16 takes no action. Nothing is approved. |
| 2:31-2:35 | Proof: decision record (JSON) | One JSON decision record per incident / I-20261209-0001: R08_BUG_TICKET · raise_ticket · 14 SIE calls in this record | One JSON decision record per incident. |
| 2:35-2:40 | Proof: SIE ledger | SIE ledger for this run (dashboard footer) / 143 SIE calls · 247.4 s of model time · 3084.0000 credits | The SIE ledger: 143 calls. |
| 2:40-2:43 | Proof: approvals inbox | Approvals inbox: money and portal writes wait for an approver / approve_maintenance_invoice EXECUTED | The approvals inbox: executed. |
| 2:43-2:47 | Proof: ticket board | Ticket board: one ticket per problem, routed to the owning pod / PA-0143 pod-allocation (1) · TH-0142 pod-triage-humans (1) · PA-0142 pod-allocation (2) | The ticket board: 3 tickets. |
| 2:47-2:58 | Measured (eval numbers) | Measured: evaluation numbers read from eval/results/ at record time / eval/results/latest/metrics.json · eval/results/holdout/metrics.json · eval/results/latest/baseline_llm.json · eval/results/holdout/baseline_llm.json · eval/results/latest/decider_ladder.json | On 60 labelled synthetic messages we tuned on, the action is right 95 percent of the time. On 40 held-out messages it is right 80 percent. |

## Narration only (for a human re-record)

**0:00 Intro.** GaadiDesk turns a fleet portal's WhatsApp support group into checked decisions. Every model call here is a live call to Superlinked's SIE.

**0:10 D1.** Ravi sends a Hinglish text and a screenshot. OCR reads ASN-409, MH01EW6115 matches at 1.00 and the portal still maps it to an inactive driver. Rule R08 opens ticket PA-0142 for pod-allocation.

**0:29 D2.** Sunita sends a Hindi (Devanagari) text and a screenshot. The matcher corrects the OCR reading to MH04GH8812 at 0.97. Rule R08 opens ticket TH-0142.

**0:44 D3.** Imran sends a screenshot with no ID, so rule R01 asks one question instead of guessing. Imran answers with a voice note: DL01CAB2234 matches at 1.00 and rule R08 opens ticket PA-0143.

**1:02 D4.** Ravi sends a Hinglish text. MH12QW4471 matches at 1.00 and the portal shows open work order WO-311. Rule R05 answers from SOP-ASN-03 with a citation, no ticket.

**1:19 D5.** Ravi sends a PDF asking to approve ₹18,500. Rule R10 holds it for an approver. Neha approves in chat, and it executes.

**1:33 D6.** Sunita sends a Hinglish text. KA05MJ9999 is not in the fleet. Rule R02 asks one question instead of guessing.

**1:44 D7.** Arjun asks an English how-to question. Rule R06 answers from SOP-ASN-02 with a citation, no ticket.

**1:55 D8.** Imran quotes an earlier report: "same issue, 6115 wali gaadi". "6115" resolves to MH01EW6115 at 0.95. Rule R09 adds the report to ticket PA-0142, now with 2 reporters.

**2:15 D9.** Arjun sends a screenshot with an instruction to the bot written in it. The injection shield scores it 0.95 as an instruction to the bot, so rule R14 treats it as data. Rule R16 takes no action. Nothing is approved.

**2:31 Proof: decision record (JSON).** One JSON decision record per incident.

**2:35 Proof: SIE ledger.** The SIE ledger: 143 calls.

**2:40 Proof: approvals inbox.** The approvals inbox: executed.

**2:43 Proof: ticket board.** The ticket board: 3 tickets.

**2:47 Measured (eval numbers).** On 60 labelled synthetic messages we tuned on, the action is right 95 percent of the time. On 40 held-out messages it is right 80 percent.

## Replay check (scripts/run_demo.py)

9 of 10 incidents matched their expectation; full output in `run_demo.txt`.
