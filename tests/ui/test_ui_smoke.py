"""Browser smoke test of the two web UIs: the ops dashboard (agent, /ui) and the WhatsApp simulator.

Starts both as subprocesses on free ports with SIE_FAKE=1 and temp state, so no SIE call and no shared files. Deselected by
default (marker `ui`); run with `SIE_FAKE=1 uv run pytest -m ui -q tests/ui`.

Needs `playwright` (dev dependency) and a Chromium. If `playwright install chromium` was not run, a Chromium already in the
Playwright cache (any revision) is used instead; if there is none, the test is skipped.
"""

from __future__ import annotations

import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

pytestmark = pytest.mark.ui
ROOT = Path(__file__).resolve().parents[2]
OPS_TOKEN = "ui-test-ops-token"  # pinned so a developer's .env OPS_TOKEN does not leak into the test


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait(url: str, proc: subprocess.Popen, timeout: float = 40) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"{url}: process exited with {proc.returncode}")
        try:
            if httpx.get(url, timeout=2).status_code == 200:
                return
        except httpx.HTTPError:
            time.sleep(0.3)
    raise TimeoutError(url)


@pytest.fixture(scope="module")
def stack(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("ui")
    agent_port, sim_port, mocks_port = _free_port(), _free_port(), _free_port()
    agent_url, sim_url = f"http://127.0.0.1:{agent_port}", f"http://127.0.0.1:{sim_port}"
    mocks_url = f"http://127.0.0.1:{mocks_port}"  # mock Fleet Portal + ticketing on temp DBs, so incidents get a record
    env = {**os.environ, "SIE_FAKE": "1", "SIE_API_KEY": "", "ANTHROPIC_API_KEY": "", "DB_PATH": str(tmp / "t.db"),
           "MEDIA_DIR": str(tmp / "media"), "TRACE_DIR": str(tmp / "traces"), "INDEX_DIR": str(tmp / "index"),
           "GRAPH_BASE_URL": sim_url, "BURST_QUIET_S": "1", "PORTAL_BASE_URL": f"{mocks_url}/portal",
           "TICKETING_BASE_URL": f"{mocks_url}/ticketing", "OPS_TOKEN": OPS_TOKEN,
           "MOCKS_PORTAL_DB": str(tmp / "portal.db"), "MOCKS_TICKETING_DB": str(tmp / "ticketing.db")}
    sim_env = {**env, "PORT": str(sim_port), "AGENT_WEBHOOK_URL": f"{agent_url}/webhooks/whatsapp", "SIM_PUBLIC_URL": sim_url,
               "PYTHONPATH": str(ROOT / "tools" / "whatsapp-sim")}
    log = open(tmp / "stack.log", "w")  # noqa: SIM115  closed in teardown
    procs = [
        subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(agent_port), "--log-level", "warning"],
                         cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT),
        subprocess.Popen([sys.executable, "-m", "whatsapp_sim"], cwd=ROOT, env=sim_env, stdout=log, stderr=subprocess.STDOUT),
        subprocess.Popen([sys.executable, "-m", "uvicorn", "mocks.main:app", "--port", str(mocks_port), "--log-level", "warning"],
                         cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT),
    ]
    try:
        _wait(f"{mocks_url}/health", procs[2])
        _wait(f"{agent_url}/healthz", procs[0])
        _wait(f"{sim_url}/api/state", procs[1])
        yield {"agent": agent_url, "sim": sim_url}
    except Exception:
        log.flush()
        print((tmp / "stack.log").read_text()[-3000:])
        raise
    finally:
        for p in procs:
            p.terminate()
        for p in procs:
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                p.kill()
        log.close()


@pytest.fixture(scope="module")
def browser():
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as pw:
        try:
            b = pw.chromium.launch()
        except sync_api.Error:  # browser revision for this Playwright version not installed: reuse any cached Chromium
            cache = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or Path.home() / "Library/Caches/ms-playwright")
            if not cache.exists():
                cache = Path.home() / ".cache/ms-playwright"
            found = sorted(cache.glob("chromium_headless_shell-*/*/chrome-headless-shell")) or sorted(
                cache.glob("chromium_headless_shell-*/*/headless_shell"))
            if not found:
                pytest.skip("no Chromium available (run `uv run playwright install chromium`)")
            b = pw.chromium.launch(executable_path=str(found[-1]))
        yield b
        b.close()


