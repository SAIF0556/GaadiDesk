"""Mock Fleet Portal + ticketing on one FastAPI app (:8100).  `uv run uvicorn mocks.main:app --port 8100`"""

from __future__ import annotations

import os

from fastapi import FastAPI

from mocks.data.seed import DEFAULT_PORTAL_DB, DEFAULT_TICKETING_DB, seed_portal
from mocks.portal.api import make_portal_router
from mocks.portal.store import PortalStore
from mocks.ticketing.api import make_ticketing_router
from mocks.ticketing.store import TicketStore


def create_app(portal_db: str | None = None, ticketing_db: str | None = None, *, auto_seed: bool = True) -> FastAPI:
    portal_path = portal_db or os.getenv("MOCKS_PORTAL_DB", DEFAULT_PORTAL_DB)
    ticketing_path = ticketing_db or os.getenv("MOCKS_TICKETING_DB", DEFAULT_TICKETING_DB)
    portal = PortalStore(portal_path)
    if auto_seed and portal.count("vehicles") == 0:
        portal.close()
        portal = seed_portal(portal_path)  # first run without `make seed`
    tickets = TicketStore(ticketing_path)
    app = FastAPI(title="GaadiDesk mocks (Fleet Portal + ticketing)")
    app.state.portal, app.state.tickets = portal, tickets
    app.include_router(make_portal_router(portal))
    app.include_router(make_ticketing_router(tickets))

    @app.get("/health")
    def health():
        return {"ok": True}

    return app


_app: FastAPI | None = None


def __getattr__(name: str):  # lazy, so importing create_app in tests never touches the real databases
    global _app
    if name == "app":
        if _app is None:
            _app = create_app()
        return _app
    raise AttributeError(name)
