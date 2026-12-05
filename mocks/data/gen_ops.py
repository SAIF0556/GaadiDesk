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
# samples/fixed_entities.json. MH31DE9087: the x100 amount bug (4500 entered, 450000 shown) lives in invoice_amount vs estimate, like the
# random bug rows below. KA03MP4410: under_maintenance although every work order on it is closed (the stuck status).
FIXED_AMOUNT_BUG_WO = {"wo_id": "WO-312", "vehicle_reg": "MH31DE9087", "status": "open", "opened_at": "2026-11-30", "description": "Periodic service 10,000 km",
                       "estimate": 4500, "invoice_amount": 450000, "invoice_status": "pending_approval", "approved_by": None}
FIXED_CLOSED_WOS = [
    {"wo_id": "WO-313", "vehicle_reg": "KA03MP4410", "status": "closed", "opened_at": "2026-11-04", "description": "Brake pad replacement",
     "estimate": 6500, "invoice_amount": None, "invoice_status": None, "approved_by": None},
    {"wo_id": "WO-314", "vehicle_reg": "KA03MP4410", "status": "closed", "opened_at": "2026-11-18", "description": "Battery health check",
     "estimate": 3500, "invoice_amount": None, "invoice_status": None, "approved_by": None},
]
FIXED_OPEN_WOS = [FIXED_WO, FIXED_AMOUNT_BUG_WO]
FIXED_WO_IDS = {r["wo_id"] for r in FIXED_OPEN_WOS + FIXED_CLOSED_WOS}
# eval vehicles whose work orders are fully specified above (or that must have none): random rows never land on them
NO_RANDOM_WO = {"KA03MP4410", "MH31DE9087", "MH14TX5520", "MH20KL7712"}
# fixed_entities.json: DP10566 has a Driving licence uploaded two days before the demo date (2026-12-05), review still pending
KYC_PENDING_DRIVER, KYC_UPLOADED_AT = "DP10566", "2026-12-03"
FORCED_ONBOARDING = {"DP10452": ("created", 3), "DP10477": ("created", 4), "DP10566": ("kyc_review", 0)}


def _d(rng: random.Random, month: int) -> str:
    return f"2026-{month:02d}-{rng.randint(1, 28):02d}"


def gen_work_orders(rng: random.Random, vehicles: list[dict]) -> list[dict]:
    fixed_regs = {r["vehicle_reg"] for r in FIXED_OPEN_WOS + FIXED_CLOSED_WOS}
    maint = sorted(v["reg_canonical"] for v in vehicles if v["status"] == "under_maintenance" and v["reg_canonical"] not in fixed_regs)
    rng.shuffle(maint)
    all_regs = sorted(v["reg_canonical"] for v in vehicles if v["reg_canonical"] not in NO_RANDOM_WO)
    rows: list[dict] = [dict(r) for r in FIXED_OPEN_WOS + FIXED_CLOSED_WOS]
    ids = [f"WO-{n}" for n in range(301, 301 + N_WORK_ORDERS) if f"WO-{n}" not in FIXED_WO_IDS]
    n_random_open = N_OPEN - len(FIXED_OPEN_WOS)
    for i in range(n_random_open):  # open work orders sit on distinct vehicles (under maintenance, bar the fixed amount-bug one)
        rows.append({"wo_id": ids[i], "vehicle_reg": maint[i], "status": "open", "opened_at": _d(rng, 11), "description": rng.choice(DESCRIPTIONS),
                     "estimate": rng.randrange(3000, 30000, 500), "invoice_amount": None, "invoice_status": None, "approved_by": None})
    for i in range(n_random_open, len(ids)):
        rows.append({"wo_id": ids[i], "vehicle_reg": rng.choice(all_regs), "status": rng.choice(["approved", "closed", "closed"]),
                     "opened_at": _d(rng, rng.randint(7, 10)), "description": rng.choice(DESCRIPTIONS),
                     "estimate": rng.randrange(3000, 30000, 500), "invoice_amount": None, "invoice_status": None, "approved_by": None})
    # invoices (25): WO-311 + the fixed bug WO-312 + 13 more open ones pending approval; 10 closed/approved ones already approved
    open_rows = [r for r in rows if r["status"] == "open" and r["wo_id"] not in FIXED_WO_IDS]
    closed_rows = [r for r in rows if r["status"] != "open" and r["wo_id"] not in FIXED_WO_IDS]
    pending = open_rows[: N_INVOICES - len(FIXED_OPEN_WOS) - 10]
    for r in pending:
        r["invoice_amount"] = r["estimate"] + rng.choice([-500, 0, 500, 1000])
        r["invoice_status"] = "pending_approval"
    for r in closed_rows[:10]:
        r["invoice_amount"] = r["estimate"]
        r["invoice_status"] = "approved"
        r["approved_by"] = "ops_neha"
    for r in pending[: N_BUG - 1]:  # the x100 data-entry bug (3 rows in all, WO-312 is the third): Rs 18,500 typed as Rs 18,50,000
        r["invoice_amount"] = r["estimate"] * 100
    rows.sort(key=lambda r: r["wo_id"])
    return rows


def gen_onboarding(rng: random.Random, drivers: list[dict]) -> list[dict]:
    pending = sorted(d["dp_id"] for d in drivers if d["status"] == "pending")
    others = sorted(d["dp_id"] for d in drivers if d["status"] != "pending" and d["dp_id"] not in FORCED_ONBOARDING)
    rng.shuffle(others)
    forced = sorted(dp for dp in FORCED_ONBOARDING if dp not in pending)
    picks = pending + forced + others[: N_ONBOARDING - len(pending) - len(forced)]
    # 10 OTP-blocked rows (>= 3 attempts): the two forced demo drivers + 8 pending ones
    blocked = [dp for dp, (_, n) in FORCED_ONBOARDING.items() if n >= 3] + [d for d in pending if d not in FORCED_ONBOARDING][: N_OTP_BLOCKED - 2]
    status_of = {d["dp_id"]: d["status"] for d in drivers}
    rows = []
    for dp in sorted(picks):
        stage = rng.choice(STAGES) if status_of[dp] == "pending" else "activated"
        attempts = rng.choice([0, 0, 1, 2]) if stage != "activated" else 0
        if dp in FORCED_ONBOARDING:
            stage, attempts = FORCED_ONBOARDING[dp]
        elif dp in blocked:
            attempts, stage = rng.choice([3, 3, 4]), "otp_sent"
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
    for r in rows:  # generated above (stream untouched), then pin the KYC-pending demo driver
        if r["owner_type"] == "driver" and r["owner_id"] == KYC_PENDING_DRIVER:
            if r["doc_type"] == "Driving licence":
                r.update(status="pending", expiry_date="2029-03-17", uploaded_at=KYC_UPLOADED_AT)
            else:
                r["status"] = "valid"
    return rows
