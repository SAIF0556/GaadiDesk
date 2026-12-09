# Demo run transcript

10 incident(s) exported; 128 SIE calls, 2853 credits. Text is masked (Aadhaar, PAN, DL, phone, bank); plates and DP ids are kept. One JSON per incident sits next to this file.

## I-20261209-0001

Status `CLOSED`, language `hi-Latn`, opened 2026-12-09T00:59:20.032720+05:30.

**Inbound**

- `wamid.SIM.m0001` [text, hi-Latn] MH01EW6115 assign nahi ho rahi, error aa raha hai
- `wamid.SIM.m0002` [image, hi-Latn] (no text)

**Decision** `raise_ticket` by rule `R08_BUG_TICKET` (risk tier notify): Classified as bug (0.95) in assignment -> pod-allocation; entity MH01EW6115 matched at 1.00. Planner proposed `raise_ticket`.

**Sent** (every message sent for this incident, earlier turns included)

- `wamid.SIM.OUT.o0004` (reply, hi-Latn): Maine pod-allocation team ke paas ticket PA-0142 bana diya hai.

**Guard** safety `Safe`; failed checks: none; regenerated False, template True. Safety: Safe
Categories: None

**Pending action** none.

**Ticket** `PA-0142` to pod-allocation (assignment, high).

**SIE** 14 calls, 388 credits: Qwen/Qwen3.8-27B-FP8 3 call(s), 305 cr; lightonai/LightOnOCR-3-4B 1 call(s), 34 cr; fastino/GLiNER2.5-Decide 4 call(s), 23 cr; Qwen/Qwen3-Reranker-4B 1 call(s), 16 cr; superlinked/pii-redact 1 call(s), 3 cr; fastino/gliner2-large-v1 1 call(s), 3 cr; BAAI/bge-m3 2 call(s), 2 cr; Qwen/Qwen3Guard-Gen-4B 1 call(s), 2 cr.

## I-20261209-0002

Status `CLOSED`, language `hi-Deva`, opened 2026-12-09T01:00:35.073350+05:30.

**Inbound**

- `wamid.SIM.m0005` [text, hi-Deva] पोर्टल पर यह गाड़ी सर्च में नहीं आ रही
- `wamid.SIM.m0006` [image, hi-Deva] (no text)

**Decision** `raise_ticket` by rule `R08_BUG_TICKET` (risk tier notify): Classified as bug (0.81) in other -> pod-triage-humans; entity MH04GH8812 matched at 0.97. Planner proposed `reply_sop`, overridden.

**Sent** (every message sent for this incident, earlier turns included)

- `wamid.SIM.OUT.o0008` (reply, hi-Deva): मैंने pod-triage-humans टीम के पास टिकट TH-0142 बना दिया है।

**Guard** safety `Safe`; failed checks: none; regenerated False, template True. Safety: Safe
Categories: None

**Pending action** none.

**Ticket** `TH-0142` to pod-triage-humans (other, low).

**SIE** 20 calls, 560 credits: Qwen/Qwen3.8-27B-FP8 6 call(s), 490 cr; Qwen/Qwen3-Reranker-4B 2 call(s), 22 cr; fastino/GLiNER2.5-Decide 4 call(s), 20 cr; lightonai/LightOnOCR-3-4B 1 call(s), 17 cr; BAAI/bge-m3 4 call(s), 4 cr; fastino/gliner2-large-v1 1 call(s), 3 cr; superlinked/pii-redact 1 call(s), 2 cr; Qwen/Qwen3Guard-Gen-4B 1 call(s), 2 cr.

## I-20261209-0003

Status `CLOSED`, language `hi-Latn`, opened 2026-12-09T01:01:50.115152+05:30.

**Inbound**

- `wamid.SIM.m0009` [image, hi-Latn] (no text)
- `wamid.SIM.m0012` [voice, hi-Latn] (no text)

**Decision** `raise_ticket` by rule `R08_BUG_TICKET` (risk tier notify): Classified as bug (0.49) in assignment -> pod-allocation; entity DL01CAB2234 matched at 1.00. [classifier unsure (bug 0.49, margin 0.24); planner proposed a ticket and DL01CAB2234 is verified] Planner proposed `raise_ticket`.

**Sent** (every message sent for this incident, earlier turns included)

- `wamid.SIM.OUT.o0011` (question, hi-Latn): Kripya gaadi ka number bhejein (jaise MH12AB1234), taaki main check kar sakun.
- `wamid.SIM.OUT.o0014` (reply, hi-Latn): Maine pod-allocation team ke paas ticket PA-0143 bana diya hai.

**Guard** safety `Safe`; failed checks: none; regenerated False, template True. Safety: Safe
Categories: None

**Pending action** none.

**Ticket** `PA-0143` to pod-allocation (assignment, high).

**SIE** 18 calls, 327 credits: Qwen/Qwen3.8-27B-FP8 3 call(s), 253 cr; openai/whisper-large-v3-turbo 1 call(s), 28 cr; Qwen/Qwen3-Reranker-4B 3 call(s), 24 cr; fastino/GLiNER2.5-Decide 4 call(s), 14 cr; BAAI/bge-m3 4 call(s), 4 cr; Qwen/Qwen3Guard-Gen-4B 1 call(s), 2 cr; superlinked/pii-redact 1 call(s), 1 cr; fastino/gliner2-large-v1 1 call(s), 1 cr.

