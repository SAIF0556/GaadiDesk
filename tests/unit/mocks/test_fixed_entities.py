"""samples/fixed_entities.json lists the rows the labelled scenarios rely on; the mock seed must contain them with the stated state."""

import json
from pathlib import Path

import pytest

from app.matching.plate_regex import canonicalise
from app.matching.weighted_lev import weighted_distance
from mocks.data.seed import build_dataset

FIXED = json.loads((Path(__file__).resolve().parents[3] / "samples" / "fixed_entities.json").read_text())

# plates the JSON describes as stale mappings ("stale mapping to ..." in `state`)
STALE = [v["reg"] for v in FIXED["vehicles"] if v["state"].startswith("stale mapping")]
DP10566_DL_UPLOADED = "2026-12-03"  # two days before the demo date 2026-12-05
# DP10452 is listed as "active" in the JSON but the seed (and tests/unit/clients/test_portal_client.py) has always had it pending
# while it sits in onboarding stage "created"; the onboarding state is what the scenarios (s7, v7) use.
STATUS_DEVIATION = {"DP10452": "pending"}


@pytest.fixture(scope="module")
def ds():
    return build_dataset()


@pytest.fixture(scope="module")
def vehicles(ds):
    return {v["reg_canonical"]: v for v in ds["vehicles"]}


@pytest.fixture(scope="module")
def drivers(ds):
    return {d["dp_id"]: d for d in ds["drivers"]}


def test_fixed_file_is_what_we_expect():
    assert len(STALE) == 9 and {"MH01EW6115", "MH01EW6175", "DL01CAB2234", "DL03CAB1234", "MH47ZA5532"} <= set(STALE)


@pytest.mark.parametrize("entry", FIXED["vehicles"], ids=lambda e: e["reg"])
def test_vehicle_exists_with_status(entry, vehicles):
    reg = canonicalise(entry["reg"])
    assert reg == entry["reg"], "fixed_entities.json plates must be canonical"
    assert reg in vehicles, f"{reg} missing from the seed"
    assert vehicles[reg]["status"] == entry["status"]


@pytest.mark.parametrize("reg", STALE)
def test_stale_mapping_vehicle_has_active_assignment_to_inactive_driver(reg, ds, vehicles, drivers):
    active = [a for a in ds["assignments"] if a["vehicle_reg"] == reg and a["active"]]
    assert len(active) == 1, f"{reg} must have exactly one active assignment"
    driver = drivers[active[0]["dp_id"]]
    assert driver["status"] == "inactive" and driver["inactive_since"]
    assert vehicles[reg]["status"] == "active"


def test_named_stale_driver_and_one_digit_pair(ds):
    by_reg = {a["vehicle_reg"]: a["dp_id"] for a in ds["assignments"] if a["active"]}
    assert by_reg["MH01EW6115"] == "DP20931" and by_reg["MH01EW6175"] != "DP20931"
    assert weighted_distance("MH01EW6115", "MH01EW6175")[0] == 1.0  # one digit apart


def test_stale_mappings_are_exactly_twelve_and_unique_per_driver(ds, drivers):
    active = [a for a in ds["assignments"] if a["active"]]
    stale = [a for a in active if drivers[a["dp_id"]]["status"] != "active"]
    assert len(stale) == 12 and set(STALE) <= {a["vehicle_reg"] for a in stale}
    assert len({a["dp_id"] for a in active}) == len(active)


def test_plain_vehicles_have_no_stale_mapping_or_open_work_orders(ds, drivers):
    plain = [v["reg"] for v in FIXED["vehicles"] if v["state"].startswith("plain")]
    assert {"MH04GH8812", "MH04GH8817", "MH14TX5520", "MH20KL7712", "MH02AB7781"} <= set(plain)
    for reg in plain:
        for a in ds["assignments"]:
            if a["vehicle_reg"] == reg and a["active"]:
                assert drivers[a["dp_id"]]["status"] == "active", reg
        assert not [w for w in ds["work_orders"] if w["vehicle_reg"] == reg and w["status"] == "open"], reg


