"""Mock Fleet Portal HTTP API (spec 8.2). Reads are open; writes need an Idempotency-Key and are audited exactly once."""

from __future__ import annotations

import json
from datetime import date

from fastapi import APIRouter, Header, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.matching.plate_regex import canonicalise
from mocks.portal.store import PortalStore

VEHICLE_FIELDS = "reg_canonical, reg_display, state, rto, series, num, status"


class AssignBody(BaseModel):
    vehicle: str
    dp_id: str


class ActionBody(BaseModel):
    actor: str = "agent"


def _err(status: int, code: str, message: str, **extra) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message, **extra})


def make_portal_router(store: PortalStore) -> APIRouter:
    r = APIRouter(prefix="/portal", tags=["portal"])
    chaos = {"down": False}

    def _up() -> None:
        if chaos["down"]:
            raise _err(503, "PORTAL_DOWN", "Fleet Portal is unavailable (chaos toggle)")

    def _vehicle_or_404(reg: str) -> dict:
        row = store.one("SELECT * FROM vehicles WHERE reg_canonical=?", (canonicalise(reg),))
        if row is None:
            raise _err(404, "VEHICLE_NOT_FOUND", f"no vehicle {reg}")
        return row

    def _driver_or_404(dp: str) -> dict:
        row = store.one("SELECT * FROM drivers WHERE dp_id=?", (dp.upper().replace(" ", "").replace("-", ""),))
        if row is None:
            raise _err(404, "DRIVER_NOT_FOUND", f"no driver {dp}")
        return row

    def _write(key: str | None, path: str, fn):
        """Run a write once per Idempotency-Key: replays return the stored response without a second audit row."""
        if not key:
            raise _err(400, "IDEMPOTENCY_KEY_REQUIRED", "writes need an Idempotency-Key header")
        with store.tx():
            seen = store.replay(key, path)
            if seen:
                return JSONResponse(seen[1], status_code=seen[0], headers={"Idempotent-Replay": "true"})
            try:
                body = fn()
            except HTTPException as e:  # failures are remembered too, so a retry gets the same answer
                store.remember(key, path, e.status_code, {"detail": e.detail})
                return JSONResponse({"detail": e.detail}, status_code=e.status_code)
            store.remember(key, path, 200, body)
            return JSONResponse(body, status_code=200)

    # ------------------------------------------------------------------ reads
    @r.get("/health")
    def health():
        return {"ok": not chaos["down"], "vehicles": store.count("vehicles"), "drivers": store.count("drivers")}

    @r.post("/_chaos")
    def set_chaos(body: dict):
        chaos["down"] = bool(body.get("down"))
        return {"down": chaos["down"]}

    @r.get("/vehicles/catalogue")  # must stay above /vehicles/{reg}
    def catalogue():
        _up()
        return store.query(f"SELECT {VEHICLE_FIELDS} FROM vehicles ORDER BY reg_canonical")

    @r.get("/vehicles")
    def search_vehicles(q: str = Query(""), limit: int = Query(10, ge=1, le=100)):
        _up()
        canon = canonicalise(q) if q else ""
        if not canon:
            return []
        rows = store.query("SELECT * FROM vehicles WHERE reg_canonical LIKE ? ORDER BY reg_canonical LIMIT ?", (f"%{canon}%", limit))
        return rows

    @r.get("/vehicles/{reg}")
    def vehicle(reg: str):
        _up()
        return _vehicle_or_404(reg)

    @r.get("/drivers")
    def drivers(name: str | None = None, hub: str | None = None, status: str | None = None, limit: int = Query(200, ge=1, le=1000)):
        _up()
        sql, args = "SELECT * FROM drivers WHERE 1=1", []
        if name:
            sql += " AND (name LIKE ? OR name_deva LIKE ?)"
            args += [f"%{name}%", f"%{name}%"]
        if hub:
            sql += " AND lower(hub)=lower(?)"
            args.append(hub)
        if status:
            sql += " AND status=?"
            args.append(status)
        return store.query(sql + " ORDER BY dp_id LIMIT ?", (*args, limit))

    @r.get("/drivers/{dp_id}")
    def driver(dp_id: str):
        _up()
        return _driver_or_404(dp_id)

    @r.get("/assignments")
    def assignments(vehicle: str | None = None, driver: str | None = None, active: bool | None = True):
        _up()
        sql, args = ("SELECT a.*, d.name AS driver_name, d.status AS driver_status, d.inactive_since FROM assignments a "
                     "LEFT JOIN drivers d ON d.dp_id=a.dp_id WHERE 1=1"), []
        if vehicle:
            sql += " AND a.vehicle_reg=?"
            args.append(canonicalise(vehicle))
        if driver:
            sql += " AND a.dp_id=?"
            args.append(driver.upper())
        if active is not None:
            sql += " AND a.active=?"
            args.append(1 if active else 0)
        return store.query(sql + " ORDER BY a.active DESC, a.started_at DESC, a.id DESC", args)

    @r.get("/work-orders")
    @r.get("/work_orders")
    def work_orders(vehicle: str | None = None, status: str | None = None):
        _up()
        sql, args = "SELECT * FROM work_orders WHERE 1=1", []
        if vehicle:
            sql += " AND vehicle_reg=?"
            args.append(canonicalise(vehicle))
        if status:
            sql += " AND status=?"
            args.append(status)
        return store.query(sql + " ORDER BY wo_id", args)

    @r.get("/onboarding/{dp_id}")
    def onboarding(dp_id: str):
        _up()
        row = store.one("SELECT * FROM onboarding WHERE dp_id=?", (dp_id.upper(),))
        if row is None:
            raise _err(404, "ONBOARDING_NOT_FOUND", f"no onboarding record for {dp_id}")
        return row

    @r.get("/documents")
    def documents(vehicle: str | None = None, driver: str | None = None):
        _up()
        if vehicle:
            return store.query("SELECT * FROM documents WHERE owner_type='vehicle' AND owner_id=? ORDER BY id", (canonicalise(vehicle),))
        if driver:
            return store.query("SELECT * FROM documents WHERE owner_type='driver' AND owner_id=? ORDER BY id", (driver.upper(),))
        return []

    @r.get("/error-codes")
    def error_codes():
        _up()
        return store.query("SELECT * FROM error_codes ORDER BY code")

    @r.get("/error-codes/{code}")
    def error_code(code: str):
        _up()
        row = store.one("SELECT * FROM error_codes WHERE code=?", (code.upper(),))
        if row is None:
            raise _err(404, "ERROR_CODE_NOT_FOUND", f"unknown code {code}")
        return row

    @r.get("/audit")
    def audit(limit: int = Query(200, ge=1, le=1000)):
        rows = store.query("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,))
        for row in rows:
            row["payload"] = json.loads(row["payload"] or "{}")
        return rows

    # ------------------------------------------------------------------ writes (approval-gated upstream)
    @r.post("/assignments")
    def assign(body: AssignBody, idempotency_key: str | None = Header(default=None)):
        _up()

        def run():
            v, d = _vehicle_or_404(body.vehicle), _driver_or_404(body.dp_id)
            if v["status"] == "under_maintenance":
                raise _err(409, "ASN-423", "Vehicle under maintenance")
            if v["status"] != "active":
                raise _err(409, "ASN-422", f"Vehicle is {v['status']}")
            if d["status"] != "active":
                raise _err(409, "ASN-410", f"Driver is {d['status']}")
            cur = store.one("SELECT * FROM assignments WHERE vehicle_reg=? AND active=1", (v["reg_canonical"],))
            if cur:
                raise _err(409, "ASN-409", "Vehicle already mapped", mapped_to=cur["dp_id"])
            store.execute("INSERT INTO assignments(vehicle_reg, dp_id, active, started_at, ended_at) VALUES(?,?,1,?,NULL)",
                          (v["reg_canonical"], d["dp_id"], date.today().isoformat()))
            out = {"ok": True, "vehicle": v["reg_canonical"], "dp_id": d["dp_id"], "action": "assign"}
            store.audit("agent", "assign", v["reg_canonical"], out, idempotency_key)
            return out

        return _write(idempotency_key, "/portal/assignments", run)

    @r.post("/work-orders/{wo_id}/approve")
    def approve(wo_id: str, body: ActionBody | None = None, idempotency_key: str | None = Header(default=None)):
        _up()

        def run():
            wo = store.one("SELECT * FROM work_orders WHERE wo_id=?", (wo_id.upper(),))
            if wo is None:
                raise _err(404, "WO_NOT_FOUND", f"no work order {wo_id}")
            if not wo["invoice_amount"]:
                raise _err(409, "MNT-404", "work order has no invoice")
            if wo["invoice_status"] == "approved":
                raise _err(409, "MNT-409", "invoice already approved")
            actor = (body.actor if body else None) or "agent"
            store.execute("UPDATE work_orders SET invoice_status='approved', approved_by=? WHERE wo_id=?", (actor, wo["wo_id"]))
            out = {"ok": True, "wo_id": wo["wo_id"], "invoice_amount": wo["invoice_amount"], "action": "approve_work_order"}
            store.audit(actor, "approve_work_order", wo["wo_id"], out, idempotency_key)
            return out

        return _write(idempotency_key, f"/portal/work-orders/{wo_id.upper()}/approve", run)

    @r.post("/drivers/{dp_id}/deactivate")
    def deactivate_driver(dp_id: str, idempotency_key: str | None = Header(default=None)):
        _up()

        def run():
            d = _driver_or_404(dp_id)
            if d["status"] == "inactive":
                raise _err(409, "DRV-410", "driver already inactive")
            store.execute("UPDATE drivers SET status='inactive', inactive_since=? WHERE dp_id=?", (date.today().isoformat(), d["dp_id"]))
            out = {"ok": True, "dp_id": d["dp_id"], "action": "deactivate_driver"}
            store.audit("agent", "deactivate_driver", d["dp_id"], out, idempotency_key)
            return out

        return _write(idempotency_key, f"/portal/drivers/{dp_id.upper()}/deactivate", run)

    @r.post("/vehicles/{reg}/deactivate")
    def deactivate_vehicle(reg: str, idempotency_key: str | None = Header(default=None)):
        _up()

        def run():
            v = _vehicle_or_404(reg)
            if v["status"] == "inactive":
                raise _err(409, "VEH-410", "vehicle already inactive")
            store.execute("UPDATE vehicles SET status='inactive' WHERE reg_canonical=?", (v["reg_canonical"],))
            store.execute("UPDATE assignments SET active=0, ended_at=? WHERE vehicle_reg=? AND active=1",
                          (date.today().isoformat(), v["reg_canonical"]))
            out = {"ok": True, "vehicle": v["reg_canonical"], "action": "deactivate_vehicle"}
            store.audit("agent", "deactivate_vehicle", v["reg_canonical"], out, idempotency_key)
            return out

        return _write(idempotency_key, f"/portal/vehicles/{canonicalise(reg)}/deactivate", run)

    return r
