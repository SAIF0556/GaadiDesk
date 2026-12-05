"""Deterministic synthetic drivers (900, 30% with a Devanagari name) and vehicle<->driver assignments (700 active + 300 historical)."""

from __future__ import annotations

import random

FIRST = {
    "Ramesh": "रमेश", "Suresh": "सुरेश", "Mahesh": "महेश", "Rajesh": "राजेश", "Dinesh": "दिनेश", "Ganesh": "गणेश", "Santosh": "संतोष",
    "Prakash": "प्रकाश", "Anil": "अनिल", "Sunil": "सुनील", "Vijay": "विजय", "Ajay": "अजय", "Sanjay": "संजय", "Manoj": "मनोज",
    "Deepak": "दीपक", "Rahul": "राहुल", "Rohit": "रोहित", "Amit": "अमित", "Sachin": "सचिन", "Nitin": "नितिन", "Vikas": "विकास",
    "Pramod": "प्रमोद", "Ashok": "अशोक", "Mukesh": "मुकेश", "Naresh": "नरेश", "Yogesh": "योगेश", "Kiran": "किरण", "Arun": "अरुण",
    "Bharat": "भरत", "Harish": "हरीश", "Mohan": "मोहन", "Sandeep": "संदीप", "Pankaj": "पंकज", "Rakesh": "राकेश", "Imran": "इमरान",
    "Irfan": "इरफान", "Salman": "सलमान", "Faizan": "फैजान", "Arjun": "अर्जुन", "Karthik": "कार्तिक",
}
LAST = {
    "Patil": "पाटिल", "Kamble": "कांबले", "Yadav": "यादव", "Sharma": "शर्मा", "Verma": "वर्मा", "Singh": "सिंह", "Kumar": "कुमार",
    "Jadhav": "जाधव", "Pawar": "पवार", "Shinde": "शिंदे", "More": "मोरे", "Gupta": "गुप्ता", "Mishra": "मिश्रा", "Khan": "खान",
    "Shaikh": "शेख", "Reddy": "रेड्डी", "Naidu": "नायडू", "Gowda": "गौड़ा", "Chauhan": "चौहान", "Thakur": "ठाकुर", "Rathod": "राठौड़",
    "Solanki": "सोलंकी", "Mane": "माने", "Gaikwad": "गायकवाड", "Tiwari": "तिवारी",
}
DRIVER_HUBS = ["Pune", "Mumbai", "Bengaluru", "Delhi", "Hyderabad", "Lucknow", "Gurugram", "Ahmedabad", "Chennai"]

# fixed demo drivers (spec 10.2). dp_id -> (name, name_deva, hub, status, inactive_since)
FIXED_DRIVERS = {
    "DP20931": ("Ramesh Patil", "रमेश पाटिल", "Pune", "inactive", "2026-11-30"),
    "DP10452": ("Imran Shaikh", None, "Mumbai", "pending", None),
    "DP30117": ("Anil Jadhav", None, "Mumbai", "active", None),
    "DP40218": ("Suresh Kamble", "सुरेश कांबले", "Pune", "active", None),
    "DP50612": ("Irfan Khan", None, "Delhi", "inactive", "2026-11-18"),
    "DP31244": ("Suresh Patil", None, "Pune", "active", None),  # named in the D1 screenshot
    "DP10477": ("Vijay Solanki", None, "Mumbai", "active", None),  # onboarding stuck at "created", 4 OTP attempts (ONB-429)
    "DP10566": ("Kiran Tiwari", "किरण तिवारी", "Pune", "active", None),  # KYC pending: DL uploaded 2 days ago (see gen_documents)
    # inactive drivers that still hold an active assignment (the stale-mapping vehicles in PINNED)
    "DP20944": ("Mahesh Gaikwad", None, "Pune", "inactive", "2026-11-24"),
    "DP51307": ("Vikas Rathod", None, "Delhi", "inactive", "2026-11-21"),
    "DP22810": ("Pramod Shinde", "प्रमोद शिंदे", "Pune", "inactive", "2026-11-26"),
    "DP23375": ("Nitin Mane", None, "Pune", "inactive", "2026-11-19"),
    "DP24096": ("Sachin Pawar", None, "Pune", "inactive", "2026-11-22"),
    "DP25861": ("Yogesh Thakur", None, "Mumbai", "inactive", "2026-11-27"),
    "DP26642": ("Harish Chauhan", None, "Pune", "inactive", "2026-11-25"),
}
# vehicles that must stay unassigned for the demo, and the pinned assignments
UNASSIGNED = {"MH04GH8812", "MH04GH8817", "KA05MJ1234", "22BH1234AA", "TG09EA1234", "OD02AB4321", "UK07CD1111",
              "MH14TX5520", "MH20KL7712", "MH31DE9087"}  # the last three: "plain" eval vehicles, kept free of incidental mappings
PINNED = {"MH01EW6115": "DP20931", "DL01CAB2234": "DP50612", "MH02AB7781": "DP30117",
          # stale mappings (inactive driver, active assignment) required by samples/fixed_entities.json
          "MH01EW6175": "DP20944", "DL03CAB1234": "DP51307", "MH12RS4408": "DP22810", "MH43PQ2290": "DP23375",
          "MH29BV8120": "DP24096", "MH47ZA5532": "DP25861", "MH15NV6605": "DP26642"}