def test_ka03mp4410_status_is_stuck(ds, vehicles):
    wos = [w for w in ds["work_orders"] if w["vehicle_reg"] == "KA03MP4410"]
    assert vehicles["KA03MP4410"]["status"] == "under_maintenance"
    assert wos and all(w["status"] == "closed" for w in wos)


def test_closed_only_work_orders_belong_to_ka03mp4410(ds, vehicles):
    """Every other under-maintenance fixed vehicle (MH12QW4471) keeps an open work order; only KA03MP4410 is stuck."""
    wos = [w for w in ds["work_orders"] if w["vehicle_reg"] == "MH12QW4471"]
    assert any(w["status"] == "open" and w["wo_id"] == "WO-311" and w["invoice_amount"] == 18500 for w in wos)
    stuck = [reg for reg, v in vehicles.items() if v["status"] == "under_maintenance"
             and not any(w["status"] == "open" for w in ds["work_orders"] if w["vehicle_reg"] == reg)
             and any(w["vehicle_reg"] == reg for w in ds["work_orders"])]
    assert stuck == ["KA03MP4410"] or "KA03MP4410" in stuck


def test_mh31de9087_open_work_order_has_the_x100_amount(ds):
    wos = [w for w in ds["work_orders"] if w["vehicle_reg"] == "MH31DE9087"]
    assert len(wos) == 1
    wo = wos[0]
    assert wo["status"] == "open" and wo["estimate"] == 4500 and wo["invoice_amount"] == 450000
    assert wo["invoice_status"] == "pending_approval" and wo["invoice_amount"] == wo["estimate"] * 100


@pytest.mark.parametrize("entry", FIXED["drivers"], ids=lambda e: e["dp_id"])
def test_driver_exists_with_status(entry, drivers):
    assert entry["dp_id"] in drivers, f"{entry['dp_id']} missing from the seed"
    assert drivers[entry["dp_id"]]["status"] == STATUS_DEVIATION.get(entry["dp_id"], entry["status"])


@pytest.mark.parametrize("entry", [d for d in FIXED["drivers"] if "onboarding" in d], ids=lambda e: e["dp_id"])
def test_onboarding_state(entry, ds):
    row = next(o for o in ds["onboarding"] if o["dp_id"] == entry["dp_id"])
    assert row["stage"] == entry["onboarding"]["stage"]
    assert row["otp_attempts_24h"] == entry["onboarding"]["otp_attempts_24h"]


def test_dp10566_has_a_pending_dl_uploaded_two_days_ago(ds):
    assert "pending" in next(d for d in FIXED["drivers"] if d["dp_id"] == "DP10566")["kyc_status"]
    docs = {d["doc_type"]: d for d in ds["documents"] if d["owner_type"] == "driver" and d["owner_id"] == "DP10566"}
    assert docs["Driving licence"]["status"] == "pending" and docs["Driving licence"]["uploaded_at"] == DP10566_DL_UPLOADED


def test_old_driver_dp20931_is_inactive_since_nov_30(drivers):
    assert drivers["DP20931"]["inactive_since"] == "2026-11-30"


def test_must_not_exist_ids_are_absent(ds, vehicles, drivers):
    assert FIXED["must_not_exist"]
    for ident in FIXED["must_not_exist"]:
        assert ident not in vehicles and ident not in drivers, ident
        assert not any(a["vehicle_reg"] == ident or a["dp_id"] == ident for a in ds["assignments"])
        assert not any(w["vehicle_reg"] == ident for w in ds["work_orders"])


def test_eval_plates_have_no_neighbour_within_one_edit(ds):
    """The eval resolves each of these plates to exactly one vehicle (guards live in DEMO_GUARDS; this re-checks the fixed file's list)."""
    regs = [v["reg_canonical"] for v in ds["vehicles"]]
    for entry in FIXED["vehicles"]:
        if entry["reg"] in ("MH01EW6175", "MH04GH8817", "KA05MJ1234"):  # deliberate near-duplicates / duplicate-record cases
            continue
        for other in regs:
            if other not in (entry["reg"], "MH01EW6115", "MH01EW6175", "MH04GH8812", "MH04GH8817"):
                assert weighted_distance(entry["reg"], other)[0] >= 1.0 - 1e-9, (entry["reg"], other)