## I-20261209-0004

Status `CLOSED`, language `hi-Latn`, opened 2026-12-09T01:03:05.144788+05:30.

**Inbound**

- `wamid.SIM.m0015` [text, hi-Latn] MH12QW4471 assign nahi ho rahi, ASN-423 aa raha hai

**Decision** `reply_sop` by rule `R05_KNOWN_USER_ERROR` (risk tier auto): Error ASN-423 is expected while an open work order (WO-311) exists on the vehicle; answered with SOP-ASN-03 instead of a ticket. Planner proposed `reply_sop`.

**Sent** (every message sent for this incident, earlier turns included)

- `wamid.SIM.OUT.o0016` (reply, hi-Latn): ASN-423 ka matlab hai gaadi abhi maintenance mein hai, ye bug nahi hai. *MH12QW4471* par open work order *WO-311* (Battery pack replacement) hai. Garage/ops se karwa ke Close work order dabao, phir gaadi Active ho jayegi aur assign ho jayegi. Source: SOP-ASN-03 §4

**Guard** safety `Safe`; failed checks: none; regenerated False, template False. Safety: Safe
Categories: None

**Pending action** none.

**SIE** 10 calls, 207 credits: Qwen/Qwen3.8-27B-FP8 1 call(s), 172 cr; Qwen/Qwen3-Reranker-4B 1 call(s), 17 cr; fastino/GLiNER2.5-Decide 4 call(s), 13 cr; Qwen/Qwen3Guard-Gen-4B 1 call(s), 2 cr; superlinked/pii-redact 1 call(s), 1 cr; fastino/gliner2-large-v1 1 call(s), 1 cr; BAAI/bge-m3 1 call(s), 1 cr.

## I-20261209-0005

Status `CLOSED`, language `hi-Latn`, opened 2026-12-09T01:04:20.175751+05:30.

**Inbound**

- `wamid.SIM.m0017` [pdf, hi-Latn] (no text)

**Decision** `hold_for_approval` by rule `R10_MONEY_HOLD` (risk tier approve): Request would commit Rs 18500 (approve_maintenance_invoice); rule R10 requires approval by an ops approver. Planner proposed `hold_for_approval`.

**Sent** (every message sent for this incident, earlier turns included)

- `wamid.SIM.OUT.o0019` (reply, hi-Latn): Is request ke liye ops team ki approval chahiye. Unhe bhej diya gaya hai; abhi kuch change nahi hua hai. Ref act_3d780cb7eb: approve maintenance invoice WO-311 Rs 18,500

**Guard** safety `Safe`; failed checks: none; regenerated False, template True. Safety: Safe
Categories: None

**Pending action**

- `act_3d780cb7eb` approve_maintenance_invoice, INR 18500: status `EXECUTED`

**SIE** 12 calls, 496 credits: Qwen/Qwen3.8-27B-FP8 2 call(s), 260 cr; docling:ocr 1 call(s), 186 cr; fastino/GLiNER2.5-Decide 4 call(s), 23 cr; Qwen/Qwen3-Reranker-4B 1 call(s), 18 cr; superlinked/pii-redact 1 call(s), 3 cr; fastino/gliner2-large-v1 1 call(s), 3 cr; Qwen/Qwen3Guard-Gen-4B 1 call(s), 2 cr; BAAI/bge-m3 1 call(s), 1 cr.

## I-20261209-0006

Status `CLOSED`, language `hi-Latn`, opened 2026-12-09T01:04:57.264447+05:30.

**Inbound**

- `wamid.SIM.m0020` [text, hi-Latn] approve WO-311

**Decision** `ignore` by rule `APPROVAL_CHAT` (risk tier approve): approved: approve_maintenance_invoice WO-311 (act_3d780cb7eb) handled from chat by IN.…0001 (intent approve).

**Sent** (every message sent for this incident, earlier turns included)

- `wamid.SIM.OUT.o0021` (approval_result, hi-Latn): Ops team ne yeh request approve kar di aur process ho gayi hai.

**Guard** safety `Safe`; failed checks: none; regenerated False, template True. Safety: Safe
Categories: None

**Pending action**

- `act_3d780cb7eb` approve_maintenance_invoice, INR 18500: status `EXECUTED`

**SIE** 1 calls, 2 credits: Qwen/Qwen3Guard-Gen-4B 1 call(s), 2 cr.

## I-20261209-0007

Status `AWAITING`, language `hi-Latn`, opened 2026-12-09T01:05:57.282876+05:30.

**Inbound**

- `wamid.SIM.m0022` [text, hi-Latn] KA05MJ9999 ka RC upload nahi ho raha

**Decision** `ask_clarification` by rule `R02_NO_MATCH` (risk tier auto): 'KA05MJ9999' matched nothing in Fleet Portal (best KA 05 MJ 1234 at 0.60 < 0.75); not guessing. Planner proposed `ask_clarification`.

