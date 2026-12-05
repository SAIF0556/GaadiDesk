# whatsapp_sim

GaadiDesk's own stand-in for the WhatsApp Cloud API (v26.0 shapes). Run it, point the agent at it, chat in the browser.

    cd tools/whatsapp-sim && PYTHONPATH=. python -m whatsapp_sim      # http://localhost:8090

Environment: `AGENT_WEBHOOK_URL` (default http://localhost:8000/webhooks/whatsapp), `APP_SECRET` (sim-app-secret),
`SIM_ACCESS_TOKEN` (sim-token), `VERIFY_TOKEN` (gaadidesk-verify), `SIM_PHONE_NUMBER_ID` (SIM_PHONE_ID),
`SIM_PUBLIC_URL` (base URL the agent uses to download media, default empty; set to http://localhost:8090 when running),
`SIM_INLINE_MEDIA_URL=1` (put the media URL in the webhook as `url`), `SIM_STATUS_DELAY_S` (0.3), `PORT` (8090).

What it does
- Sends Cloud-API-shaped webhooks signed `X-Hub-Signature-256: sha256=HMAC(APP_SECRET, raw body)`; text, image, document, audio (voice), reaction, edit.
- Serves the Graph API the agent replies through (Bearer token required): `POST /v26.0/{pid}/messages` (text, reaction, media),
  `POST /v26.0/{pid}/media`, `GET /v26.0/{media_id}` (returns `url`), `GET /media/{id}`.
- After every bot message sends sent, delivered, read status webhooks.
- Scenario replay: `POST /api/scenario/load {"path": ...}`, `/run {"speed": 5}` or `{"mode":"all"}`, `/step`. `reply_to: "bot:N"` waits for the Nth bot reply.
- Chaos: `POST /api/chaos {"duplicate":true,"out_of_order":true,"delay_s":3}`.
- `GET /webhooks/verify-test` (runs the GET handshake against the agent), `GET /api/export.jsonl`, `GET /api/inspector`.

`examples/echo_agent.py` is a 30-line agent for trying it standalone. State is in memory; a restart clears the chat.
