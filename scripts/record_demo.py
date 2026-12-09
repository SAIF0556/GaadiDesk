"""Record the hackathon demo video and the README screenshots from the real running stack.

    uv run python scripts/record_demo.py --out docs/media [--speed 4] [--fake] [--keep-raw] [--keep-state] [--warmup]
                                         [--port-base 8000]

1. Starts its own stack like scripts/dev.sh: mocks freshly seeded, WhatsApp simulator, agent (demo_stage/stack.py). All
   agent and mock state lives in a temp dir, so gaadidesk.db, mocks/*.db, traces/ and data/ are not touched. Ports: agent
   = base, simulator = base + 90, mocks = base + 100 (8000 / 8090 / 8100). Refuses to start if one of them is busy.
   --fake sets SIE_FAKE=1 (no key reaches any process); --warmup runs scripts/sie_warmup.py first (live only).
2. Headless Chromium (Playwright) opens the stage page, demo_stage/stage.html, at 1920x1080: simulator chat on the left,
   ops dashboard /ui on the right, a title strip and a caption bar. The page is recorded with the DevTools screencast
   (JPEG frames with timestamps), which keeps small text sharp.
3. scripts/run_demo.py replays samples/demo.json at --speed (its OK/DIFF output is saved). Per case the caption changes,
   and when an incident completes its result line is shown and the incident is selected in the dashboard's own feed, so
   its SIE trace and decision are on screen. Every caption change and completion is logged with its wall-clock offset.
4. Proof: one decision record (JSON), the SIE ledger footer, the approvals inbox, the ticket board, then a card of
   evaluation numbers read now from eval/results/ (latest/metrics.json; holdout/metrics.json, latest/baseline_llm.json
   and latest/decider_ladder.json when present). No number is hard-coded.
5. Narration is written after the run from the decision records (demo_stage/narrate.py), so nothing is claimed that did
   not happen, and spoken by macOS `say` (Rishi, else Aman, else the default voice), one clip per segment.
6. ffmpeg: each segment gets max(its narration, its raw length / S) seconds, with S chosen so the video stays under
   --max-seconds; long waits are compressed, narration plays at normal speed from the segment start, never overlapping.
   H.264 + AAC, 1920x1080, +faststart.
7. README screenshots from a 2x page after the replay.

Writes into --out: gaadidesk-demo.mp4, gaadidesk-demo.srt, demo-script.md, demo_timeline.json, run_demo.txt and
screen-{overview,chat,trace,decision,approvals,tickets}.png. --keep-state keeps the stack's state in <out>/state/ (the agent
DB path is "agent_db" in demo_timeline.json, for scripts/export_demo_run.py); --keep-raw keeps the frames, clips and logs
in <out>/raw/ (hundreds of MB: do not commit). Temp files go to $TMPDIR.

--out changes only when a take is finished: the take records and edits into a work dir in $TMPDIR (the stack's state
included), and only after the edit succeeded do its files, its state (--keep-state) and its raw dir (--keep-raw) replace
the previous take's, by renames with Ctrl-C held off. A refused, failed or interrupted take leaves --out as it was; its
work dir is kept (path printed) with --keep-raw or --keep-state, or when only the edit failed (then `--re-edit <work dir>`
finishes the take).
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import bisect
import contextlib
import functools
import http.server
import json
import math
import os
import re
import shutil
import signal
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import wave
from datetime import datetime
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

from demo_stage import narrate  # noqa: E402
from demo_stage.stack import Stack  # noqa: E402

STAGE = HERE / "demo_stage"
W, H, FPS = 1920, 1080, 30
RATE = 48000  # narration sample rate
LEAD, TAIL, MIN_SEG = 0.35, 0.75, 2.5  # seconds before / after a clip inside its segment; shortest segment
INTRO_RAW_S, PROOF_RAW_S = 6.0, 5.0
MAX_MB = 40
BUSY = {"BUFFERING", "PROCESSING"}
SHOTS = ("screen-overview.png", "screen-chat.png", "screen-trace.png", "screen-decision.png", "screen-approvals.png",
         "screen-tickets.png")
EDIT_FILES = ("gaadidesk-demo.mp4", "gaadidesk-demo.srt", "demo-script.md", "demo_timeline.json")
TAKE_FILES = (*SHOTS, *EDIT_FILES, "run_demo.txt")  # one take's files in --out

# Recording-only CSS for the dashboard iframe: slightly larger text for a 1080p video. Existing ids/classes only.
DASH_CSS = """
html.rec body{font-size:15px}
html.rec .inc .t{font-size:14.5px}
html.rec table{font-size:13.5px}
html.rec pre{font-size:13px}
html.rec footer{font-size:14px;padding:8px 16px}
html.rec .chip{font-size:12px}
html.rec-proof pre{font-size:15px;line-height:1.45}
html.rec-proof table{font-size:14.5px}
html.rec-proof footer{font-size:16px}
"""
# README screenshots: make the JSON pane or the side pane taller (classes toggled per shot).
SHOT_CSS = """
html.shot-json .right{grid-template-rows:2.4fr 1fr !important}
html.shot-side .right{grid-template-rows:1fr 1.5fr !important}
"""
JS_RECT = """(w) => {
  const pick = {json: () => document.getElementById('json').closest('section'), ledger: () => document.getElementById('ledger'),
                side: () => document.getElementById('side').closest('section'), trace: () => document.getElementById('trace').closest('section')};
  const e = pick[w] && pick[w](); if (!e) return null;
  const r = e.getBoundingClientRect(); return {x: r.x, y: r.y, width: r.width, height: r.height};
}"""
JS_SCROLL_TRACE = """(which) => {
  const t = document.getElementById('trace'); if (!t) return false;
  const secs = [...t.querySelectorAll('.sec')];
  const find = re => secs.find(s => re.test(s.textContent.trim()));
  const target = which === 'sie' ? (find(/^SIE and model calls/i) || secs[secs.length - 1]) : (find(/^Decision/i) || secs[1]);
  if (!target) return false;
  const y = target.getBoundingClientRect().top - t.getBoundingClientRect().top + t.scrollTop - 6;
  t.scrollTo({top: Math.max(0, y), behavior: 'smooth'}); return true;
}"""
JS_SCROLL_JSON = """(key) => {
  const pre = document.getElementById('json'), sc = pre && pre.parentElement, tn = pre && pre.firstChild;
  if (!tn || !sc) return false;
  const i = tn.textContent.indexOf('\\n  "' + key + '": '); if (i < 0) return false;
  const r = document.createRange(); r.setStart(tn, i + 1); r.setEnd(tn, i + 2);
  const y = r.getBoundingClientRect().top - sc.getBoundingClientRect().top + sc.scrollTop;
  sc.scrollTo({top: Math.max(0, y - 8), behavior: 'smooth'}); return true;
}"""
# Approvals / tickets screenshot: the side pane down to its last card (no tall empty area under one held action).
JS_SIDE_CLIP = """() => {
  const side = document.getElementById('side'), s = side.closest('section'), a = s.getBoundingClientRect();
  const last = side.lastElementChild, b = last ? last.getBoundingClientRect().bottom : a.y + 300;
  return {x: a.x, y: a.y, width: a.width, height: Math.max(320, Math.min(a.height, b - a.y + 18))};
}"""
JS_CHAT_BOTTOM = "() => { const b = document.getElementById('msgs'); if (b) b.scrollTop = b.scrollHeight; }"
JS_CHAT_SHOT = """() => {
  const ms = [...document.querySelectorAll('#msgs .m.bot')];
  const target = ms.find(m => /[\\u0900-\\u097F]/.test(m.textContent)) || ms.find(m => /\\b(hai|kar|ke|nahi)\\b/i.test(m.textContent)) || ms[0];
  if (!target) return false;
  target.scrollIntoView({block: 'end'}); document.getElementById('msgs').scrollTop += 24; return true;
}"""


class Log:
    def __init__(self, path: Path | None = None):
        self.t0, self.f = time.time(), None
        self.path = path

    def open(self, path: Path) -> None:
        self.f = open(path, "a", encoding="utf-8")  # noqa: SIM115  closed in close()

    def __call__(self, msg: str) -> None:
        line = f"[record {time.time() - self.t0:7.1f}s] {msg}"
        print(line, file=sys.stderr, flush=True)
        if self.f:
            self.f.write(line + "\n")
            self.f.flush()

    def close(self) -> None:
        if self.f:
            self.f.close()
            self.f = None


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass


def serve_dir(d: Path) -> tuple[http.server.ThreadingHTTPServer, int]:
    """The stage page must come from an http://127.0.0.1 origin, or Chromium blocks the iframes."""
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(QuietHandler, directory=str(d)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1]


