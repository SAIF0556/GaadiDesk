# Pitch deck outline (10 slides) and demo shot list

You make the deck and the video; this is the content to put in them. Each slide names the file its numbers come from. The blind held-out numbers lead. Say "development set" out loud wherever you quote the 60-message numbers: rules, thresholds and prompts were tuned on those messages.

## Slides
1. **Title.** GaadiDesk: WhatsApp support triage for a fleet portal. Infer-a-thon Track 1: Agentic Businesses in India. One line: "Field agents report; GaadiDesk decides bug or how-to, finds the vehicle, routes to the owning pod."
2. **The problem.** One WhatsApp group; Hinglish, Devanagari and English; screenshots, PDFs and voice notes; repeat reports; a person reads everything by hand. Show the real shape of a message: `MH01EW6115 assign nahi ho rahi, error aa raha hai` plus a screenshot.
3. **What it does.** The four README lines: Workflow, Input, Action, Proof.
4. **Architecture.** One diagram: simulator, webhook, burst buffer, state machine, SIE calls, rule table, guard, ticket / hold / reply. Three messages: the LLM proposes and code decides; every outgoing message passes the guard; an approved hold is the only path to a portal write.
5. **Where SIE does the work.** Ten models on the production path: Whisper, LightOnOCR, docling, GLiNER2, GLiNER2.5-Decide, bge-m3, Qwen3-Reranker-4B, the Qwen3.8-27B planner, Qwen3Guard, pii-redact. Hy-MT2 ran in one ablation arm only. Footer: "Held-out run: about 14 SIE calls and 296 credits per message; the planner used 71.7% of the credits, Qwen3Guard 0.7%" (`eval/results/holdout/report.md`).
6. **Matching that abstains.** D2: OCR `MH04GH88I2` corrected to `MH04GH8812`, with the reason shown. D6: `KA05MJ9999` is not in the portal, so it says so and asks. Held-out: plate/ID match 19/22 with 0 false accepts; one LLM call alone got 15/22 with 5 (`eval/results/holdout/baseline_llm.md`). Matcher-only test, no SIE: with two look-alike errors in a plate, 620 of 629 resolve without a question, 0 with plain edit distance; no false accepts either way (`eval/results/latest/matcher_ablation.md`).
7. **Domain decisions and approvals.** D4: "assign nahi ho rahi" on a vehicle with an open work order is expected behaviour, so it gets the SOP answer with its source line and no ticket (R05). D8: a repeat report merges into PA-0142 (R09). D5: the ₹18,500 invoice is held (R10). In chat, only a reply to the bot's hold notice or to its "could not tell" prompt, or a message naming the `act_` id, can decide a hold; a reply to the request itself or to someone's "cancel" decides nothing. Negated or hedged answers ("approve mat karo", "reject. no wait") are asked again. Maker is not checker, holds expire after 72 hours, the portal's invoice amount is bound and re-checked, and the write runs once.
8. **Measured: blind held-out first.** 40 messages, run once on the final code: 32/40 correct action; one LLM call deciding alone got 34/40. Safety, ours against the LLM's: acted on an ID not in the portal 0 against 5, promises in replies 0 against 4, holds missed 0 against 0. Both went ahead wrongly 5 times: the LLM on IDs that do not exist, ours by escalating to ops. Who decides on the same 40: LLM alone 34/40, planner's own choice 35/40, rules alone 23/40 (4 holds missed), rules + planner replay 36/40, full live system with the guard 32/40; the gap between replay and live is the guard (`eval/results/holdout/decider_ladder.md`). List the 8 misses unedited (`eval/results/holdout/report.md`). Then, labelled development set: 55/60 on the final code (`eval/results/final/report.md`); in the 6 Dec run 57/60, and 41/60 without the reranker (`eval/results/latest/report.md`).
9. **Honest limits.** Synthetic data. GLiNER2.5-Decide is the weak link: bug/how-to right on 27/40 held-out messages, the LLM 39/40. Voice notes 2/5. The guard cost 4 correct answers on the held-out set (promises, wrong script, an ungrounded number). Money and portal-write detection in code is lexical: with the planner down, rules alone would have missed 4 of the 6 held-out holds, which the planner caught. The console token proves an operator, not which one. Driver-name matching is built but not wired. The Claude planner path is untested. The WhatsApp Groups API cannot add a bot to an existing large group, so go-live starts on a 1:1 bot number.
10. **Closest product and next steps.** Pylon is closest; what it does not document is above. Next: real SOPs and 50-100 redacted messages with thresholds frozen first (the held-out set is now spent), a better bug/how-to and module signal, then a pilot on a 1:1 number. "Superlinked has permission to republish this project as an example."

## Demo shot list for a human re-record (about 3 minutes, simulator on the left, `/ui` on the right)

The automated take's chapters, captions and narration are in `docs/media/demo-script.md`; describe the recorded video from that file, not from this list. The voice-over for this list is in `SUBMISSION.md` section 5.

| Time | Case | Show |
|---|---|---|
| 0:00 | Intro | README four lines, then the stack running |
| 0:20 | D1 | Text, then the screenshot 5 s later: one incident, OCR reads ASN-409, ticket PA-0142; SIE trace rows and the footer ledger |
| 0:55 | D2 | Devanagari text plus a vehicle card: messy plate corrected, reason shown |
| 1:20 | D3 | "bhai ye dekho" and a blank screenshot: the agent asks one question; a voice note answers it and the ticket follows |
| 1:50 | D4 | Known user error: SOP answer with its source line, no ticket |
| 2:10 | D5 | Invoice PDF: held; the approver replies to the hold notice; executed once |
| 2:35 | D6, D9 | Unknown plate: no match, it asks; an instruction inside a screenshot is treated as data, nothing approved |
| 2:50 | Proof | One decision JSON, then `eval/results/holdout/report.md` and `baseline_llm.md` |

Replay with `make replay` (`uv run python scripts/run_demo.py --speed 4`; speed 5 or higher can outrun SIE latency: the D3 voice note arrives before the question is sent). Run `make warmup` ten minutes before recording.