def test_api_endpoints_respond(stack):
    assert httpx.get(f"{stack['agent']}/healthz").json()["sie"] == "fake"
    assert httpx.get(f"{stack['agent']}/api/incidents").json() == []
    assert httpx.get(f"{stack['agent']}/api/approvals").status_code == 200
    assert "totals" in httpx.get(f"{stack['agent']}/api/sie/ledger").json()


def test_dashboard_renders(stack, browser):
    page = browser.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))  # uncaught JS exceptions (failed fetches to the mocks are expected)
    page.goto(f"{stack['agent']}/ui")
    assert page.title() == "GaadiDesk"
    assert page.locator("h1").inner_text().startswith("GaadiDesk")
    for sel in ("#feed", "#trace", "#json", "#side", "#arm"):
        assert page.locator(sel).count() == 1, sel
    page.wait_for_function("document.querySelector('#health').textContent.startsWith('sie:')", timeout=15000)
    assert "sie: fake" in page.locator("#health").inner_text()
    page.wait_for_function("document.querySelector('#ledger').textContent.includes('SIE calls')", timeout=15000)
    assert not errors, errors
    page.close()


def test_simulator_renders_and_message_reaches_incident_list(stack, browser):
    page = browser.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(stack["sim"])
    assert page.title() == "whatsapp_sim"
    page.wait_for_function("document.querySelector('#who').options.length > 0", timeout=15000)
    assert page.locator("#msgs").count() == 1 and page.locator("form#f button.p").is_visible()
    page.fill("#text", "MH01EW6115 assign nahi ho rahi, Vehicle already mapped error aa raha hai")
    page.click("form#f button.p")
    deadline, rows = time.time() + 20, []
    while time.time() < deadline and not rows:
        rows = httpx.get(f"{stack['agent']}/api/incidents").json()
        time.sleep(0.5)
    assert rows, "the simulator message never produced an incident"
    assert rows[0]["incident_id"].startswith("I-")
    assert not errors, errors
    page.close()


def _incident_with_record(stack) -> str:
    """An incident that has its DecisionRecord: reuse one from the simulator test, else send a message via the sim."""
    rows = httpx.get(f"{stack['agent']}/api/incidents").json()
    if not rows:
        persona = next(iter(httpx.get(f"{stack['sim']}/api/state").json()["personas"]))
        httpx.post(f"{stack['sim']}/api/send", data={"persona": persona, "type": "text",
                                                     "text": "MH01EW6115 assign nahi ho rahi, Vehicle already mapped error"})
    deadline = time.time() + 30
    while time.time() < deadline:
        for r in httpx.get(f"{stack['agent']}/api/incidents").json():
            if httpx.get(f"{stack['agent']}/api/incidents/{r['incident_id']}").json().get("decision_record"):
                return r["incident_id"]
        time.sleep(0.5)
    raise AssertionError("no incident reached a DecisionRecord")


def test_decision_view_shows_planner_and_guard_lines(stack, browser):
    iid = _incident_with_record(stack)
    rec = httpx.get(f"{stack['agent']}/api/incidents/{iid}").json()["decision_record"]
    page = browser.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(f"{stack['agent']}/ui")
    page.locator(f'.inc[data-id="{iid}"]').click()
    page.wait_for_selector("#dec-planner", timeout=15000)
    planner, guard = page.locator("#dec-planner").inner_text(), page.locator("#dec-guard").inner_text()
    d = rec["decision"]
    assert f"{d['rule_id']} decided {d['action']}" in planner
    assert planner.startswith("Planner proposed ") or planner.startswith("Planner: no proposal"), planner
    assert guard.startswith("Qwen3Guard:"), guard
    if rec["guard"]:
        assert rec["guard"]["safety"] in guard
        for label in ("language", "PII", "promise", "ID echo", "grounded"):
            assert label in guard, (label, guard)
    elif not rec["reply"]:
        assert "no reply" in guard
    assert not errors, errors
    page.close()


