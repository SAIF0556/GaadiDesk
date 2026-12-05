import pytest

from app.matching.drivers import canonical_dp, match_driver_id, match_driver_name
from app.sie.fake import FakeSIE

KNOWN = {"DP20931": {"name": "Ramesh Patil"}, "DP20932": {"name": "Anil Jadhav"}, "DP30117": {"name": "Anil Jadhav"}}


@pytest.mark.parametrize("raw,want", [("DP20931", "DP20931"), ("dp 20931", "DP20931"), ("DP-20931", "DP20931"), ("D20931", "DP20931"),
                                      ("20931", "DP20931"), ("hello", None), ("", None)])
def test_canonical_dp(raw, want):
    assert canonical_dp(raw) == want


def test_driver_id_exact_and_formats():
    for raw in ["DP20931", "dp-20931", "DP 20931"]:
        r = match_driver_id(raw, KNOWN)
        assert (r.status, r.best.id, r.best.confidence) == ("matched", "DP20931", 1.0)


def test_driver_id_one_digit_off_asks_and_far_is_no_match():
    r = match_driver_id("DP20933", KNOWN)
    assert r.status == "ambiguous" and r.best.id in {"DP20931", "DP20932"}
    assert match_driver_id("DP99999", KNOWN).status == "no_match"
    assert match_driver_id("not an id", KNOWN).status == "no_match"


CANDS = [
    {"dp_id": "DP1", "name": "Ramesh Patil", "name_deva": "रमेश पाटिल", "hub": "Pune"},
    {"dp_id": "DP2", "name": "Ramesh Yadav", "name_deva": None, "hub": "Mumbai"},
    {"dp_id": "DP3", "name": "Suresh Kamble", "name_deva": "सुरेश कांबले", "hub": "Pune"},
    {"dp_id": "DP4", "name": "Suresh Kumar", "name_deva": None, "hub": "Delhi"},
]


def name(q, hub=None, cands=CANDS):
    return match_driver_name(FakeSIE(), q, cands, hub=hub, trace_id="t")


def test_whole_name_unique_is_accepted_outright():
    r = name("Ramesh Patil")
    assert (r.status, r.method, r.best.id) == ("matched", "exact", "DP1")


def test_devanagari_alias_matches():
    r = name("सुरेश कांबले")
    assert (r.status, r.best.id) == ("matched", "DP3")


def test_first_name_only_is_ambiguous_not_a_guess():
    r = name("Ramesh bhai")
    assert r.status == "ambiguous" and r.best.id in {"DP1", "DP2"}


def test_nothing_shared_is_no_match():
    r = name("Zzzz Qqqq")
    assert r.status == "no_match"


def test_duplicate_full_names_are_never_exact():
    twin = CANDS + [{"dp_id": "DP5", "name": "Ramesh Patil", "name_deva": None, "hub": "Pune"}]
    r = name("Ramesh Patil", cands=twin)
    assert r.method != "exact" or r.status != "matched"


def test_empty_inputs():
    assert name("").status == "no_match"
    assert match_driver_name(FakeSIE(), "Ramesh", [], hub=None, trace_id="t").status == "no_match"


def test_sie_does_the_work_for_non_exact_names_and_not_for_exact_ones():
    sie = FakeSIE()
    match_driver_name(sie, "Ramesh bhai", CANDS, hub=None, trace_id="t")
    assert {c.step for c in sie.calls} == {"sie.encode", "sie.score"}
    quiet = FakeSIE()
    match_driver_name(quiet, "Ramesh Patil", CANDS, hub=None, trace_id="t")
    assert quiet.calls == []


def test_hub_disagreement_downgrades_a_confident_match_to_ask():
    cands = [{"dp_id": "DP1", "name": "Ramesh Patil", "name_deva": None, "hub": "Pune"},
             {"dp_id": "DP2", "name": "Mahesh Verma", "name_deva": None, "hub": "Pune"}]
    r = match_driver_name(FakeSIE(), "Ramesh Patil ji", cands, hub="Mumbai", trace_id="t")
    assert r.status == "ambiguous" and any("hub differs" in why for why in r.best.reasons)