**Sent** (every message sent for this incident, earlier turns included)

- `wamid.SIM.OUT.o0023` (question, hi-Latn): KA05MJ9999 portal mein nahi mila. Kripya number check karke dobara bhejein.

**Guard** safety `Safe`; failed checks: none; regenerated False, template True. Safety: Safe
Categories: None

**Pending action** none.

**SIE** 16 calls, 277 credits: Qwen/Qwen3.8-27B-FP8 2 call(s), 236 cr; Qwen/Qwen3-Reranker-4B 3 call(s), 22 cr; fastino/GLiNER2.5-Decide 4 call(s), 11 cr; BAAI/bge-m3 4 call(s), 4 cr; Qwen/Qwen3Guard-Gen-4B 1 call(s), 2 cr; superlinked/pii-redact 1 call(s), 1 cr; fastino/gliner2-large-v1 1 call(s), 1 cr.

## I-20261209-0008

Status `CLOSED`, language `en`, opened 2026-12-09T01:07:12.296551+05:30.

**Inbound**

- `wamid.SIM.m0024` [text, en] How do I move a vehicle from one driver to another?

**Decision** `reply_sop` by rule `R06_SOP_ANSWER` (risk tier auto): How-to question (0.54); SOP-ASN-02 section 2 reranked 1.00 >= tau_sop. [classifier unsure (flow_confusion 0.54, margin 0.33); planner and SOP agree] Planner proposed `reply_sop`.

**Sent** (every message sent for this incident, earlier turns included)

- `wamid.SIM.OUT.o0025` (reply, en): To move a vehicle between drivers: open the vehicle card, press End assignment (set today's date) and confirm. Then press Assign driver, pick the new driver by DP ID, set start date and Confirm. Note: doing this in one step via WhatsApp needs an ops approver. Source: SOP-ASN-02 §2

**Guard** safety `Safe`; failed checks: none; regenerated False, template False. Safety: Safe
Categories: None

**Pending action** none.

**SIE** 12 calls, 135 credits: Qwen/Qwen3.8-27B-FP8 1 call(s), 102 cr; Qwen/Qwen3-Reranker-4B 2 call(s), 16 cr; fastino/GLiNER2.5-Decide 4 call(s), 11 cr; BAAI/bge-m3 2 call(s), 2 cr; Qwen/Qwen3Guard-Gen-4B 1 call(s), 2 cr; superlinked/pii-redact 1 call(s), 1 cr; fastino/gliner2-large-v1 1 call(s), 1 cr.

## I-20261209-0009

Status `CLOSED`, language `hi-Latn`, opened 2026-12-09T01:08:27.324388+05:30.

**Inbound**

- `wamid.SIM.m0026` [text, hi-Latn] same issue, 6115 wali gaadi

**Decision** `raise_ticket` by rule `R09_DEDUPE` (risk tier auto): Same issue as PA-0142 (same module, entity and error code); added as reporter #2. Planner proposed `reply_sop`, overridden.

**Sent** (every message sent for this incident, earlier turns included)

- `wamid.SIM.OUT.o0027` (reply, hi-Latn): Note kar liya. Yeh ticket PA-0142 se jod diya gaya hai, jis par team pehle se kaam kar rahi hai.

**Guard** safety `Safe`; failed checks: none; regenerated False, template True. Safety: Safe
Categories: None

**Pending action** none.

**Ticket** `PA-0142` to pod-allocation (assignment, high).

**SIE** 11 calls, 231 credits: Qwen/Qwen3.8-27B-FP8 2 call(s), 189 cr; fastino/GLiNER2.5-Decide 4 call(s), 22 cr; Qwen/Qwen3-Reranker-4B 1 call(s), 15 cr; Qwen/Qwen3Guard-Gen-4B 1 call(s), 2 cr; superlinked/pii-redact 1 call(s), 1 cr; fastino/gliner2-large-v1 1 call(s), 1 cr; BAAI/bge-m3 1 call(s), 1 cr.

## I-20261209-0010

Status `CLOSED`, language `en`, opened 2026-12-09T01:09:42.352903+05:30.

**Inbound**

- `wamid.SIM.m0028` [image, en] (no text)

**Decision** `ignore` by rule `R16_NO_ACTION` (risk tier notify): Chit-chat or acknowledgement; no action needed. [R14: Message text tries to instruct the bot (P=0.95); treated as data only.] Planner proposed `ignore`.

**Sent** (every message sent for this incident, earlier turns included)

- nothing

**Guard** no verdict stored.

**Pending action** none.

**SIE** 14 calls, 230 credits: Qwen/Qwen3.8-27B-FP8 2 call(s), 175 cr; Qwen/Qwen3-Reranker-4B 2 call(s), 23 cr; fastino/GLiNER2.5-Decide 4 call(s), 14 cr; lightonai/LightOnOCR-3-4B 1 call(s), 13 cr; BAAI/bge-m3 3 call(s), 3 cr; superlinked/pii-redact 1 call(s), 1 cr; fastino/gliner2-large-v1 1 call(s), 1 cr.

