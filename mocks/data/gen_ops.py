"""Deterministic work orders (150), onboarding rows (200) and documents (3 per vehicle, 2 per driver)."""

from __future__ import annotations

import random

DESCRIPTIONS = ["Brake pad replacement", "Battery health check", "Tyre rotation and alignment", "AC compressor service", "Suspension repair",
                "Periodic service 10,000 km", "Charging port inspection", "Clutch plate replacement", "Wiper and lights fix", "Body dent repair"]
DOC_TYPES_VEHICLE = ["RC", "Insurance", "Fitness"]
DOC_TYPES_DRIVER = ["Driving licence", "Aadhaar"]
STAGES = ["created", "otp_sent", "docs_pending", "kyc_review"]
N_WORK_ORDERS, N_OPEN, N_INVOICES, N_BUG, N_ONBOARDING, N_OTP_BLOCKED = 150, 40, 25, 3, 200, 10
FIXED_WO = {"wo_id": "WO-311", "vehicle_reg": "MH12QW4471", "status": "open", "opened_at": "2026-11-27", "description": "Battery pack replacement",
            "estimate": 18000, "invoice_amount": 18500, "invoice_status": "pending_approval", "approved_by": None}


def _d(rng: random.Random, month: int) -> str:
    return f"2026-{month:02d}-{rng.randint(1, 28):02d}"


def gen_work_orders(rng: random.Random, vehicles: list[dict]) -> list[dict]:
    maint = sorted(v["reg_canonical"] for v in vehicles if v["status"] == "under_maintenance" and v["reg_canonical"] != FIXED_WO["vehicle_reg"])
    rng.shuffle(maint)
    all_regs = sorted(v["reg_canonical"] for v in vehicles)
    rows: list[dict] = [dict(FIXED_WO)]
    ids = [f"WO-{n}" for n in range(301, 301 + N_WORK_ORDERS) if f"WO-{n}" != FIXED_WO["wo_id"]]
    for i in range(N_OPEN - 1):  # open work orders sit on distinct under-maintenance vehicles
        rows.append({"wo_id": ids[i], "vehicle_reg": maint[i], "status": "open", "opened_at": _d(rng, 11), "description": rng.choice(DESCRIPTIONS),
                     "estimate": rng.randrange(3000, 30000, 500), "invoice_amount": None, "invoice_status": None, "approved_by": None})
    for i in range(N_OPEN - 1, N_WORK_ORDERS - 1):
        rows.append({"wo_id": ids[i], "vehicle_reg": rng.choice(all_regs), "status": rng.choice(["approved", "closed", "closed"]),
                     "opened_at": _d(rng, rng.randint(7, 10)), "description": rng.choice(DESCRIPTIONS),
                     "estimate": rng.randrange(3000, 30000, 500), "invoice_amount": None, "invoice_status": None, "approved_by": None})
    # invoices: WO-311 + 14 more open ones pending approval; 10 closed/approved ones already approved
    open_rows = [r for r in rows if r["status"] == "open" and r["wo_id"] != FIXED_WO["wo_id"]]
    closed_rows = [r for r in rows if r["status"] != "open"]
    pending = open_rows[: N_INVOICES - 1 - 10]
    for r in pending:
        r["invoice_amount"] = r["estimate"] + rng.choice([-500, 0, 500, 1000])
        r["invoice_status"] = "pending_approval"
    for r in closed_rows[:10]:
        r["invoice_amount"] = r["estimate"]
        r["invoice_status"] = "approved"
        r["approved_by"] = "ops_neha"
    for r in pending[:N_BUG]:  # the x100 data-entry bug: Rs 18,500 typed as Rs 18,50,000
        r["invoice_amount"] = r["estimate"] * 100
    rows.sort(key=lambda r: r["wo_id"])
    return rows


def gen_onboarding(rng: random.Random, drivers: list[dict]) -> list[dict]:
    pending = sorted(d["dp_id"] for d in drivers if d["status"] == "pending")
    others = sorted(d["dp_id"] for d in drivers if d["status"] != "pending")
    rng.shuffle(others)
    picks = pending + others[: N_ONBOARDING - len(pending)]
    blocked = ["DP10452"] + [d for d in pending if d != "DP10452"][: N_OTP_BLOCKED - 1]
    status_of = {d["dp_id"]: d["status"] for d in drivers}
    rows = []
    for dp in sorted(picks):
        stage = rng.choice(STAGES) if status_of[dp] == "pending" else "activated"
        attempts = rng.choice([0, 0, 1, 2]) if stage != "activated" else 0
        if dp in blocked:
            attempts, stage = (3, "created") if dp == "DP10452" else (rng.choice([3, 3, 4]), "otp_sent")
        rows.append({"dp_id": dp, "stage": stage, "otp_attempts_24h": attempts,
                     "last_otp_at": f"2026-12-0{rng.randint(1, 5)}" if attempts else None, "updated_at": _d(rng, 11)})
    return rows


def gen_documents(rng: random.Random, vehicles: list[dict], drivers: list[dict]) -> list[dict]:
    rows: list[dict] = []

    def status() -> str:
        return rng.choices(["valid", "expired", "pending", "rejected"], [85, 8, 5, 2])[0]

    def add(owner_type: str, owner_id: str, doc_type: str) -> None:
        st = status()
        expiry = None if doc_type == "Aadhaar" else (f"2026-{rng.randint(1, 10):02d}-{rng.randint(1, 28):02d}" if st == "expired"
                                                      else f"{rng.choice([2027, 2028, 2029])}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}")
        rows.append({"owner_type": owner_type, "owner_id": owner_id, "doc_type": doc_type, "status": st, "expiry_date": expiry,
                     "uploaded_at": _d(rng, rng.randint(6, 11))})

    for v in sorted(vehicles, key=lambda x: x["reg_canonical"]):
        for t in DOC_TYPES_VEHICLE:
            add("vehicle", v["reg_canonical"], t)
    for d in sorted(drivers, key=lambda x: x["dp_id"]):
        for t in DOC_TYPES_DRIVER:
            add("driver", d["dp_id"], t)
    return rows