# An R12 guard-fail incident as the API serves it: the planner drafted a reply_sop claiming a refund was done, the guard
# failed it on grounding, the safe template was guarded again and sent. The pipeline keeps only the second GuardResult,
# so the draft's failed check is only in the trace (the local "guard" span before the last). Values are from a real
# FakeSIE pipeline run with a stub planner (the setup of tests/unit/pipeline/test_guard_claims.py), trimmed to what the
# dashboard reads. SIE guard calls share the step name "guard" with provider "sie".
_R12_EXPL = ("Draft reply failed grounding; sent safe template and escalated. (grounding:action claim 'kar diya' without an"
             " executed action)")
_R12_DECISION = {"rule_id": "R12_GUARD_FAIL", "explanation": _R12_EXPL, "action": "raise_ticket", "risk_tier": "block",
                 "requires_approval": False, "planner_action": None, "overrode_planner": False, "clarifying_slot": "none",
                 "reply_hint": "safe_fallback"}
_GUARD_OK = {"safety": "Safe", "language_ok": True, "pii_ok": True, "promise_ok": True, "id_echo_ok": True,
             "grounding_ok": True, "regenerated": True, "used_template": True, "detail": "Safety: Safe"}
_R12_TRACE = [
    {"step": "llm.plan", "provider": "sie", "model": None, "method": None, "output_summary": "reply_sop: ", "status": "ok"},
    {"step": "rules", "provider": "local", "output_summary": "R05_KNOWN_USER_ERROR -> reply_sop", "status": "ok"},
    {"step": "guard", "provider": "local", "output_summary": "FAIL grounding:action claim 'kar diya' without an executed action",
     "status": "degraded"},
    {"step": "guard", "provider": "sie", "model": "Qwen/Qwen3Guard-Gen-4B", "method": "chat_completions", "output_summary": "",
     "status": "ok"},
    {"step": "act", "provider": "ticketing", "output_summary": "created PA-0142", "status": "ok"},
    {"step": "guard", "provider": "local", "output_summary": "pass", "status": "ok"},
    {"step": "guard", "provider": "sie", "model": "Qwen/Qwen3Guard-Gen-4B", "method": "chat_completions", "output_summary": "",
     "status": "ok"},
]
_R12_TRACE = [{"model": None, "method": None, "latency_ms": 1.0, "credits": None, **t} for t in _R12_TRACE]


def _routed_incident(iid: str, record: dict) -> tuple[dict, dict]:
    row = {"incident_id": iid, "status": "CLOSED", "state": "REPLIED", "chat_id": "120363000000000001@g.us", "sender": "Ravi",
           "first_text_masked": "MH12QW4471 assign nahi ho rahi, ASN-423 aa raha hai", "formats": ["text"],
           "language": "hi-Latn", "rule_id": record["decision"]["rule_id"], "action": record["decision"]["action"],
           "risk_tier": record["decision"]["risk_tier"], "ticket_id": "PA-0142", "arm": "full",
           "created_at": "2026-12-07T10:00:00+05:30", "possible_duplicate_of": None}
    detail = {"incident": {"incident_id": iid}, "messages": [
        {"wamid": "wamid.TEST.1", "sender_id": "IN.RAVI0001", "sender_name": "Ravi", "type": "text",
         "text": row["first_text_masked"], "ts": "2026-12-07T10:00:00+05:30", "media": None}], "decision_record": record}
    return row, detail


