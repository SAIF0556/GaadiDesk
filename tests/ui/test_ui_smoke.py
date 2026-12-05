"""Browser smoke test of the two web UIs: the ops dashboard (agent, /ui) and the WhatsApp simulator.

Starts both as subprocesses on free ports with SIE_FAKE=1 and temp state, so no SIE call and no shared files. Deselected by
default (marker `ui`); run with `SIE_FAKE=1 uv run pytest -m ui -q tests/ui`.

Needs `playwright` (dev dependency) and a Chromium. If `playwright install chromium` was not run, a Chromium already in the
Playwright cache (any revision) is used instead; if there is none, the test is skipped.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

pytestmark = pytest.mark.ui
ROOT = Path(__file__).resolve().parents[2]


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
    agent_port, sim_port = _free_port(), _free_port()
    agent_url, sim_url = f"http://127.0.0.1:{agent_port}", f"http://127.0.0.1:{sim_port}"
    env = {**os.environ, "SIE_FAKE": "1", "SIE_API_KEY": "", "ANTHROPIC_API_KEY": "", "DB_PATH": str(tmp / "t.db"),
           "MEDIA_DIR": str(tmp / "media"), "TRACE_DIR": str(tmp / "traces"), "INDEX_DIR": str(tmp / "index"),
           "GRAPH_BASE_URL": sim_url, "BURST_QUIET_S": "1", "PORTAL_BASE_URL": "http://127.0.0.1:9/portal",
           "TICKETING_BASE_URL": "http://127.0.0.1:9/ticketing"}
    sim_env = {**env, "PORT": str(sim_port), "AGENT_WEBHOOK_URL": f"{agent_url}/webhooks/whatsapp", "SIM_PUBLIC_URL": sim_url,
               "PYTHONPATH": str(ROOT / "tools" / "whatsapp-sim")}
    log = open(tmp / "stack.log", "w")  # noqa: SIM115  closed in teardown
    procs = [
        subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(agent_port), "--log-level", "warning"],
                         cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT),
        subprocess.Popen([sys.executable, "-m", "whatsapp_sim"], cwd=ROOT, env=sim_env, stdout=log, stderr=subprocess.STDOUT),
    ]
    try:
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
