"""Deterministic seed: `python -m mocks.data.seed` writes mocks/portal.db and mocks/ticketing.db (random.Random(42))."""

from __future__ import annotations

import argparse
import random
from pathlib import Path

import yaml

from mocks.data.gen_drivers import gen_drivers
from mocks.data.gen_ops import gen_documents, gen_onboarding, gen_work_orders
from mocks.data.gen_vehicles import gen_vehicles
from mocks.portal.store import PortalStore
from mocks.ticketing.store import TicketStore

HERE = Path(__file__).resolve().parent
MOCKS = HERE.parent
DEFAULT_PORTAL_DB = str(MOCKS / "portal.db")
DEFAULT_TICKETING_DB = str(MOCKS / "ticketing.db")


def build_dataset(seed: int = 42) -> dict:
    """Pure and deterministic: the same seed always yields the same rows (each generator gets its own derived stream)."""
    v = gen_vehicles(random.Random(f"{seed}:vehicles"))
    d = gen_drivers(random.Random(f"{seed}:drivers"), v["vehicles"])
    return {
        "vehicles": v["vehicles"], "near_dup_pairs": v["near_dup_pairs"], "drivers": d["drivers"], "assignments": d["assignments"],
        "work_orders": gen_work_orders(random.Random(f"{seed}:work_orders"), v["vehicles"]),
        "onboarding": gen_onboarding(random.Random(f"{seed}:onboarding"), d["drivers"]),
        "documents": gen_documents(random.Random(f"{seed}:documents"), v["vehicles"], d["drivers"]),
        "error_codes": yaml.safe_load((HERE / "error_codes.yaml").read_text()),
    }


def seed_portal(path: str = DEFAULT_PORTAL_DB, seed: int = 42) -> PortalStore:
    store = PortalStore(path)
    store.load(build_dataset(seed))
    return store


def reset_ticketing(path: str = DEFAULT_TICKETING_DB) -> TicketStore:
    store = TicketStore(path)
    with store.tx():
        for t in ("tickets", "comments", "counters", "idempotency"):
            store.execute(f"DELETE FROM {t}")
    return store


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--portal-db", default=DEFAULT_PORTAL_DB)
    ap.add_argument("--ticketing-db", default=DEFAULT_TICKETING_DB)
    a = ap.parse_args()
    p = seed_portal(a.portal_db, a.seed)
    reset_ticketing(a.ticketing_db)
    print(f"portal: {a.portal_db}  " + "  ".join(f"{t}={p.count(t)}" for t in ("vehicles", "drivers", "assignments", "work_orders", "onboarding", "documents")))
    print(f"ticketing: {a.ticketing_db} (empty; first ticket per pod is <PREFIX>-0142)")


if __name__ == "__main__":
    main()