async def launch(pw):
    """Playwright's own Chromium, or any Chromium headless shell already in the Playwright cache (as tests/ui does)."""
    try:
        return await pw.chromium.launch()
    except Exception:  # noqa: BLE001  revision for this Playwright version not installed
        cache = Path.home() / "Library/Caches/ms-playwright"
        if not cache.exists():
            cache = Path.home() / ".cache/ms-playwright"
        found = sorted(cache.glob("chromium_headless_shell-*/*/chrome-headless-shell")) or sorted(
            cache.glob("chromium_headless_shell-*/*/headless_shell"))
        if not found:
            raise SystemExit("no Chromium found: run `uv run playwright install chromium`") from None
        return await pw.chromium.launch(executable_path=str(found[-1]))


class Screencast:
    """DevTools screencast of one page: every repaint arrives as a JPEG with its timestamp (sharper than recordVideo)."""

    def __init__(self, ctx, page, out_dir: Path, log: Log):
        self.ctx, self.page, self.dir, self.log = ctx, page, out_dir, log
        self.dir.mkdir(parents=True, exist_ok=True)
        self.frames: list[tuple[float, str]] = []
        self.cdp = None

    async def start(self) -> None:
        self.cdp = await self.ctx.new_cdp_session(self.page)
        self.cdp.on("Page.screencastFrame", self._on_frame)
        await self.cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 90, "maxWidth": W, "maxHeight": H,
                                                     "everyNthFrame": 1})

    def _on_frame(self, ev: dict) -> None:
        ts = float((ev.get("metadata") or {}).get("timestamp") or time.time())
        name = f"f{len(self.frames):06d}.jpg"
        (self.dir / name).write_bytes(base64.b64decode(ev["data"]))
        if self.frames and ts < self.frames[-1][0]:
            ts = self.frames[-1][0]
        self.frames.append((ts, name))
        asyncio.ensure_future(self._ack(ev["sessionId"]))

    async def _ack(self, sid: int) -> None:
        try:
            await self.cdp.send("Page.screencastFrameAck", {"sessionId": sid})
        except Exception:  # noqa: BLE001  page closing
            pass

    async def stop(self) -> None:
        try:
            await self.cdp.send("Page.stopScreencast")
        except Exception:  # noqa: BLE001
            pass
        self.log(f"screencast: {len(self.frames)} frames")