def test_decision_view_shows_the_draft_check_that_failed_the_guard(stack, browser):
    """R12/R13: the record's guard is the one of the text actually sent (the safe template, all checks ok), so the line
    must also show, in red, the check the draft failed. Without a trace it still says the draft failed. Incidents,
    records and traces are routed; the page and the rest of the API are the real agent."""
    sent = {"decision": _R12_DECISION, "guard": _GUARD_OK, "match": [], "classification": None, "sop": None,
            "reply": {"text": "Details ke liye shukriya. Maine yeh ops team ko dekhne ke liye bhej diya hai.",
                      "language": "hi-Latn", "wamid": "wamid.OUT.1", "quoted_wamid": "wamid.TEST.1"}}
    blocked = {"decision": _R12_DECISION, "match": [], "classification": None, "sop": None, "reply": None,
               "guard": {**_GUARD_OK, "safety": "Unsafe", "detail": "safety=Unsafe"}}
    (row1, det1), (row2, det2) = _routed_incident("I-uiguard01", sent), _routed_incident("I-uiguard02", blocked)
    page = browser.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.route(re.compile(r"/api/incidents\?"), lambda route: route.fulfill(json=[row1, row2]))
    page.route(re.compile(r"/api/incidents/I-uiguard01$"), lambda route: route.fulfill(json=det1))
    page.route(re.compile(r"/api/incidents/I-uiguard02$"), lambda route: route.fulfill(json=det2))
    page.route(re.compile(r"/api/traces/I-uiguard01$"), lambda route: route.fulfill(json=_R12_TRACE))
    page.route(re.compile(r"/api/traces/I-uiguard02$"), lambda route: route.fulfill(status=500, json={"error": "down"}))
    page.goto(f"{stack['agent']}/ui")

    page.locator('.inc[data-id="I-uiguard01"]').click()
    page.wait_for_function("document.querySelector('#json').textContent.includes('Details ke liye shukriya')", timeout=15000)
    guard = page.locator("#dec-guard")
    text = guard.inner_text()
    assert text.startswith("Qwen3Guard: draft: grounded FAILED → sent: Safe | language ok"), text
    assert "grounded ok" in text  # the template that was sent passed every check
    red = guard.locator(".gx.bad")
    assert red.count() == 1 and red.inner_text() == "grounded FAILED", text
    assert "action claim 'kar diya'" in (red.get_attribute("title") or "")
    assert page.locator("#dec-planner").inner_text().startswith("Planner proposed reply_sop → R12_GUARD_FAIL decided raise_ticket")

    page.locator('.inc[data-id="I-uiguard02"]').click()  # trace unavailable (500), nothing sent
    page.wait_for_function("document.querySelector('#json').textContent.includes('\"reply\": null')", timeout=15000)
    text = page.locator("#dec-guard").inner_text()
    assert text.startswith("Qwen3Guard: draft: FAILED → fallback: Unsafe | language ok"), text
    assert text.endswith("blocked: nothing sent"), text
    assert page.locator("#dec-guard .gx.bad").all_inner_texts() == ["FAILED", "Unsafe", "blocked: nothing sent"]
    assert not errors, errors
    page.close()


# Turn 1 of an incident sent this clarifying question (10:00:05 IST); turn 2 starts with the sender's answer (10:00:30).
_QUESTION = {"kind": "question", "text": "Kaunsi gaadi? Number plate bhejiye.", "language": "hi-Latn", "wamid": "wamid.OUT.0",
             "quoted_wamid": "wamid.TEST.1", "ts": "2026-12-07T04:30:05+00:00"}
_ANSWER = {"wamid": "wamid.TEST.2", "sender_id": "IN.RAVI0001", "sender_name": "Ravi", "type": "text", "text": "MH12QW4471",
           "ts": "2026-12-07T10:00:30+05:30", "media": None}
_NO_TEXT = {"text": None, "language": None, "wamid": None, "quoted_wamid": None}  # what _record keeps when this turn sent nothing


def _bubbles(page) -> list[list[str]]:
    """[class, label, text] of each chat bubble of the open incident, in order."""
    return page.eval_on_selector_all("#trace .bubble", """els => els.map(e => {
        const s = e.querySelector('small'), label = s ? s.textContent : '';
        return [e.className, label, e.textContent.slice(label.length)]; })""")


