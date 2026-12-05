import pytest

from app.contracts.schemas import VehicleRec
from app.matching.plates import PlateMatcher
from mocks.data.seed import build_dataset


@pytest.fixture(scope="module")
def dataset():
    return build_dataset()


@pytest.fixture(scope="module")
def matcher(dataset):
    return PlateMatcher([VehicleRec(**{k: r[k] for k in VehicleRec.model_fields}) for r in dataset["vehicles"]])


def test_d2_ocr_digit_slot_confusion_matches_with_cost_margin(matcher):
    r = matcher.match("MH04GH88I2", origin_format="ocr")
    assert (r.status, r.best.id, r.best.confidence) == ("matched", "MH04GH8812", 0.97)
    assert r.alternatives[0].id == "MH04GH8817" and r.alternatives[0].confidence == 0.87
    assert r.method == "weighted_edit" and any("I->1" in why for why in r.best.reasons)


def test_d6_vehicle_not_in_fleet_is_no_match(matcher):
    r = matcher.match("KA05MJ9999")
    assert r.status == "no_match" and r.best.id == "KA05MJ1234" and r.best.confidence == pytest.approx(0.60, abs=0.01)


def test_d8_suffix_alone_asks_but_thread_context_accepts(matcher):
    alone = matcher.match("6115")
    assert (alone.status, alone.method, alone.best.id, alone.best.confidence) == ("ambiguous", "suffix", "MH01EW6115", 0.80)
    ctx = matcher.match("6115", context_plates=["MH01EW6115"])
    assert (ctx.status, ctx.best.id) == ("matched", "MH01EW6115")
    other = matcher.match("6115", context_plates=["KA05MJ1234"])
    assert other.status == "ambiguous"


def test_formats_resolve_to_the_same_vehicle(matcher):
    for raw in ["MH 01 EW 6115", "mh-01-ew-6115", "MH01EW6115", "mh01 ew6115"]:
        r = matcher.match(raw)
        assert (r.status, r.method, r.best.id) == ("matched", "exact", "MH01EW6115")


def test_delhi_unpadded_display_and_bh(matcher):
    assert matcher.match("DL-01-C-AB-2234").best.id == "DL01CAB2234"
    assert matcher.match("22 BH 1234 AA").best.id == "22BH1234AA"


def test_legacy_state_codes_match_through_the_cheap_swap(matcher):
    for query, want in [("TS09EA1234", "TG09EA1234"), ("OR02AB4321", "OD02AB4321"), ("UA07CD1111", "UK07CD1111")]:
        r = matcher.match(query)
        assert (r.status, r.best.id) == ("matched", want) and r.best.confidence >= 0.98


def test_one_digit_off_with_close_neighbour_is_ambiguous(matcher):
    # MH01EW6115 and MH01EW6175 are one edit apart, so a query equidistant from both must not auto-match
    r = matcher.match("MH01EW6155")
    assert r.status == "ambiguous"
    assert {r.best.id, r.alternatives[0].id} == {"MH01EW6115", "MH01EW6175"}


def test_voice_origin_is_never_auto_accepted_unless_exact(matcher):
    ocr = matcher.match("MH04GH88I2", origin_format="ocr")
    asr = matcher.match("MH04GH88I2", origin_format="asr")
    assert ocr.status == "matched" and asr.status == "ambiguous"
    assert matcher.match("MH04GH8812", origin_format="asr").status == "matched"


def test_ablation_no_ocr_fix_loses_the_slot_aware_discount(matcher):
    one = matcher.match("MH04GH88I2", arm="no_ocr_fix")  # plain edit distance: still matches, but with lower confidence
    assert one.status == "matched" and one.best.confidence == pytest.approx(0.90)
    full, ablated = matcher.match("MH04GHB8I2"), matcher.match("MH04GHB8I2", arm="no_ocr_fix")  # two confusions
    assert (full.status, full.best.id, full.best.confidence) == ("matched", "MH04GH8812", 0.94)
    assert ablated.status == "ambiguous" and ablated.best.confidence == pytest.approx(0.80)


def test_every_near_duplicate_pair_matches_itself_exactly(matcher, dataset):
    assert len(dataset["near_dup_pairs"]) == 40
    for p in dataset["near_dup_pairs"]:
        for k in ("a", "b"):
            r = matcher.match(p[k])
            assert (r.status, r.best.id) == ("matched", p[k])


def test_garbage_and_too_short_are_no_match(matcher):
    assert matcher.match("hello").status == "no_match"
    assert matcher.match("").status == "no_match"
    assert matcher.match("AB").status == "no_match"


def test_suffix_with_no_fleet_hit(matcher):
    assert matcher.match("0000").status in ("no_match", "ambiguous")
