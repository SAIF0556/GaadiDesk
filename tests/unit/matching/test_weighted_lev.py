import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from rapidfuzz.distance import Levenshtein

from app.matching.plate_regex import canonicalise, parse_plate
from app.matching.weighted_lev import slot_types, weighted_distance

LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ"
plates = st.builds(
    lambda s, r, ser, n: (s, r, ser, n),
    st.sampled_from(["MH", "KA", "DL", "TG", "UP", "HR", "GJ", "TN"]), st.integers(1, 99),
    st.text(LETTERS, min_size=1, max_size=3), st.integers(1, 9999))


@given(plates, st.sampled_from(["", " ", "-", " - "]), st.booleans())
@settings(max_examples=200)
def test_canonicalise_is_idempotent_and_canonical(p, sep, unpadded):
    state, rto, series, num = p
    raw = sep.join([state, str(rto) if unpadded else f"{rto:02d}", series, str(num) if unpadded else f"{num:04d}"]).lower()
    canon = canonicalise(raw)
    assert canon == f"{state}{rto:02d}{series}{num:04d}"
    assert canonicalise(canon) == canon
    parsed = parse_plate(canon)
    assert parsed and parsed["state"] == state and parsed["rto"] == rto and parsed["series"] == series and parsed["num"] == num


@given(plates)
def test_distance_to_self_is_zero(p):
    canon = f"{p[0]}{p[1]:02d}{p[2]}{p[3]:04d}"
    assert weighted_distance(canon, canon)[0] == 0.0


@given(plates, plates)
@settings(max_examples=150)
def test_plain_mode_is_levenshtein(a, b):
    ca, cb = (f"{p[0]}{p[1]:02d}{p[2]}{p[3]:04d}" for p in (a, b))
    assert weighted_distance(ca, cb, slot_aware=False)[0] == Levenshtein.distance(ca, cb)


@given(plates, plates)
@settings(max_examples=150)
def test_slot_aware_never_costs_more_than_plain(a, b):
    ca, cb = (f"{p[0]}{p[1]:02d}{p[2]}{p[3]:04d}" for p in (a, b))
    assert weighted_distance(ca, cb)[0] <= Levenshtein.distance(ca, cb) + 1e-9


@pytest.mark.parametrize("query,target,cost", [
    ("MH04GH88I2", "MH04GH8812", 0.3),       # I read for 1 in a digit slot
    ("MH04GH88I2", "MH04GH8817", 1.3),
    ("MH04GH8O12", "MH04GH8012", 0.3),       # O for 0
    ("MH04GH8812", "MH04GH8817", 1.0),       # same-type digit substitution
    ("MH04GH881", "MH04GH8812", 1.0),        # deletion
    ("MH04GH88123", "MH04GH8812", 1.0),      # insertion
    ("TS09EA1234", "TG09EA1234", 0.1),       # legacy state swap
    ("OR02AB4321", "OD02AB4321", 0.1),
    ("UA07CD1111", "UK07CD1111", 0.1),
    ("MN04GH8812", "MH04GH8812", 0.5),       # look-alike state pair
    ("KL05MJ1234", "KA05MJ1234", 0.5),
    ("MH04GH8812", "MH04GH8812", 0.0),
])
def test_known_costs(query, target, cost):
    assert weighted_distance(query, target)[0] == pytest.approx(cost)


def test_reasons_explain_the_edit():
    cost, reasons = weighted_distance("MH04GH88I2", "MH04GH8812")
    assert cost == pytest.approx(0.3) and any("I->1" in r and "0.3" in r for r in reasons)


def test_slot_types_for_standard_and_bh_plates():
    assert "".join(slot_types("MH04GH8812")) == "LLDDLLDDDD"
    assert "".join(slot_types("22BH1234AA")) == "DDLLDDDDLL"