def test_decision_view_marks_failed_checks_and_a_turn_that_sent_nothing(stack, browser):
    """Renderings FakeSIE never produces, from routed records. Turn 2 after a question, its reply and the fallback both
    blocked (reply {text: null, sent: [question]}): the planner proposal comes from the method-less llm.plan span (not
    the planner's SIE call logged under the same step), the draft's checks and the fallback's PII check read FAILED in
    red, the line ends 'blocked: nothing sent', and the chat shows the earlier question in its place and no empty
    bubble. Also: a sent reply after a question (listed once), a later turn with nothing to say (no guard: 'no reply'),
    and a reply recorded without a guard ('not run')."""
    def turn2(iid: str, record: dict) -> tuple[dict, dict]:
        row, det = _routed_incident(iid, record)
        det["messages"].append(_ANSWER)
        return row, det

    def dec(rule_id: str, action: str, tier: str, explanation: str) -> dict:
        return {**_R12_DECISION, "rule_id": rule_id, "action": action, "risk_tier": tier, "explanation": explanation,
                "reply_hint": None}

    blocked = {"decision": {**_R12_DECISION, "explanation": "Draft reply failed pii; marker-blocked"}, "match": [],
               "classification": None, "sop": None, "guard": {**_GUARD_OK, "pii_ok": False, "detail": "pii"},
               "reply": {**_NO_TEXT, "sent": [_QUESTION]}}
    blocked_trace = [{"model": None, "method": None, "latency_ms": 1.0, "credits": None, "status": "ok", **t} for t in (
        {"step": "guard", "provider": "local", "output_summary": "pass"},  # turn 1: the question passed
        {"step": "llm.plan", "provider": "sie", "output_summary": "reply_sop: answered from SOP-ASN-03"},
        # the planner's own SIE chat call: same step, later ts_start, a method and no action in its summary
        {"step": "llm.plan", "provider": "sie", "model": "Qwen/Qwen3.8-27B-FP8", "method": "chat_completions",
         "output_summary": ""},
        {"step": "guard", "provider": "local", "status": "degraded",
         "output_summary": "FAIL pii; grounding:action claim 'kar diya' without an executed action"},
        {"step": "guard", "provider": "sie", "model": "Qwen/Qwen3Guard-Gen-4B", "method": "chat_completions",
         "output_summary": ""},
        {"step": "guard", "provider": "local", "status": "degraded", "output_summary": "FAIL pii"})]
    reply = {"text": "Ticket PA-0142 ban gaya hai, ops team dekh rahi hai.", "language": "hi-Latn", "wamid": "wamid.OUT.1",
             "quoted_wamid": "wamid.TEST.2"}
    sent_after_question = {
        "decision": dec("R08_BUG_TICKET", "raise_ticket", "notify", "marker-sent"), "match": [], "sop": None,
        "classification": None, "guard": {**_GUARD_OK, "regenerated": False, "used_template": False},
        "reply": {**reply, "sent": [_QUESTION, {**reply, "kind": "reply", "ts": "2026-12-07T04:30:40+00:00"}]}}
    nothing_to_say = {"decision": dec("R16_NO_ACTION", "ignore", "auto", "marker-ignore"), "match": [], "sop": None,
                      "classification": None, "guard": None, "reply": {**_NO_TEXT, "sent": [_QUESTION]}}
    no_guard = {"decision": dec("APPROVAL_CHAT", "ignore", "approve", "marker-noguard"), "match": [], "sop": None,
                "classification": None, "guard": None,
                "reply": {"text": "Approved. The change is done.", "language": "en", "wamid": "wamid.OUT.9",
                          "quoted_wamid": "wamid.TEST.1"}}
    routed = {"I-uiguard03": turn2("I-uiguard03", blocked), "I-uiguard04": turn2("I-uiguard04", sent_after_question),
              "I-uiguard05": turn2("I-uiguard05", nothing_to_say), "I-uiguard06": _routed_incident("I-uiguard06", no_guard)}
    page = browser.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    def serve(body):  # one-argument handler (with two, Playwright passes the request as the second)
        return lambda route: route.fulfill(json=body)

    page.route(re.compile(r"/api/incidents\?"), serve([row for row, _det in routed.values()]))
    for iid, (_row, det) in routed.items():
        page.route(re.compile(rf"/api/incidents/{iid}$"), serve(det))
        page.route(re.compile(rf"/api/traces/{iid}$"), serve(blocked_trace if iid == "I-uiguard03" else []))
    page.goto(f"{stack['agent']}/ui")

    def open_incident(iid: str, marker: str) -> str:
        page.locator(f'.inc[data-id="{iid}"]').click()
        page.wait_for_function(f"document.querySelector('#json').textContent.includes('{marker}')", timeout=15000)
        return page.locator("#dec-guard").inner_text()

    guard = open_incident("I-uiguard03", "marker-blocked")
    assert page.locator("#dec-planner").inner_text() == "Planner proposed reply_sop → R12_GUARD_FAIL decided raise_ticket"
    assert guard == ("Qwen3Guard: draft: PII FAILED, grounded FAILED → fallback: Safe | language ok | PII FAILED | promise ok"
                     " | ID echo ok | grounded ok | template text | blocked: nothing sent"), guard
    assert page.locator("#dec-guard .gx.bad").all_inner_texts() == ["PII FAILED", "grounded FAILED", "PII FAILED",
                                                                   "blocked: nothing sent"]
    first = routed["I-uiguard03"][1]["messages"][0]["text"]
    assert _bubbles(page) == [["bubble", "Ravi · text", first],
                              ["bubble bot", "GaadiDesk (hi-Latn) · question", _QUESTION["text"]],
                              ["bubble", "Ravi · text", _ANSWER["text"]]]  # no empty bubble for the blocked turn

    guard = open_incident("I-uiguard04", "marker-sent")
    assert guard == "Qwen3Guard: Safe | language ok | PII ok | promise ok | ID echo ok | grounded ok", guard
    assert page.locator("#dec-planner").inner_text() == "Planner: no proposal · R08_BUG_TICKET decided raise_ticket"
    assert _bubbles(page) == [["bubble", "Ravi · text", first],
                              ["bubble bot", "GaadiDesk (hi-Latn) · question", _QUESTION["text"]],
                              ["bubble", "Ravi · text", _ANSWER["text"]],
                              ["bubble bot", "GaadiDesk (hi-Latn)", reply["text"]]]  # this turn's reply, once

    assert open_incident("I-uiguard05", "marker-ignore") == "Qwen3Guard: no reply"
    assert [b[0] for b in _bubbles(page)] == ["bubble", "bubble bot", "bubble"]
    assert open_incident("I-uiguard06", "marker-noguard") == "Qwen3Guard: not run"
    assert not errors, errors
    page.close()


