import collections
import random

from app.matching.plate_regex import parse_plate
from app.matching.weighted_lev import weighted_distance
from mocks.data.gen_vehicles import DEMO_GUARDS
from mocks.data.seed import build_dataset


def test_seed_is_deterministic():
    assert build_dataset() == build_dataset()
    assert build_dataset(1)["vehicles"] != build_dataset(2)["vehicles"]


def test_sizes_match_the_spec(dataset):
    assert len(dataset["vehicles"]) == 1200 and len(dataset["drivers"]) == 900
    assert len(dataset["work_orders"]) == 150 and len(dataset["onboarding"]) == 200 and len(dataset["error_codes"]) == 18
    assert len(dataset["near_dup_pairs"]) == 40
    assert len(dataset["documents"]) == 3 * 1200 + 2 * 900


def test_plates_are_valid_unique_and_mixed(dataset):
    regs = [v["reg_canonical"] for v in dataset["vehicles"]]
    assert len(set(regs)) == 1200 and all(parse_plate(r) for r in regs)
    kinds = collections.Counter(v["kind"] for v in dataset["vehicles"])
    assert kinds["bh"] >= 60 and kinds["temp"] >= 12
    assert {v["status"] for v in dataset["vehicles"]} == {"active", "inactive", "under_maintenance", "pending_approval"}
    delhi = [v for v in dataset["vehicles"] if v["state"] == "DL" and v["kind"] == "std"]
    assert delhi and all(v["series"][0] in "CTY" for v in delhi)


def test_demo_vehicles_and_absences(dataset):
    by = {v["reg_canonical"]: v for v in dataset["vehicles"]}
    for reg in ["MH01EW6115", "MH01EW6175", "MH04GH8812", "MH04GH8817", "MH12QW4471", "KA05MJ1234", "DL01CAB2234", "22BH1234AA", "MH02AB7781",
                "TG09EA1234"]:
        assert reg in by
    assert "KA05MJ9999" not in by and "TS09EA1234" not in by
    assert by["MH12QW4471"]["status"] == "under_maintenance"
    assert [r for r in by if r.endswith("6115")] == ["MH01EW6115"]


def test_demo_guards_hold(dataset):
    for query, exempt, floor in DEMO_GUARDS:
        for v in dataset["vehicles"]:
            if v["reg_canonical"] not in exempt:
                assert weighted_distance(query, v["reg_canonical"])[0] >= floor - 1e-9, (query, v["reg_canonical"])


def test_assignments_are_consistent(dataset):
    active = [a for a in dataset["assignments"] if a["active"]]
    assert len(active) == 700 and len(dataset["assignments"]) == 1000
    assert len({a["vehicle_reg"] for a in active}) == 700 and len({a["dp_id"] for a in active}) == 700
    drivers = {d["dp_id"]: d for d in dataset["drivers"]}
    vehicles = {v["reg_canonical"]: v for v in dataset["vehicles"]}
    stale = [a for a in active if drivers[a["dp_id"]]["status"] != "active"]
    assert len(stale) == 12
    assert all(vehicles[a["vehicle_reg"]]["status"] == "active" for a in active)
    pinned = {a["vehicle_reg"]: a["dp_id"] for a in active}
    assert pinned["MH01EW6115"] == "DP20931" and drivers["DP20931"]["inactive_since"] == "2026-11-30"
    assert pinned["MH02AB7781"] == "DP30117" and "DL01CAB2234" in {a["vehicle_reg"] for a in stale}


def test_drivers_mix(dataset):
    deva = sum(1 for d in dataset["drivers"] if d["name_deva"])
    assert 0.25 <= deva / 900 <= 0.36
    assert len({d["dp_id"] for d in dataset["drivers"]}) == 900
    assert all(d["phone_masked"].startswith("XXXXXX") for d in dataset["drivers"])
    assert sum(1 for d in dataset["drivers"] if d["name"].startswith("Suresh")) >= 3  # an ambiguous "Suresh bhai" is possible


def test_work_orders_onboarding_documents(dataset):
    wos = dataset["work_orders"]
    assert sum(w["status"] == "open" for w in wos) == 40 and sum(bool(w["invoice_amount"]) for w in wos) == 25
    wo = next(w for w in wos if w["wo_id"] == "WO-311")
    assert (wo["vehicle_reg"], wo["status"], wo["invoice_amount"]) == ("MH12QW4471", "open", 18500)
    assert sum(1 for w in wos if w["invoice_amount"] and w["invoice_amount"] >= w["estimate"] * 50) == 3  # the x100 bug
    assert len({w["vehicle_reg"] for w in wos if w["status"] == "open"}) == 40
    onb = {o["dp_id"]: o for o in dataset["onboarding"]}
    assert sum(o["otp_attempts_24h"] >= 3 for o in onb.values()) == 10
    assert (onb["DP10452"]["stage"], onb["DP10452"]["otp_attempts_24h"]) == ("created", 3)
    docs = collections.Counter((d["owner_type"], d["owner_id"]) for d in dataset["documents"])
    assert set(docs.values()) == {2, 3}


def test_generators_do_not_touch_global_random_state(dataset):
    random.seed(5)
    before = random.random()
    random.seed(5)
    build_dataset()
    assert random.random() == before
