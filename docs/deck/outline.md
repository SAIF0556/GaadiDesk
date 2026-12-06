# Pitch deck outline (10 slides) and demo shot list

You make the deck and the video; this is the content to put in them. Numbers come from `eval/results/latest/report.md`; say "development set" out loud wherever you quote them.

## Slides
1. **Title.** GaadiDesk: WhatsApp support triage for a fleet portal. Infer-a-Thon Track 1. One line: "Field agents report; GaadiDesk decides bug or how-to, finds the vehicle, routes to the owning pod."
2. **The problem.** One WhatsApp group, Hinglish, screenshots, voice notes, repeats, someone reads everything by hand. Show the real shape of a message: `MH01EW6115 assign nahi ho rahi, error aa raha hai` plus a screenshot.
3. **What it does.** The four README lines: Workflow, Input, Action, Proof.
4. **Architecture.** One diagram: simulator, webhook, burst buffer, state machine, SIE calls, rule table, guard, ticket / hold / reply. Message: the LLM proposes, code decides.
5. **Where SIE does the work.** The models table from the README (11 models, six visible points: Whisper, LightOnOCR, docling, gliner2, Decide, bge-m3 + reranker, Qwen3Guard). Footer: "about 14 SIE calls per message".
6. **Matching that abstains.** D2: OCR `MH04GH88I2` corrected to `MH04GH8812` with the reason shown; D6: `KA05MJ9999` not in the portal so it says so and asks. Matcher-only ablation: with two look-alike errors, 620 of 629 resolve without a question (0 with plain edit distance); zero false accepts either way.
7. **Domain decisions.** D4: "assign nahi ho rahi" on a vehicle with an open work order is expected behaviour, answered from the SOP, not ticketed (R05). D8: repeat report merges into PA-0142. D5: the ₹18,500 invoice is held; approval by quoting the hold message.
8. **Measured.** The arms table: full 95.0% correct action (57/60); without the reranker 68.3%; without portal rules 85.0%; Decide changes the final action by about one item (56/60 without) but improves bug-vs-how-to labelling (40/60 vs 37/60). State plainly: 60 synthetic messages, tuned on, so optimistic.
9. **Honest limits.** Synthetic data, Claude planner path untested, one label conflict, the guard policy was loosened for SOP-grounded text after we saw two misses, so those gains are development numbers; the portal-write detector is regex-based with thin Hindi-script coverage; module routing is weak on short Hinglish. WhatsApp Groups API cannot join an existing large group; go-live is a 1:1 bot number first.
10. **Closest product and next steps.** Pylon is closest; what it does not document is above. Next: real SOPs and 50-100 redacted messages, recalibrate module thresholds, a pilot on a 1:1 number. "Superlinked has permission to republish this project as an example."

## Demo shot list (about 3 minutes, simulator UI on the left, `/ui` on the right)
| Time | Case | Show |
|---|---|---|
| 0:00 | Intro | README four lines, then the stack running |
| 0:20 | D1 | Text then screenshot 5 s later: one incident, OCR reads ASN-409, ticket PA-0142; SIE trace rows and the footer ledger |
| 0:55 | D2 | Devanagari plus vehicle card: messy plate corrected, reason shown |
| 1:20 | D3 | "bhai ye dekho" and a blank screenshot: the agent asks one question; a voice note answers it and the ticket follows |
| 1:50 | D4 | Known user error: SOP answer with citation, no ticket |
| 2:10 | D5 | Invoice PDF: held; approve in chat; executed once |
| 2:35 | D6, D9 | Unknown plate says no match; injection inside a screenshot ignored |
| 2:50 | Proof | Decision JSON, then `eval/results/latest/report.md` arms table |

Replay with `uv run python scripts/run_demo.py --speed 4` (speed 5 or higher can outrun SIE latency: the D3 voice note arrives before the question is sent). Run `scripts/sie_warmup.py` ten minutes before recording.