# ---------------------------------------------------------------------------------------------------------------- record
class Recorder:
    def __init__(self, a: argparse.Namespace, stack: Stack, work: Path, out: Path, log: Log):
        self.a, self.stack, self.work, self.out, self.log = a, stack, work, out, log
        self.mode = "fake" if a.fake else "live"
        self.scenario_path = (ROOT / a.scenario).resolve()
        self.scenario = json.loads(self.scenario_path.read_text())
        msgs = self.scenario["messages"]
        self.case_of = {m["id"]: m.get("case") for m in msgs}
        self.case_order: list[str] = []
        for m in msgs:
            if m.get("case") and m["case"] not in self.case_order:
                self.case_order.append(m["case"])
        self.msg_at = sorted(float(m.get("at", 0)) for m in msgs)
        self.events: list[dict] = []
        self.wamid_case: dict[str, str] = {}
        self.inc_case: dict[str, str | None] = {}
        self.inc_key: dict[str, tuple] = {}
        self.full: dict[str, dict] = {}
        self.snapshots: dict[str, list[dict]] = {}
        self.case_incidents: dict[str, list[str]] = {}
        self.case_records: dict[str, list[dict]] = {}
        self.rec_ident: dict[str, tuple] = {}
        self.sim_msgs: list[dict] = []
        self.shown: set[str] = set()
        self.current: str | None = None
        self.proc: subprocess.Popen | None = None
        self.tasks: list[asyncio.Task] = []
        self.scroll_task: asyncio.Task | None = None
        self.replay_t0: float | None = None
        self.approvals_before: list | None = None
        self.overview_done = False
        self.t0 = time.time()

    # ---------------------------------------------------------------- small helpers
    def mark(self, kind: str, **kw) -> dict:
        ev = {"t": time.time(), "type": kind, **kw}
        self.events.append(ev)
        self.log(f"{kind} " + " ".join(f"{k}={v}" for k, v in kw.items() if k not in ("result", "title")))
        return ev

    async def stage(self, fn: str, *args) -> None:
        await self.page.evaluate("([f, args]) => window.stage[f](...args)", [fn, list(args)])

    async def get(self, url: str):
        try:
            r = await self.http.get(url)
            return r.json() if r.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            return None

    def spawn(self, coro) -> asyncio.Task:
        t = asyncio.ensure_future(coro)
        self.tasks.append(t)
        return t

    async def frame_of(self, sel: str, prefix: str, timeout: float = 30):
        el = await self.page.wait_for_selector(sel)
        deadline = time.time() + timeout
        while time.time() < deadline:
            f = await el.content_frame()
            if f and f.url.startswith(prefix):
                await f.wait_for_load_state("load")
                return f
            await asyncio.sleep(0.2)
        raise TimeoutError(f"iframe {sel} did not load {prefix}")

    # ---------------------------------------------------------------- main flow
    async def run(self) -> dict:
        from playwright.async_api import async_playwright

        srv, port = serve_dir(STAGE)
        try:
            async with async_playwright() as pw, httpx.AsyncClient(timeout=15) as http:
                self.http = http
                browser = await launch(pw)
                try:
                    return await self._record(browser, port)
                finally:
                    for t in self.tasks:
                        t.cancel()
                    await browser.close()
        finally:
            srv.shutdown()

    async def _record(self, browser, port: int) -> dict:
        u = self.stack.urls
        ctx = await browser.new_context(viewport={"width": W, "height": H}, device_scale_factor=1)
        self.page = await ctx.new_page()
        q = urllib.parse.urlencode({"sim": u["sim"] + "/", "dash": u["agent"] + "/ui", "mode": self.mode,
                                    "cases": ",".join(self.case_order)})
        await self.page.goto(f"http://127.0.0.1:{port}/stage.html?{q}")
        self.sim = await self.frame_of("#sim", u["sim"])
        self.dash = await self.frame_of("#dash", u["agent"])
        await self.sim.wait_for_selector("#msgs")
        await self.sim.add_style_tag(path=str(STAGE / "sim.css"))
        await self.dash.wait_for_selector("#feed")
        await self.dash.add_style_tag(content=DASH_CSS)
        await self.dash.evaluate("document.documentElement.classList.add('rec')")
        await asyncio.sleep(1.0)

        self.cast = Screencast(ctx, self.page, self.work / "frames", self.log)
        await self.cast.start()
        self.t0 = time.time()
        await self.intro()
        await self.replay()
        await self.proof()
        await self.cast.stop()
        await self.screenshots(browser)
        return self.capture()

    async def intro(self) -> None:
        rows = narrate.readme_lines(ROOT)
        foot = (f"Recorded {datetime.now().strftime('%d %b %Y %H:%M')} · "
                + ("live SIE calls" if self.mode == "live" else "SIE_FAKE replay: offline test run, not a live recording")
                + f" · samples/demo.json replayed at {self.a.speed:g}x, waiting time compressed in the edit")
        await self.stage("intro", {"lead": "WhatsApp support triage for a fleet portal · Infer-a-thon Track 1", "rows": rows,
                                   "foot": foot})
        await self.stage("caption", "GD", "Starting: mocks, WhatsApp simulator and agent are up", "", None)
        self.mark("intro")
        await asyncio.sleep(INTRO_RAW_S)
        await self.stage("intro", None)
        await self.stage("caption", "GD", f"Replaying samples/demo.json through the WhatsApp simulator at {self.a.speed:g}x",
                         "Left: the group chat. Right: the ops dashboard (/ui) of the same run.", None)

    # ---------------------------------------------------------------- replay
    async def replay(self) -> None:
        u, a = self.stack.urls, self.a
        jsonl = self.work / "run_demo.jsonl"
        txt = open(self.out / "run_demo.txt", "w", encoding="utf-8")  # noqa: SIM115  closed below
        cmd = [sys.executable, str(HERE / "run_demo.py"), "--speed", str(a.speed), "--scenario", str(self.scenario_path),
               "--sim", u["sim"], "--agent", u["agent"], "--jsonl", str(jsonl), "--wait-all"]
        self.proc = subprocess.Popen(cmd, cwd=ROOT, stdout=txt, stderr=subprocess.STDOUT, start_new_session=True)
        self.replay_t0 = time.time()
        self.mark("replay_start", speed=a.speed)
        deadline = time.time() + self.msg_at[-1] / a.speed + 900
        try:
            while self.proc.poll() is None:
                await self.poll()
                if time.time() > deadline:
                    self.log("the replay did not settle in time; stopping run_demo.py")
                    self.proc.terminate()
                    break
                await asyncio.sleep(0.5)
            await self.poll()
            # every case on screen should show a decision before the proof starts (run_demo settles on its own rule)
            grace = time.time() + (20 if self.mode == "fake" else 120)
            while time.time() < grace and any(c not in self.case_records for c in self.shown):
                await asyncio.sleep(0.5)
                await self.poll()
            missing = [c for c in self.case_order if c in self.shown and c not in self.case_records]
            if missing:
                self.log(f"no decision seen for {', '.join(missing)}")
        finally:
            txt.close()
        self.replay_summary = read_summary(jsonl)
        self.mark("replay_end", returncode=self.proc.returncode, **self.replay_summary)
        if not self.overview_done:
            await self.page.screenshot(path=str(self.out / "screen-overview.png"))
            self.overview_done = True

    async def poll(self) -> None:
        u = self.stack.urls
        st = await self.get(f"{u['sim']}/api/state")
        if st and st.get("messages"):
            self.sim_msgs = st["messages"]
        for m in (st or {}).get("messages", []):
            if m.get("from") == "bot":
                continue
            case = self.case_of.get(m.get("scenario_id"))
            if case:
                self.wamid_case[m["wamid"]] = case
                if case not in self.shown:
                    self.shown.add(case)
                    await self.on_case(case)
        rows = await self.get(f"{u['agent']}/api/incidents?limit=200") or []
        for row in sorted(rows, key=lambda r: r["created_at"]):
            # A later message can join an open incident (an answer to its question) and be decided again with the same
            # rule, so the key includes status and input formats, and the record itself is compared below.
            iid = row["incident_id"]
            key = (row.get("rule_id"), row.get("action"), row.get("ticket_id"), row.get("status"), tuple(row.get("formats") or []))
            if self.inc_key.get(iid) == key:
                continue
            self.inc_key[iid] = key
            if not row.get("rule_id") or row.get("status") in BUSY:
                continue
            full = await self.get(f"{u['agent']}/api/incidents/{iid}")
            rec = (full or {}).get("decision_record")
            if not rec:
                self.inc_key.pop(iid, None)
                continue
            ident = rec_ident(rec)
            if self.rec_ident.get(iid) == ident:
                continue
            self.rec_ident[iid], self.full[iid] = ident, full
            # the decision belongs to the case of the newest message in the incident (the one that triggered it)
            wamids = rec.get("message_ids") or full["incident"].get("message_ids") or []
            case = next((self.wamid_case[w] for w in reversed(wamids) if w in self.wamid_case), None)
            self.inc_case.setdefault(iid, case)
            self.snapshots.setdefault(iid, []).append(rec)
            if case:
                self.case_records.setdefault(case, []).append(rec)
                if iid not in self.case_incidents.setdefault(case, []):
                    self.case_incidents[case].append(iid)
            await self.on_done(case, iid, rec)
        if self.replay_t0:
            el = int(time.time() - self.replay_t0)
            await self.stage("clock", f"real time <b>+{el // 60}:{el % 60:02d}</b><br>replay {self.a.speed:g}x")
        try:
            await self.sim.evaluate(JS_CHAT_BOTTOM)
        except Exception:  # noqa: BLE001
            pass

    async def on_case(self, case: str) -> None:
        self.current = case
        if case == "D9":
            self.approvals_before = await self.get(f"{self.stack.urls['agent']}/api/approvals")
        title = narrate.case_title(case, self.scenario)
        await self.stage("caption", case, title, "", None)
        self.mark("caption", case=case, title=title)

    async def on_done(self, case: str | None, iid: str, rec: dict) -> None:
        tickets = await self.get(f"{self.stack.urls['agent']}/api/tickets") or []
        result, act = narrate.result_line(rec, tickets)
        d = rec.get("decision") or {}
        self.mark("incident_done", case=case, incident_id=iid, rule_id=d.get("rule_id"), action=d.get("action"),
                  ticket_id=(rec.get("ticket") or {}).get("ticket_id"), result=result)
        if case == self.current:
            await self.stage("result", result, act)
        await self.select(iid)
        if self.scroll_task:
            self.scroll_task.cancel()
        self.scroll_task = self.spawn(self.choreograph(self.next_message_in()))
        if case == "D4" and not self.overview_done:
            self.spawn(self.overview_later(3.0))

    def next_message_in(self) -> float:
        """Seconds until the scenario's next message is due (the waiting stretch the edit will compress)."""
        el = (time.time() - (self.replay_t0 or time.time())) * self.a.speed
        nxt = next((t for t in self.msg_at if t > el + 1e-6), None)
        return (nxt - el) / self.a.speed if nxt is not None else 6.0

    async def choreograph(self, wait: float) -> None:
        """Decision and match first, then (halfway to the next message) the SIE call table of the same incident."""
        try:
            await asyncio.sleep(0.9)
            await self.dash.evaluate(JS_SCROLL_TRACE, "decision")
            await asyncio.sleep(max(2.0, 0.45 * wait))
            await self.dash.evaluate(JS_SCROLL_TRACE, "sie")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            self.log(f"trace scroll failed: {exc}")

    async def overview_later(self, delay: float) -> None:
        await asyncio.sleep(delay)
        if not self.overview_done:
            await self.page.screenshot(path=str(self.out / "screen-overview.png"))
            self.overview_done = True
            self.mark("screenshot", name="screen-overview.png")

    async def select(self, iid: str) -> None:
        """Click the incident in the dashboard's own feed (its UI then loads the trace and the decision)."""
        try:
            loc = self.dash.locator(f'.inc[data-id="{iid}"]')
            await loc.wait_for(timeout=6000)
            await loc.click(timeout=6000)
        except Exception as exc:  # noqa: BLE001
            self.log(f"could not select {iid} in the dashboard: {exc}")

    # ---------------------------------------------------------------- proof
    def final(self, iid: str) -> dict:
        return (self.full.get(iid) or {}).get("decision_record") or (self.snapshots.get(iid) or [{}])[-1]

    def showcase(self) -> str | None:
        """D1's incident (ticket + OCR + match) if it exists, else the record with the most SIE calls."""
        for iid in self.case_incidents.get("D1", []):
            if (self.final(iid).get("decision") or {}).get("action") == "raise_ticket":
                return iid
        ids = list(self.full)
        return max(ids, key=lambda i: len(self.final(i).get("sie_calls") or [])) if ids else None

    async def highlight(self, which: str | None, label: str = "") -> None:
        if not which:
            await self.stage("highlight", None)
            return
        box = await self.page.locator("#dash").bounding_box()
        r = await self.dash.evaluate(JS_RECT, which)
        if box and r:
            await self.stage("highlight", {"x": box["x"] + r["x"], "y": box["y"] + r["y"], "width": r["width"],
                                           "height": r["height"]}, label)

    async def proof(self) -> None:
        u = self.stack.urls
        for t in self.tasks:
            t.cancel()
        sc = self.showcase()
        self.ledger = await self.get(f"{u['agent']}/api/sie/ledger") or {}
        self.tickets = await self.get(f"{u['agent']}/api/tickets") or []
        self.approvals = await self.get(f"{u['agent']}/api/approvals") or []
        await self.stage("layout", "dash")
        await self.dash.evaluate("document.documentElement.classList.add('rec-proof')")
        await asyncio.sleep(0.8)
        if sc:
            await self.select(sc)
            await asyncio.sleep(1.2)
        rec = self.final(sc) if sc else {}
        d = rec.get("decision") or {}
        n_calls = len(rec.get("sie_calls") or [])
        self.showcase_id = sc
        cap = ("One JSON decision record per incident",
               f"{sc}: {d.get('rule_id')} · {d.get('action')} · {n_calls} SIE calls in this record")
        await self.stage("caption", "Proof", *cap, "var(--warn)")
        self.mark("proof", view="json", incident_id=sc, title=cap[0], result=cap[1])
        await self.highlight("json", "Decision record (JSON)")
        for key in ("match", "decision", "sie_calls"):
            await self.dash.evaluate(JS_SCROLL_JSON, key)
            await asyncio.sleep(PROOF_RAW_S * 0.6)

        t = self.ledger.get("totals") or {}
        cap = ("SIE ledger for this run (dashboard footer)",
               f"{int(t.get('calls') or 0)} SIE calls · {(t.get('ms') or 0) / 1000:.1f} s of model time · "
               f"{float(t.get('credits') or 0):.4f} credits")
        await self.stage("caption", "Proof", *cap, "var(--warn)")
        self.mark("proof", view="ledger", title=cap[0], result=cap[1])
        await self.highlight("ledger", "SIE ledger")
        await asyncio.sleep(PROOF_RAW_S)

        await self.dash.locator("#tab-ap").click()
        await asyncio.sleep(0.6)
        st = ", ".join(f"{a.get('action_type')} {a.get('status')}" for a in self.approvals[:2]) or "nothing held"
        cap = ("Approvals inbox: money and portal writes wait for an approver", st)
        await self.stage("caption", "Proof", *cap, "var(--hold)")
        self.mark("proof", view="approvals", title=cap[0], result=cap[1])
        await self.highlight("side", "Approvals inbox")
        await asyncio.sleep(PROOF_RAW_S)

        await self.dash.locator("#tab-tk").click()
        await asyncio.sleep(0.6)
        tk = " · ".join(f"{x.get('ticket_id')} {x.get('pod')} ({len(x.get('reporters') or [])})" for x in self.tickets[:4])
        cap = ("Ticket board: one ticket per problem, routed to the owning pod", tk or "no tickets")
        await self.stage("caption", "Proof", *cap, "var(--ticket)")
        self.mark("proof", view="tickets", title=cap[0], result=cap[1])
        await self.highlight("side", "Ticket board")
        await asyncio.sleep(PROOF_RAW_S)
        await self.highlight(None)

        self.eval = narrate.load_eval(ROOT)
        self.median_s = median_pipeline_s(self.full)
        self.card = narrate.summary_card(self.eval, self.replay_summary, self.ledger, self.median_s, self.mode)
        cap = ("Measured: evaluation numbers read from eval/results/ at record time",
               " · ".join(self.eval.get("sources") or []) or "no eval results found")
        await self.stage("caption", "Proof", *cap, "var(--warn)")
        await self.stage("summary", self.card)
        self.mark("summary", title=cap[0], result=cap[1])
        await asyncio.sleep(PROOF_RAW_S + 1)
        self.mark("end")

    # ---------------------------------------------------------------- README screenshots (2x, after the replay)
    async def screenshots(self, browser) -> None:
        u, out = self.stack.urls, self.out
        ctx = await browser.new_context(viewport={"width": 880, "height": 1180}, device_scale_factor=2)
        p = await ctx.new_page()
        try:
            await p.goto(u["sim"] + "/")
            await p.wait_for_selector("#msgs .m", timeout=15000)
            await p.add_style_tag(path=str(STAGE / "sim.css"))
            await asyncio.sleep(2.0)  # images
            await p.evaluate(JS_CHAT_SHOT)
            await asyncio.sleep(0.6)
            await p.screenshot(path=str(out / "screen-chat.png"))

            await p.set_viewport_size({"width": 1680, "height": 2200})
            await p.goto(u["agent"] + "/ui")
            await p.wait_for_selector(".inc", timeout=15000)
            await p.add_style_tag(content=SHOT_CSS)
            sc = self.showcase_id
            if sc:
                await p.locator(f'.inc[data-id="{sc}"]').click()
            await asyncio.sleep(2.5)
            clip = await p.evaluate("""() => { const t = document.getElementById('trace'), s = t.closest('section');
                const last = t.lastElementChild; const a = s.getBoundingClientRect();
                const b = last ? last.getBoundingClientRect().bottom : a.bottom;
                return {x: a.x, y: a.y, width: a.width, height: Math.min(a.height, b - a.y + 14)}; }""")
            await p.screenshot(path=str(out / "screen-trace.png"), clip=clip)

            await p.set_viewport_size({"width": 1680, "height": 1300})
            await p.evaluate("document.documentElement.classList.add('shot-json')")
            await asyncio.sleep(0.8)
            await p.evaluate(JS_SCROLL_JSON.replace("behavior: 'smooth'", "behavior: 'instant'"), "decision")
            await asyncio.sleep(0.6)
            await p.locator("section:has(#json)").screenshot(path=str(out / "screen-decision.png"))

            await p.set_viewport_size({"width": 1680, "height": 1000})
            await p.evaluate("document.documentElement.classList.replace('shot-json', 'shot-side')")
            for tab, name in (("#tab-ap", "screen-approvals.png"), ("#tab-tk", "screen-tickets.png")):
                await p.locator(tab).click()
                await asyncio.sleep(1.2)
                await p.screenshot(path=str(out / name), clip=await p.evaluate(JS_SIDE_CLIP))
            self.log("screenshots written")
        except Exception as exc:  # noqa: BLE001  the video matters more than a screenshot
            self.log(f"screenshot step failed: {exc}")
        finally:
            await ctx.close()

    # ---------------------------------------------------------------- hand-off to the edit
    def capture(self) -> dict:
        unchanged = None
        if self.approvals_before is not None:
            def key(xs):
                return sorted((x.get("action_id"), x.get("status")) for x in xs or [])
            unchanged = key(self.approvals_before) == key(self.approvals)
        # the simulator's chat (who quoted what), for claims such as "approves by quoting the hold message"
        sim = [{k: m.get(k) for k in ("seq", "wamid", "from", "type", "scenario_id", "reply_to", "ts")} for m in self.sim_msgs]
        facts = {"scenario": self.scenario, "incidents": self.full, "snapshots": self.snapshots,
                 "case_incidents": self.case_incidents, "case_records": self.case_records, "tickets": self.tickets,
                 "approvals": self.approvals, "ledger": self.ledger, "approvals_unchanged_d9": unchanged,
                 "sim_messages": sim}
        return {"t0": self.t0, "frames": self.cast.frames, "events": self.events, "facts": facts,
                "replay": self.replay_summary, "showcase": self.showcase_id, "eval": self.eval, "card": self.card,
                "median_s": self.median_s, "mode": self.mode, "case_order": self.case_order}

    def kill_children(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()


def rec_ident(rec: dict) -> tuple:
    """What makes a decision record new: its decision, the messages it covers and the replies sent so far.

    reply can be {"text": None, ..., "sent": [...]} when nothing was sent in that turn; "sent" lists every message sent
    for the incident, so its length changes whenever a new reply goes out."""
    d, reply = rec.get("decision") or {}, rec.get("reply") or {}
    return (d.get("rule_id"), d.get("action"), tuple(rec.get("message_ids") or []), reply.get("wamid"),
            len(reply.get("sent") or []), (rec.get("ticket") or {}).get("ticket_id"))


def read_summary(jsonl: Path) -> dict:
    ok = total = 0
    try:
        for line in jsonl.read_text().splitlines():
            ev = json.loads(line)
            if ev.get("event") == "summary":
                return {"ok": int(ev.get("ok", 0)), "total": int(ev.get("total", 0)), "timeout": bool(ev.get("timeout"))}
            if ev.get("event") == "incident":
                total += 1
                ok += bool(ev.get("ok"))
    except (OSError, ValueError):
        pass
    return {"ok": ok, "total": total, "timeout": None}


def median_pipeline_s(full: dict) -> float | None:
    vals = [((f.get("decision_record") or {}).get("timings_ms") or {}).get("total") for f in full.values()]
    vals = [float(v) for v in vals if v]
    return statistics.median(vals) / 1000 if vals else None


# ---------------------------------------------------------------------------------------------------------------- edit
def segments(cap: dict) -> list[dict]:
    """Raw-time segments: intro, one per case caption, one per proof view, the summary card."""
    marks = []
    for ev in cap["events"]:
        if ev["type"] == "intro":
            marks.append({"name": "intro", "kind": "intro", "t": ev["t"]})
        elif ev["type"] == "caption":
            marks.append({"name": ev["case"], "kind": "case", "case": ev["case"], "t": ev["t"], "title": ev.get("title")})
        elif ev["type"] in ("proof", "summary"):  # caption lines on screen (title, second line), when recorded
            name, kind = (f"proof:{ev['view']}", "proof") if ev["type"] == "proof" else ("summary", "summary")
            marks.append({"name": name, "kind": kind, "view": ev.get("view"), "t": ev["t"], "title": ev.get("title"),
                          "results": [ev["result"]] if ev.get("result") else []})
    end = next((ev["t"] for ev in cap["events"] if ev["type"] == "end"), cap["events"][-1]["t"])
    segs = []
    for i, m in enumerate(marks):
        m["raw_start"], m["raw_end"] = m["t"], (marks[i + 1]["t"] if i + 1 < len(marks) else end)
        m["anchors"] = [ev["t"] for ev in cap["events"] if ev["type"] == "incident_done" and m["kind"] == "case"
                        and m["raw_start"] < ev["t"] < m["raw_end"] - 0.5]
        if m["kind"] == "case":
            m["results"] = [ev.get("result") for ev in cap["events"] if ev["type"] == "incident_done"
                            and ev.get("case") == m.get("case")]
        m.setdefault("results", [])
        segs.append(m)
    return segs


def write_texts(segs: list[dict], cap: dict) -> None:
    """The full narration of every segment ("text") and a short form ("text_short") that synthesize() uses only when
    the video would otherwise run over its length cap. Both come from the captured records only."""
    for short in (False, True):
        f = narrate.Facts(cap["facts"])  # fresh per pass: Facts remembers what was already said (pod, "one incident")
        rec = (f.incidents.get(cap.get("showcase")) or {}).get("decision_record")
        for s in segs:
            if s["kind"] == "intro":
                t = narrate.narrate_intro(cap["mode"], short)
            elif s["kind"] == "case":
                t = narrate.narrate_case(s["case"], f, short)
            elif s["kind"] == "proof":
                t = narrate.narrate_proof(s["view"], f, rec, short)
            else:
                t = narrate.narrate_summary(cap["eval"], cap["replay"], short)
            s["text_short" if short else "text"] = t


def pick_voice(pref: str | None) -> str | None:
    listing = subprocess.run(["say", "-v", "?"], capture_output=True, text=True, check=False).stdout
    for v in ([pref] if pref else []) + ["Rishi", "Aman"]:
        if re.search(rf"^{re.escape(v)}\s", listing, re.M):
            return v
    return None


def tts(text: str, path: Path, voice: str | None, rate: int | None = None) -> float:
    cmd = ["say", "-o", str(path), "--file-format=WAVE", f"--data-format=LEI16@{RATE}"]
    if voice:
        cmd += ["-v", voice]
    if rate:
        cmd += ["-r", str(rate)]
    subprocess.run(cmd + [narrate.speech(text)], check=True)
    with wave.open(str(path)) as w:
        return w.getnframes() / w.getframerate()


def default_rate(voice: str | None, clips: Path) -> float:
    """The voice's own speaking rate in `say -r` units (words per minute), measured against an explicit -r 200."""
    ref = "The matcher checks the plate against the portal, and the rule table decides what happens next."
    d0 = tts(ref, clips / "rate-default.wav", voice)
    d1 = tts(ref, clips / "rate-200.wav", voice, 200)
    return 200.0 * d1 / d0 if d0 > 0 else 185.0


def synthesize(segs: list[dict], clips: Path, voice: str | None, max_total: float, log: Log) -> list[str]:
    """One clip per segment, fitted to the length cap. In order, only as far as needed: the full narration at the voice's
    own rate; the short form, longest clip first; 5 then 10 % faster speech; no voice over the ledger, approvals and
    ticket views (their captions carry the same facts). Returns the steps taken."""
    clips.mkdir(parents=True, exist_ok=True)
    made: dict[tuple, tuple[str, float]] = {}

    def speak(i: int, s: dict, rate: int | None) -> None:
        if not s.get("text"):
            s["clip"], s["narr_s"] = None, 0.0
            return
        key = (s["text"], rate)
        if key not in made:
            p = clips / f"{i:02d}-{s['name'].replace(':', '-')}-{len(made):02d}.wav"
            made[key] = (str(p), tts(s["text"], p, voice, rate))
        s["clip"], s["narr_s"] = made[key]

    def need() -> float:
        return sum(need_s(s) for s in segs)

    rate, steps = None, []
    for i, s in enumerate(segs):
        speak(i, s, rate)
    first = need()
    for i in sorted(range(len(segs)), key=lambda k: -segs[k]["narr_s"]):
        if need() <= max_total:
            break
        s = segs[i]
        if s.get("text_short") and s["text_short"] != s["text"]:
            s["text"] = s["text_short"]
            speak(i, s, rate)
            steps.append(f"short {s['name']}")
    if need() > max_total:
        base = default_rate(voice, clips)
        for factor in (1.05, 1.10):
            rate = int(round(base * factor))
            for i, s in enumerate(segs):
                speak(i, s, rate)
            steps.append(f"rate {rate} (x{factor:.2f})")
            if need() <= max_total:
                break
    for name in ("proof:ledger", "proof:approvals", "proof:tickets"):
        if need() <= max_total:
            break
        s = next((x for x in segs if x["name"] == name and x.get("clip")), None)
        if s:
            s["text"], s["clip"], s["narr_s"] = "", None, 0.0
            steps.append(f"no voice on {name}")
    log(f"narration: {sum(s['narr_s'] for s in segs):.1f} s in {sum(1 for s in segs if s.get('clip'))} clips (voice "
        f"{voice or 'default'}, rate {rate or 'default'}); needs {need():.1f} s of {max_total:.0f} s"
        + (f" (full form needed {first:.1f} s; fitted: {', '.join(steps)})" if steps else ""))
    if need() > max_total:
        log(f"WARNING: the narration alone needs {need():.1f} s, over the {max_total:.0f} s cap")
    return steps


def need_s(s: dict) -> float:
    return max(MIN_SEG, s["narr_s"] + LEAD + TAIL) if s.get("narr_s") else MIN_SEG


def plan(segs: list[dict], max_total: float) -> float:
    """Output length per segment: max(narration need, raw length / S); S >= 1 chosen so the sum fits the target."""
    need = [need_s(s) for s in segs]
    raw = [s["raw_end"] - s["raw_start"] for s in segs]
    target = min(max_total, max(sum(need) * 1.25, sum(need) + 10))

    def total(S: float) -> float:
        return sum(max(n, r / S) for n, r in zip(need, raw))

    if total(1.0) <= target:
        S = 1.0
    else:
        lo, hi = 1.0, 10000.0
        for _ in range(60):
            mid = math.sqrt(lo * hi)
            lo, hi = (lo, mid) if total(mid) <= target else (mid, hi)
        S = hi
    t = 0.0
    for s, n, r in zip(segs, need, raw):
        s["out_start"], s["out_len"] = t, max(n, r / S)
        s["out_end"] = t + s["out_len"]
        t = s["out_end"]
        s["pieces"] = pieces(s)
    return S


def pieces(s: dict) -> list[dict]:
    """Split a segment at its incident completions; each piece's share grows with the square root of its raw length."""
    bounds = [s["raw_start"]] + s.get("anchors", []) + [s["raw_end"]]
    raw = [max(b - a, 1e-3) for a, b in zip(bounds, bounds[1:])]
    w = [math.sqrt(r) for r in raw]
    lens = [s["out_len"] * x / sum(w) for x in w]
    out, t = [], s["out_start"]
    for (a, b), ln in zip(zip(bounds, bounds[1:]), lens):
        out.append({"raw_start": a, "raw_end": b, "out_start": t, "out_end": t + ln})
        t += ln
    out[-1]["out_end"] = s["out_end"]
    return out


def to_raw(segs: list[dict], tau: float) -> float:
    for s in segs:
        if tau < s["out_end"] or s is segs[-1]:
            for p in s["pieces"]:
                if tau < p["out_end"] or p is s["pieces"][-1]:
                    span = max(p["out_end"] - p["out_start"], 1e-6)
                    return p["raw_start"] + (tau - p["out_start"]) * (p["raw_end"] - p["raw_start"]) / span
    return segs[-1]["raw_end"]


def to_out(segs: list[dict], t: float) -> float:
    for s in segs:
        for p in s["pieces"]:
            if p["raw_start"] <= t < p["raw_end"]:
                return p["out_start"] + (t - p["raw_start"]) * (p["out_end"] - p["out_start"]) / max(p["raw_end"] - p["raw_start"], 1e-6)
    return 0.0 if t < segs[0]["raw_start"] else segs[-1]["out_end"]


def write_concat(frames: list[tuple[float, str]], segs: list[dict], frames_dir: Path, dst: Path) -> float:
    total = segs[-1]["out_end"]
    ts = [f[0] for f in frames]
    runs: list[list] = []
    for n in range(int(round(total * FPS))):
        k = max(0, bisect.bisect_right(ts, to_raw(segs, n / FPS)) - 1)
        if runs and runs[-1][0] == k:
            runs[-1][1] += 1
        else:
            runs.append([k, 1])
    lines = ["ffconcat version 1.0"]
    for k, c in runs:
        lines += [f"file '{frames_dir / frames[k][1]}'", f"duration {c / FPS:.6f}"]
    lines.append(f"file '{frames_dir / frames[runs[-1][0]][1]}'")  # the demuxer ignores the last entry's duration
    dst.write_text("\n".join(lines) + "\n")
    return total


def write_narration(segs: list[dict], total: float, dst: Path) -> None:
    buf = bytearray(int(total * RATE) * 2)
    for s in segs:
        if not s.get("clip"):
            continue
        with wave.open(s["clip"]) as w:
            if (w.getframerate(), w.getsampwidth(), w.getnchannels()) != (RATE, 2, 1):
                raise RuntimeError(f"unexpected clip format in {s['clip']}")
            data = w.readframes(w.getnframes())
        s["voice_start"] = s["out_start"] + LEAD
        off = int(s["voice_start"] * RATE) * 2
        end = min(len(buf), off + len(data))
        buf[off:end] = data[: end - off]
    with wave.open(str(dst), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(bytes(buf))


def encode(concat: Path, wav: Path, total: float, dst: Path, log: Log) -> None:
    # The screencast JPEGs are full-range BT.601; the video is limited-range BT.709 yuv420p with matching tags, the form
    # every player and upload site expects for 1080p (full range shows crushed blacks where the range flag is ignored).
    # Via RGB: swscale's direct YUV->YUV path does not change the matrix (white came out tinted, R 253). setparams tags
    # the frames, because ffmpeg >= 7 configures the encoder from the frames and drops the -color_* options.
    vf = (f"fps={FPS},format=rgb24,scale={W}:{H}:flags=lanczos:out_color_matrix=bt709:out_range=tv,format=yuv420p,"
          "setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv")
    tags = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv"]
    for crf in (20, 24, 28):
        cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(concat),
               "-i", str(wav), "-map", "0:v:0", "-map", "1:a:0", "-vf", vf, "-c:v", "libx264", "-preset", "medium",
               "-crf", str(crf), "-g", str(FPS * 4), *tags, "-c:a", "aac", "-b:a", "128k", "-ac", "2", "-ar", str(RATE),
               "-movflags", "+faststart", "-t", f"{total:.3f}", str(dst)]
        subprocess.run(cmd, check=True)
        mb = dst.stat().st_size / 1e6
        log(f"encoded {dst.name}: {mb:.1f} MB at crf {crf}")
        if mb <= MAX_MB:
            return


def probe(path: Path) -> dict:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration,size:stream=codec_name,width,height,channels",
                        "-of", "json", str(path)], capture_output=True, text=True)
    return json.loads(r.stdout or "{}")