N_DRIVERS, N_ACTIVE, N_HISTORICAL, N_STALE = 900, 700, 300, 12


def _date(rng: random.Random, lo: tuple[int, int], hi: tuple[int, int]) -> str:
    m = rng.randint(lo[0], hi[0])
    return f"2026-{m:02d}-{rng.randint(1, 28):02d}"


def gen_drivers(rng: random.Random, vehicles: list[dict], total: int = N_DRIVERS) -> dict:
    # exact status mix: 760 active, 90 inactive, 50 pending (fixed drivers count towards it)
    n_inactive, n_pending = 90, 50
    fixed = [f[3] for f in FIXED_DRIVERS.values()]
    statuses = (["inactive"] * (n_inactive - fixed.count("inactive")) + ["pending"] * (n_pending - fixed.count("pending"))
                + ["active"] * (total - n_inactive - n_pending - fixed.count("active")))
    rng.shuffle(statuses)
    fixed_ids = set(FIXED_DRIVERS)
    ids: list[str] = []
    seen = set(fixed_ids)
    while len(ids) < total - len(fixed_ids):
        n = rng.randint(10000, 99999)
        d = f"DP{n}"
        if d not in seen:
            seen.add(d)
            ids.append(d)

    drivers: list[dict] = []

    def phone() -> str:
        return "XXXXXX" + "".join(rng.choice("0123456789") for _ in range(4))

    for dp, (name, deva, hub, status, since) in FIXED_DRIVERS.items():
        drivers.append({"dp_id": dp, "name": name, "name_deva": deva, "phone_masked": phone(), "hub": hub, "status": status,
                        "inactive_since": since, "created_at": _date(rng, (5, 8), (9, 9))})
    firsts, lasts = list(FIRST), list(LAST)
    for dp, status in zip(ids, statuses):
        f, l = rng.choice(firsts), rng.choice(lasts)
        deva = f"{FIRST[f]} {LAST[l]}" if rng.random() < 0.30 else None
        drivers.append({"dp_id": dp, "name": f"{f} {l}", "name_deva": deva, "phone_masked": phone(), "hub": rng.choice(DRIVER_HUBS),
                        "status": status, "inactive_since": _date(rng, (9, 11), (11, 11)) if status == "inactive" else None,
                        "created_at": _date(rng, (3, 8), (9, 9))})
    drivers.sort(key=lambda d: d["dp_id"])
    by_id = {d["dp_id"]: d for d in drivers}

    # ---- assignments: 700 active (12 stale: the driver is inactive) + 300 ended
    avail_vehicles = sorted(v["reg_canonical"] for v in vehicles if v["status"] == "active" and v["reg_canonical"] not in UNASSIGNED
                            and v["reg_canonical"] not in PINNED)
    rng.shuffle(avail_vehicles)
    active_drivers = sorted(d["dp_id"] for d in drivers if d["status"] == "active" and d["dp_id"] not in set(PINNED.values()))
    inactive_drivers = sorted(d["dp_id"] for d in drivers if d["status"] == "inactive" and d["dp_id"] not in set(PINNED.values()))
    rng.shuffle(active_drivers)
    rng.shuffle(inactive_drivers)

    assignments: list[dict] = []
    for reg, dp in sorted(PINNED.items()):
        assignments.append({"vehicle_reg": reg, "dp_id": dp, "active": 1, "started_at": _date(rng, (9, 10), (10, 11)), "ended_at": None})
    n_stale_random = N_STALE - sum(1 for dp in PINNED.values() if by_id[dp]["status"] == "inactive")
    n_normal = N_ACTIVE - len(PINNED) - n_stale_random
    vi = 0
    for dp in inactive_drivers[:n_stale_random]:
        assignments.append({"vehicle_reg": avail_vehicles[vi], "dp_id": dp, "active": 1, "started_at": _date(rng, (8, 10), (10, 10)),
                            "ended_at": None})
        vi += 1
    for dp in active_drivers[:n_normal]:
        assignments.append({"vehicle_reg": avail_vehicles[vi], "dp_id": dp, "active": 1, "started_at": _date(rng, (8, 10), (11, 11)),
                            "ended_at": None})
        vi += 1
    pairs = {(a["vehicle_reg"], a["dp_id"]) for a in assignments}
    all_regs = sorted(v["reg_canonical"] for v in vehicles)
    all_dps = sorted(by_id)
    n_hist = 0
    while n_hist < N_HISTORICAL:
        reg, dp = rng.choice(all_regs), rng.choice(all_dps)
        if (reg, dp) in pairs:
            continue
        pairs.add((reg, dp))
        start = _date(rng, (2, 6), (6, 7))
        assignments.append({"vehicle_reg": reg, "dp_id": dp, "active": 0, "started_at": start, "ended_at": _date(rng, (8, 8), (11, 11))})
        n_hist += 1
    assignments.sort(key=lambda a: (a["vehicle_reg"], a["active"] ^ 1, a["dp_id"]))
    return {"drivers": drivers, "assignments": assignments}