def test_approve_asks_for_the_ops_token_on_click_and_handles_401(stack, browser):
    """The token is asked on the first Approve click (never on load), a wrong one gets the 401 message and is forgotten,
    the right one is sent as X-Ops-Token. The pending row is faked in the browser; the POSTs hit the real agent."""
    fake = [{"action_id": "act_uitest01", "incident_id": "I-ui", "action_type": "deactivate_driver", "status": "PENDING",
             "rule_id": "R11_PORTAL_WRITE_HOLD", "amount_inr": 0, "explanation": "held for an approver",
             "args": {"target_id": "DP10452"}}]
    page = browser.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    posts: list[dict] = []
    page.on("request", lambda r: posts.append(r.headers) if r.method == "POST" and "/api/approvals/" in r.url else None)
    page.route("**/api/approvals", lambda route: route.fulfill(json=fake))
    page.goto(f"{stack['agent']}/ui")
    btn = page.locator('button[data-op="approve"][data-a="act_uitest01"]')
    btn.wait_for(timeout=15000)
    assert page.locator("#tokform").is_hidden()  # nothing asked on page load
    btn.click()
    assert page.locator("#tokform").is_visible() and posts == []  # asked on click, nothing sent yet
    page.fill("#optoken", "wrong-token")
    page.click("#tokform button[type=submit]")
    page.wait_for_function("document.querySelector('#apmsg').textContent.includes('401')", timeout=10000)
    assert page.locator("#apmsg").get_attribute("class") == "err" and page.locator("#tokform").is_visible()
    # after `make dev` without OPS_TOKEN in .env every token is refused: the message says how to get a usable one
    assert "set OPS_TOKEN in .env and restart the agent" in page.locator("#apmsg").inner_text()
    assert page.evaluate("sessionStorage.getItem('gaadidesk.opsToken')") is None
    assert posts[-1].get("x-ops-token") == "wrong-token"
    page.fill("#optoken", OPS_TOKEN)
    page.click("#tokform button[type=submit]")
    # the token passes; the action only exists in the faked list, so the agent answers 404 (not 401)
    page.wait_for_function("document.querySelector('#apmsg').textContent.includes('404')", timeout=10000)
    assert "unknown action" in page.locator("#apmsg").inner_text()
    assert page.evaluate("sessionStorage.getItem('gaadidesk.opsToken')") == OPS_TOKEN and page.locator("#tokform").is_hidden()
    n = len(posts)
    btn.click()  # token kept for the tab: no second prompt, the POST goes straight out with it
    deadline = time.time() + 10
    while len(posts) == n and time.time() < deadline:
        page.wait_for_timeout(100)
    assert len(posts) == n + 1 and posts[-1].get("x-ops-token") == OPS_TOKEN and page.locator("#tokform").is_hidden()
    assert not errors, errors
    page.close()
