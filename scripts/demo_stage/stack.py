"""Start the demo stack (mocks, WhatsApp simulator, agent) like scripts/dev.sh, with every bit of state in one directory.

Used by scripts/record_demo.py. Nothing here touches the developer's gaadidesk.db, mocks/*.db, traces/ or data/: the agent
gets DB_PATH, MEDIA_DIR, TRACE_DIR and INDEX_DIR inside `state_dir`, the mocks get MOCKS_PORTAL_DB / MOCKS_TICKETING_DB
there (freshly seeded), and the simulator keeps its state in memory. Ports: agent = base, simulator = base + 90,
mocks = base + 100 (8000 / 8090 / 8100 by default)."""

from __future__ import annotations

import os
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]


def port_busy(port: int) -> bool:
    """True if something accepts connections on the port or it cannot be bound on 127.0.0.1.

    The bind probe uses SO_REUSEADDR, as uvicorn does: the TIME_WAIT sockets a stack leaves for ~30 s after it stopped
    do not stop uvicorn from binding, so they must not make the port look busy either."""
    with socket.socket() as s:
        s.settimeout(0.3)
        if s.connect_ex(("127.0.0.1", port)) == 0:
            return True
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
        except OSError:
            return True
    return False


class Stack:
    def __init__(self, state_dir: Path, *, port_base: int = 8000, fake: bool = False, log=print):
        self.state = Path(state_dir)
        self.fake, self.log = fake, log
        self.ports = {"agent": port_base, "sim": port_base + 90, "mocks": port_base + 100}
        self.urls = {k: f"http://127.0.0.1:{p}" for k, p in self.ports.items()}
        self.procs: list[tuple[str, subprocess.Popen]] = []
        self._logs: list = []
        self.paths = {"agent_db": self.state / "agent.db", "media": self.state / "media", "traces": self.state / "traces",
                      "index": self.state / "index", "portal_db": self.state / "portal.db",
                      "ticketing_db": self.state / "ticketing.db", "logs": self.state / "logs"}

    # ------------------------------------------------------------------ lifecycle
    def busy_ports(self) -> list[int]:
        return [p for p in self.ports.values() if port_busy(p)]

    def env(self) -> dict[str, str]:
        p, u = self.paths, self.urls
        env = {**os.environ, "DB_PATH": str(p["agent_db"]), "MEDIA_DIR": str(p["media"]), "TRACE_DIR": str(p["traces"]),
               "INDEX_DIR": str(p["index"]), "GRAPH_BASE_URL": u["sim"], "PORTAL_BASE_URL": f"{u['mocks']}/portal",
               "TICKETING_BASE_URL": f"{u['mocks']}/ticketing", "AGENT_BASE_URL": u["agent"],
               "MOCKS_PORTAL_DB": str(p["portal_db"]), "MOCKS_TICKETING_DB": str(p["ticketing_db"]),
               "PYTHONUNBUFFERED": "1"}
        if self.fake:  # offline: FakeSIE, and no key reaches any process
            env.update({"SIE_FAKE": "1", "SIE_API_KEY": "", "ANTHROPIC_API_KEY": ""})
        else:  # a stray SIE_FAKE=1 in the shell or in .env must not turn a live recording into a fake one
            env["SIE_FAKE"] = "0"
        return env

    def start(self) -> None:
        busy = self.busy_ports()
        if busy:
            raise RuntimeError(f"port(s) {busy} already in use; stop the other stack (make dev?) or pass --port-base")
        for k in ("media", "traces", "index", "logs"):
            self.paths[k].mkdir(parents=True, exist_ok=True)
        src_index = ROOT / "data" / "index" / "sop_index.npz"
        if not self.fake and src_index.exists():  # live: reuse the cached bge-m3 SOP embeddings (read-only copy, no SIE calls)
            shutil.copy2(src_index, self.paths["index"] / src_index.name)
        env = self.env()
        self.log(f"seeding mocks into {self.state}")
        subprocess.run([sys.executable, "-m", "mocks.data.seed", "--portal-db", str(self.paths["portal_db"]),
                        "--ticketing-db", str(self.paths["ticketing_db"])], cwd=ROOT, env=env, check=True,
                       stdout=subprocess.DEVNULL)
        a, s, m = self.ports["agent"], self.ports["sim"], self.ports["mocks"]
        self._spawn("mocks", [sys.executable, "-m", "uvicorn", "mocks.main:app", "--host", "127.0.0.1", "--port", str(m),
                              "--log-level", "warning"], env)
        sim_env = {**env, "PORT": str(s), "AGENT_WEBHOOK_URL": f"{self.urls['agent']}/webhooks/whatsapp",
                   "SIM_PUBLIC_URL": self.urls["sim"], "PYTHONPATH": str(ROOT / "tools" / "whatsapp-sim")}
        self._spawn("sim", [sys.executable, "-m", "whatsapp_sim"], sim_env)
        self._spawn("agent", [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(a),
                              "--log-level", "info"], env)
        self._wait(f"{self.urls['mocks']}/health", "mocks")
        self._wait(f"{self.urls['sim']}/api/state", "sim")
        self._wait(f"{self.urls['agent']}/healthz", "agent")
        self._wait_kb()

    def _spawn(self, name: str, cmd: list[str], env: dict[str, str]) -> None:
        log = open(self.paths["logs"] / f"{name}.log", "w")  # noqa: SIM115  closed in stop()
        self._logs.append(log)
        proc = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        self.procs.append((name, proc))
        self.log(f"started {name} (pid {proc.pid})")

    def _wait(self, url: str, name: str, timeout: float = 60) -> None:
        deadline = time.time() + timeout
        proc = dict(self.procs)[name]
        while time.time() < deadline:
            if proc.poll() is not None:
                raise RuntimeError(f"{name} exited with {proc.returncode}; see {self.paths['logs'] / (name + '.log')}")
            try:
                if httpx.get(url, timeout=2).status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            time.sleep(0.3)
        raise TimeoutError(f"{name} did not answer {url} within {timeout:.0f} s")

    def _wait_kb(self, timeout: float = 240) -> None:
        """The agent loads the SOP index in a background thread; replies need it, so wait until chunks are loaded."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                if int(httpx.get(f"{self.urls['agent']}/healthz", timeout=5).json().get("kb_chunks") or 0) > 0:
                    return
            except (httpx.HTTPError, ValueError):
                pass
            time.sleep(0.5)
        self.log("warning: the SOP knowledge base did not load in time; SOP answers may fall back to a handoff")

    def stop(self) -> None:
        for name, p in reversed(self.procs):
            if p.poll() is None:
                try:
                    os.killpg(p.pid, signal.SIGTERM)
                except (ProcessLookupError, PermissionError):
                    p.terminate()
        for name, p in reversed(self.procs):
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    p.kill()
                p.wait(5)
        self.procs.clear()
        for f in self._logs:
            f.close()
        self._logs.clear()
        self.checkpoint()

    def checkpoint(self) -> None:
        """Fold each SQLite write-ahead log into its database once the processes are gone, so that agent.db alone holds
        the whole run (the agent leaves most of it in agent.db-wal, which a copy or a commit of agent.db would drop)."""
        for k in ("agent_db", "portal_db", "ticketing_db"):
            p = self.paths[k]
            if not p.exists():
                continue
            try:
                con = sqlite3.connect(p, timeout=5)
                try:
                    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                finally:
                    con.close()
            except sqlite3.Error as exc:
                self.log(f"could not checkpoint {p.name}: {exc}")
