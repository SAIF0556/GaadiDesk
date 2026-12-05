"""Fleet Portal client. Reads are cheap and parallel; writes carry an Idempotency-Key and are only called after human approval."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import httpx

from app.contracts.schemas import ErrorCodeRec, VehicleRec

READ_TIMEOUT = 2.0
WRITE_TIMEOUT = 10.0


class PortalError(Exception):
    """A non-2xx answer from the portal. `code` is the portal's own code (e.g. ASN-409) when it sent one."""

    def __init__(self, status: int, code: str | None, message: str, detail: dict | None = None):
        super().__init__(f"portal {status} {code or ''} {message}".strip())
        self.status, self.code, self.message, self.detail = status, code, message, detail or {}


def _raise(resp: httpx.Response) -> None:
    if resp.is_success:
        return
    try:
        d = resp.json().get("detail")
    except ValueError:  # body was not JSON
        d = None
    d = d if isinstance(d, dict) else {"message": str(d or resp.text[:200])}
    raise PortalError(resp.status_code, d.get("code"), d.get("message", ""), d)


class PortalClient:
    def __init__(self, base_url: str | None = None, client: httpx.Client | None = None):
        if base_url is None:
            from app.settings import get_settings

            base_url = get_settings().portal_base_url
        self.base_url = base_url.rstrip("/")
        self._http = client or httpx.Client(timeout=READ_TIMEOUT)
        self._own = client is None  # an injected client (tests) keeps its own timeouts

    # ------------------------------------------------------------------ plumbing
    def _t(self, seconds: float) -> dict:
        return {"timeout": seconds} if self._own else {}

    def _get(self, path: str, **params):
        clean = {k: v for k, v in params.items() if v is not None}
        r = self._http.get(f"{self.base_url}{path}", params=clean, **self._t(READ_TIMEOUT))
        if r.status_code == 404:
            return None
        _raise(r)
        return r.json()

    def _post(self, path: str, key: str, json: dict | None = None) -> dict:
        r = self._http.post(f"{self.base_url}{path}", json=json or {}, headers={"Idempotency-Key": key}, **self._t(WRITE_TIMEOUT))
        _raise(r)
        return r.json()

    # ------------------------------------------------------------------ reads
    def catalogue(self) -> list[VehicleRec]:
        return [VehicleRec(**row) for row in self._get("/vehicles/catalogue") or []]

    def vehicle(self, reg: str) -> dict | None:
        return self._get(f"/vehicles/{reg}")

    def search_vehicles(self, q: str, limit: int = 10) -> list[dict]:
        return self._get("/vehicles", q=q, limit=limit) or []

    def driver(self, dp_id: str) -> dict | None:
        return self._get(f"/drivers/{dp_id}")

    def drivers(self, name: str | None = None, hub: str | None = None) -> list[dict]:
        return self._get("/drivers", name=name, hub=hub, limit=1000) or []

    def assignments(self, vehicle: str | None = None, driver: str | None = None, active: bool = True) -> list[dict]:
        return self._get("/assignments", vehicle=vehicle, driver=driver, active=str(active).lower()) or []

    def work_orders(self, vehicle: str | None = None, status: str | None = None) -> list[dict]:
        return self._get("/work-orders", vehicle=vehicle, status=status) or []

    def onboarding(self, dp_id: str) -> dict | None:
        return self._get(f"/onboarding/{dp_id}")

    def documents(self, vehicle: str | None = None, driver: str | None = None) -> list[dict]:
        return self._get("/documents", vehicle=vehicle, driver=driver) or []

    def error_codes(self) -> list[ErrorCodeRec]:
        return [ErrorCodeRec(**row) for row in self._get("/error-codes") or []]

    def error_code(self, code: str) -> ErrorCodeRec | None:
        row = self._get(f"/error-codes/{code}")
        return ErrorCodeRec(**row) if row else None

    def audit(self) -> list[dict]:
        return self._get("/audit") or []

    # ------------------------------------------------------------------ writes (approval only)
    def assign(self, vehicle: str, dp_id: str, idempotency_key: str) -> dict:
        return self._post("/assignments", idempotency_key, {"vehicle": vehicle, "dp_id": dp_id})

    def approve_work_order(self, wo_id: str, idempotency_key: str) -> dict:
        return self._post(f"/work-orders/{wo_id}/approve", idempotency_key)

    def deactivate_driver(self, dp_id: str, idempotency_key: str) -> dict:
        return self._post(f"/drivers/{dp_id}/deactivate", idempotency_key)

    def deactivate_vehicle(self, reg: str, idempotency_key: str) -> dict:
        return self._post(f"/vehicles/{reg}/deactivate", idempotency_key)

    # ------------------------------------------------------------------ snapshot
    def snapshot(self, vehicle: str | None = None, dp_id: str | None = None) -> dict:
        """Everything the rules look at for one vehicle and/or driver, fetched in parallel (2 s each).
        `{"available": False}` if the portal cannot be reached, so the agent can still triage without it."""
        jobs: dict[str, tuple] = {}
        if vehicle:
            jobs.update(vehicle=(self.vehicle, vehicle), assignment=(self.assignments, vehicle, None, True),
                        work_orders=(self.work_orders, vehicle, "open"), vehicle_documents=(self.documents, vehicle, None))
        if dp_id:
            jobs.update(driver=(self.driver, dp_id), onboarding=(self.onboarding, dp_id), driver_documents=(self.documents, None, dp_id))
        if not jobs:
            return {"available": True, "vehicle": None, "driver": None}
        try:
            with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
                futures = {name: pool.submit(fn, *args) for name, (fn, *args) in jobs.items()}
                got = {name: f.result() for name, f in futures.items()}
        except (httpx.HTTPError, PortalError, OSError):
            return {"available": False}
        assignment = (got.get("assignment") or [None])[0]
        driver = got.get("driver")
        return {
            "available": True,
            "fetched_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "vehicle": got.get("vehicle"),
            "active_assignment": assignment,
            "assigned_driver_status": assignment.get("driver_status") if assignment else None,
            "open_work_orders": got.get("work_orders") or [],
            "vehicle_documents": got.get("vehicle_documents") or [],
            "driver": driver,
            "onboarding": got.get("onboarding"),
            "driver_documents": got.get("driver_documents") or [],
        }