def mmss(t: float) -> str:
    t = max(0, int(round(t)))
    return f"{t // 60}:{t % 60:02d}"


def srt_time(t: float) -> str:
    ms = int(round(max(t, 0) * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def write_srt(segs: list[dict], dst: Path) -> None:
    """Narration as subtitles: sentences spread over each clip in proportion to their length."""
    cues = []
    for s in segs:
        if not s.get("clip"):
            continue
        sents = [x for x in re.split(r"(?<=[.!?])\s+", s["text"].strip()) if x]
        t, total_chars = s["voice_start"], sum(len(x) for x in sents) or 1
        for x in sents:
            d = s["narr_s"] * len(x) / total_chars
            cues.append((t, t + d, x))
            t += d
    dst.write_text("".join(f"{i}\n{srt_time(a)} --> {srt_time(b)}\n{txt}\n\n" for i, (a, b, txt) in enumerate(cues, 1)),
                   encoding="utf-8")


PROOF_NAMES = {"json": "decision record (JSON)", "ledger": "SIE ledger", "approvals": "approvals inbox",
               "tickets": "ticket board"}


def label(s: dict) -> str:
    return {"intro": "Intro", "summary": "Measured (eval numbers)"}.get(s["kind"]) or (
        f"Proof: {PROOF_NAMES.get(s['view'], s['view'])}" if s["kind"] == "proof" else s["name"])


def chapter(s: dict) -> str:
    """One chapter line; the four proof views share one chapter."""
    if s["kind"] == "proof":
        return f"{mmss(s['out_start'])} Proof: decision record, SIE ledger, approvals inbox, ticket board"
    return f"{mmss(s['out_start'])} {label(s)}" + (f": {s['title']}" if s["kind"] == "case" and s.get("title") else "")


def write_script(segs: list[dict], cap: dict, a: argparse.Namespace, info: dict, dst: Path) -> None:
    mode = "live SIE calls" if cap["mode"] == "live" else "SIE_FAKE replay (offline test run, not a live recording)"
    intro = (f"Recorded {info['recorded_at']} with `{info['command']}` ({mode}). Video: `gaadidesk-demo.mp4`, "
             f"{mmss(info['duration_s'])}. The chat and dashboard are the real stack; long waits between messages are "
             f"compressed (raw {mmss(info['raw_s'])}). Captions and narration were written after the run from its decision "
             "records, so they say only what happened.")
    lines = ["# GaadiDesk demo: script and timeline", "", intro, "", "## Chapters (paste into the video description)", ""]
    lines += [chapter(s) for s in segs if s["kind"] != "proof" or s["view"] == "json"]
    lines += ["", "## Segments", "", "| Time | Segment | Caption / result on screen | Narration |", "|---|---|---|---|"]
    for s in segs:
        shown = " / ".join(x for x in [s.get("title")] + (s.get("results") or []) if x) or label(s)
        lines.append(f"| {mmss(s['out_start'])}-{mmss(s['out_end'])} | {label(s)} | {shown.replace('|', '/')} | "
                     f"{(s.get('text') or '').replace('|', '/')} |")
    lines += ["", "## Narration only (for a human re-record)", ""]
    lines += [f"**{mmss(s['out_start'])} {label(s)}.** {s['text']}" + "\n" for s in segs if s.get("text")]
    check = (f"{cap['replay'].get('ok')} of {cap['replay'].get('total')} incidents matched their expectation; "
             "full output in `run_demo.txt`.")
    lines += ["## Replay check (scripts/run_demo.py)", "", check, ""]
    dst.write_text("\n".join(lines), encoding="utf-8")


def _repo_relative(obj):
    """Absolute paths inside the repo become repo-relative (where `make export` resolves them), so the committed
    demo_timeline.json names no local home directory. Paths outside the repo are left as they are."""
    root = str(ROOT) + os.sep
    if isinstance(obj, str):
        return obj.replace(root, "")
    if isinstance(obj, list):
        return [_repo_relative(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _repo_relative(v) for k, v in obj.items()}
    return obj


def write_timeline(segs: list[dict], cap: dict, info: dict, dst: Path) -> None:
    t0 = cap["t0"]
    evs = []
    for ev in cap["events"]:
        e = {k: v for k, v in ev.items() if k != "t"}
        e["raw_offset_s"] = round(ev["t"] - t0, 3)
        e["video_offset_s"] = round(to_out(segs, ev["t"]), 3)
        evs.append(e)
    seg_out = [{"name": s["name"], "kind": s["kind"], "raw_start_s": round(s["raw_start"] - t0, 3),
                "raw_end_s": round(s["raw_end"] - t0, 3), "video_start_s": round(s["out_start"], 3),
                "video_end_s": round(s["out_end"], 3), "title": s.get("title"), "results": s.get("results") or [],
                "narration": s.get("text"), "narration_s": round(s.get("narr_s") or 0, 3),
                "voice_start_s": round(s.get("voice_start", s["out_start"]), 3)} for s in segs]
    doc = {**info, "events": evs, "segments": seg_out, "replay": cap["replay"], "showcase_incident": cap["showcase"],
           "eval_sources": (cap.get("eval") or {}).get("sources"), "summary_card": cap.get("card"),
           "incidents": {c: ids for c, ids in cap["facts"]["case_incidents"].items()}}
    dst.write_text(json.dumps(_repo_relative(doc), ensure_ascii=False, indent=2), encoding="utf-8")


def edit(cap: dict, a: argparse.Namespace, work: Path, out: Path, log: Log, info: dict) -> None:
    segs = segments(cap)
    if not segs or not cap["frames"]:
        raise RuntimeError("nothing was recorded")
    write_texts(segs, cap)
    voice = pick_voice(a.voice)
    synthesize(segs, work / "clips", voice, a.max_seconds, log)
    S = plan(segs, a.max_seconds)
    total = write_concat(cap["frames"], segs, work / "frames", work / "frames.ffconcat")
    write_narration(segs, total, work / "narration.wav")
    log(f"edit: raw {segs[-1]['raw_end'] - segs[0]['raw_start']:.0f} s -> video {total:.1f} s (S = {S:.2f})")
    encode(work / "frames.ffconcat", work / "narration.wav", total, out / "gaadidesk-demo.mp4", log)
    pr = probe(out / "gaadidesk-demo.mp4")
    info.update({"duration_s": round(float((pr.get("format") or {}).get("duration") or total), 3),
                 "raw_s": round(segs[-1]["raw_end"] - segs[0]["raw_start"], 1), "compression_S": round(S, 3),
                 "voice": voice or "default", "size_mb": round(int((pr.get("format") or {}).get("size") or 0) / 1e6, 2),
                 "streams": pr.get("streams")})
    write_srt(segs, out / "gaadidesk-demo.srt")
    write_script(segs, cap, a, info, out / "demo-script.md")
    write_timeline(segs, cap, info, out / "demo_timeline.json")


# ------------------------------------------------------------------------------------------------------------- publish
@contextlib.contextmanager
def no_interrupts():
    """Ctrl-C and SIGTERM are ignored while a finished take moves into --out, so --out never holds half of each take."""
    old = {s: signal.signal(s, signal.SIG_IGN) for s in (signal.SIGINT, signal.SIGTERM)}
    try:
        yield
    finally:
        for s, h in old.items():
            signal.signal(s, signal.SIG_DFL if h is None else h)  # None: a handler not set from Python


def _rm(p: Path) -> None:
    if p.is_dir() and not p.is_symlink():
        shutil.rmtree(p)
    elif p.exists() or p.is_symlink():
        p.unlink()


def publish(out: Path, entries: list[tuple[str, Path | None]]) -> list[str]:
    """Replace entries of `out` (files, or the state and raw dirs) by this take's: (name, new path), or (name, None) when
    this take has none (the old one is removed, so `out` never mixes two takes). Each new entry is first moved next to
    its target as .<name>.new (a rename, or a copy when $TMPDIR is on another volume); if that fails, what was moved goes
    back and `out` is unchanged. Then each is renamed into place. Returns the names written."""
    ready: list[tuple[str, Path, Path]] = []
    try:
        for name, src in entries:
            if src is None:
                continue
            tmp = out / f".{name}.new"
            _rm(tmp)
            try:
                shutil.move(str(src), str(tmp))
            except BaseException:
                if src.exists():  # a copy that broke off; the source is still there
                    _rm(tmp)
                raise
            ready.append((name, src, tmp))
    except BaseException:
        for _name, src, tmp in reversed(ready):
            shutil.move(str(tmp), str(src))
        raise
    for name, _src, tmp in ready:
        dst = out / name
        if dst.is_dir() and not dst.is_symlink():  # a directory is not renamed over a non-empty one: swap via .old
            old = out / f".{name}.old"
            _rm(old)
            dst.rename(old)
            tmp.rename(dst)
            _rm(old)
        else:
            tmp.replace(dst)
    for name, src in entries:
        if src is None:
            _rm(out / name)
    return [name for name, _src, _tmp in ready]


def relocate_paths(db: Path, old: str, new: str) -> int:
    """The agent stores absolute media paths (media_assets.local_path, the messages' raw JSON). The take ran with its state
    in the work dir; before that state becomes <out>/state, point those paths there, so a dashboard opened on the kept DB
    still finds its media. Text values only; returns the number of values changed."""
    if old == new or not db.exists() or any(c in old + new for c in '"\\'):  # a quote or backslash would break the JSON
        return 0
    con = sqlite3.connect(db, timeout=5)
    try:
        n = 0
        tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
        for t in tables:
            for col in [r[1] for r in con.execute(f'PRAGMA table_info("{t}")')]:
                n += con.execute(f'UPDATE "{t}" SET "{col}" = replace("{col}", ?, ?) WHERE typeof("{col}") = \'text\' '
                                 f'AND instr("{col}", ?) > 0', (old, new, old)).rowcount
        con.commit()
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        con.close()
    return n


def publish_take(out: Path, edit_dir: Path, work: Path, keep_state: bool, state_at: str, log: Log) -> list[str]:
    """Move a finished take into `out`, replacing the previous one: the edit's files from `edit_dir`; if the take was never
    published, its screenshots and run_demo.txt from <work>/out and, with keep_state, its state from <work>/state (which
    ran at `state_at`) as <out>/state. Returns the names written."""
    take, state = work / "out", work / "state"
    entries = [(n, edit_dir / n if (edit_dir / n).exists() else None) for n in EDIT_FILES]
    if take.is_dir():
        entries += [(n, take / n if (take / n).exists() else None) for n in TAKE_FILES if n not in EDIT_FILES]
    if keep_state and state.is_dir():
        try:
            n = relocate_paths(state / "agent.db", state_at.rstrip(os.sep) + os.sep, str(out / "state") + os.sep)
            log(f"kept state: {n} stored path(s) in agent.db now point at {out / 'state'}")
        except sqlite3.Error as exc:
            log(f"could not update the media paths in agent.db: {exc}")
        entries.append(("state", state))
    with no_interrupts():
        made = publish(out, entries)
        shutil.rmtree(take, ignore_errors=True)  # published; a later --re-edit of <work> then only redoes the edit
    return made


# ---------------------------------------------------------------------------------------------------------------- main
def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True, help="output directory (docs/media for the real recording)")
    ap.add_argument("--speed", type=float, default=4.0, help="scenario replay speed for run_demo.py (default 4)")
    ap.add_argument("--fake", action="store_true", help="SIE_FAKE=1: offline FakeSIE, for testing the recorder")
    ap.add_argument("--keep-raw", action="store_true", help="keep frames, clips and logs in <out>/raw/")
    ap.add_argument("--keep-state", action="store_true", help="keep the stack's state (agent DB, mocks, traces) in <out>/state/")
    ap.add_argument("--warmup", action="store_true", help="run scripts/sie_warmup.py before recording (live only)")
    ap.add_argument("--port-base", type=int, default=8000, help="agent port; simulator +90, mocks +100 (default 8000)")
    ap.add_argument("--scenario", default="samples/demo.json")
    ap.add_argument("--max-seconds", type=float, default=178.0, help="video length cap (default 178)")
    ap.add_argument("--voice", help="macOS `say` voice (default Rishi, else Aman, else the system voice)")
    ap.add_argument("--re-edit", metavar="RAW_DIR",
                    help="only redo the edit (narration, timing, video, script, timeline) from <out>/raw of a --keep-raw run, "
                         "or from the kept work dir of a take whose edit failed")
    return ap.parse_args(argv)


def _interrupt(signum, frame):
    raise KeyboardInterrupt


def re_edit(a: argparse.Namespace, argv: list[str], out: Path, log: Log) -> int:
    """Redo only the edit (narration, timing, encode, script, timeline) from a kept raw dir: no stack, no SIE calls.
    The video shows what was recorded, so the narration uses the facts and eval numbers captured at record time.
    The edit goes to a temp dir and replaces the files in --out only when it succeeded. From the work dir of a take whose
    edit failed (never published), the take's screenshots, run_demo.txt and kept state go out with the new edit."""
    raw = Path(a.re_edit).resolve()
    src = raw / "capture.json"
    if not src.exists():
        log(f"{src} not found: --re-edit needs the raw dir of a run made with --keep-raw")
        return 2
    d = json.loads(src.read_text(encoding="utf-8"))
    cap, info = d["cap"], d["info"]
    info["re_edited"] = {"at": datetime.now().astimezone().isoformat(timespec="seconds"),
                         "command": "uv run python scripts/record_demo.py " + " ".join(argv)}
    keep_state = (raw / "out").is_dir() and (raw / "state").is_dir() and "state_dir" in info
    if keep_state:  # the state is published now, into this --out
        info["state_dir"], info["agent_db"] = str(out / "state"), str(out / "state" / "agent.db")
    log.open(raw / "record.log")
    staged = Path(tempfile.mkdtemp(prefix="gaadidesk-edit-"))
    try:
        edit(cap, a, raw, staged, log, info)
        made = publish_take(out, staged, raw, keep_state, d.get("state_at") or str(raw / "state"), log)
        log(f"re-edit done: {info.get('duration_s')} s video, {info.get('size_mb')} MB; wrote {', '.join(made)} in {out}")
        return 0
    except KeyboardInterrupt:
        log(f"interrupted: {out} is unchanged")
        return 130
    except Exception as exc:  # noqa: BLE001
        log(f"edit failed: {type(exc).__name__}: {exc}; {out} is unchanged")
        return 1
    finally:
        log.close()
        shutil.rmtree(staged, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    a = parse_args(argv)
    log = Log()
    missing = [t for t in ("ffmpeg", "ffprobe", "say") if not shutil.which(t)]
    if missing:
        log(f"missing tool(s): {', '.join(missing)} (ffmpeg via Homebrew; `say` is macOS)")
        return 2
    out = Path(a.out).resolve()
    if a.re_edit:
        out.mkdir(parents=True, exist_ok=True)
        return re_edit(a, argv if argv is not None else sys.argv[1:], out, log)
    # The take writes only into `work` (screenshots, run_demo.txt and the edit into work/out, the stack's state into
    # work/state); publish_take() moves it into --out once the edit succeeded. Until then --out keeps the previous take.
    work = Path(tempfile.mkdtemp(prefix="gaadidesk-rec-")).resolve()
    staged, state = work / "out", work / "state"
    stack = Stack(state, port_base=a.port_base, fake=a.fake, log=log)
    busy = stack.busy_ports()
    if busy:
        log(f"port(s) {busy} already in use: stop the other stack (make dev?) or pass --port-base ({out} is unchanged)")
        shutil.rmtree(work, ignore_errors=True)
        return 2
    out.mkdir(parents=True, exist_ok=True)
    staged.mkdir()
    log.open(work / "record.log")
    signal.signal(signal.SIGTERM, _interrupt)
    cmd = "uv run python scripts/record_demo.py " + " ".join(argv if argv is not None else sys.argv[1:])
    info = {"recorded_at": datetime.now().astimezone().isoformat(timespec="seconds"), "command": cmd,
            "mode": "fake" if a.fake else "live", "speed": a.speed, "scenario": a.scenario,
            "ports": stack.ports, "video": "gaadidesk-demo.mp4", "screenshots": list(SHOTS)}
    if a.keep_state:  # where the state will be once the take is published
        info["agent_db"] = str(out / "state" / stack.paths["agent_db"].name)
        info["state_dir"] = str(out / "state")
    rec, cap = None, None
    rc = 0
    try:
        if a.warmup and not a.fake:
            log("warming up SIE models (scripts/sie_warmup.py)")
            subprocess.run([sys.executable, str(HERE / "sie_warmup.py")], cwd=ROOT, env=stack.env(), check=False)
        elif a.warmup:
            log("--warmup ignored with --fake")
        stack.start()
        rec = Recorder(a, stack, work, staged, log)
        cap = asyncio.run(rec.run())
    except KeyboardInterrupt:
        log("interrupted: stopping the stack")
        rc = 130
    except Exception as exc:
        log(f"recording failed: {type(exc).__name__}: {exc}")
        rc = 1
    finally:
        if rec:
            rec.kill_children()
        stack.stop()
        log("stack stopped")
    try:
        if rc == 0:
            # everything the edit needs besides the frames: `--re-edit <out>/raw` redoes the edit without a new run
            (work / "capture.json").write_text(json.dumps({"cap": cap, "info": info, "state_at": str(state)},
                                                          ensure_ascii=False, default=str), encoding="utf-8")
            edit(cap, a, work, staged, log, info)
            made = publish_take(out, staged, work, a.keep_state, str(state), log)
            log(f"done: {info.get('duration_s')} s video, {info.get('size_mb')} MB; wrote {', '.join(made)} in {out}")
            if (out / "run_demo.txt").exists() and cap["replay"].get("total"):
                log(f"replay: {cap['replay']['ok']} of {cap['replay']['total']} incidents as expected (run_demo.txt)")
    except KeyboardInterrupt:
        rc = 130
    except Exception as exc:
        log(f"edit failed: {type(exc).__name__}: {exc}")
        rc = 1
    finally:
        log.close()
        finish(work, out, a, rc)
    return rc


def finish(work: Path, out: Path, a: argparse.Namespace, rc: int) -> None:
    """After the take: its raw dir into --out (--keep-raw) or away; a failed take's work dir is kept when asked to keep
    anything or when only its edit failed, and --out (the previous take) is unchanged."""
    if rc == 0 and a.keep_raw:
        try:
            with no_interrupts():
                publish(out, [("raw", work)])
            print(f"raw frames, clips and logs kept in {out / 'raw'} (large: do not commit)", file=sys.stderr)
        except Exception as exc:  # noqa: BLE001  the take itself is published
            print(f"could not move the raw files to {out / 'raw'} ({exc}); they are in {work}", file=sys.stderr)
    elif rc == 0:
        shutil.rmtree(work, ignore_errors=True)
    elif a.keep_raw or a.keep_state or (work / "capture.json").exists():
        hint = (f"; to finish it: uv run python scripts/record_demo.py --out {out} --re-edit {work}"
                if (work / "capture.json").exists() else "")
        print(f"{out} is unchanged; this take's logs, state and frames are kept in {work}{hint}", file=sys.stderr)
    else:
        shutil.rmtree(work, ignore_errors=True)
        print(f"{out} is unchanged", file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())
