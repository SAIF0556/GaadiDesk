from pathlib import Path

import pytest
import yaml

from app.contracts.schemas import ErrorCodeRec
from app.matching.error_codes import ErrorCodeMatcher
from app.sie.fake import FakeSIE

CATALOGUE = [ErrorCodeRec(**row) for row in yaml.safe_load((Path(__file__).resolve().parents[3] / "mocks/data/error_codes.yaml").read_text())]


@pytest.fixture
def matcher():
    return ErrorCodeMatcher(CATALOGUE)


def test_catalogue_has_the_spec_codes():
    assert len(CATALOGUE) == 18 and {"ASN-409", "ASN-423", "ONB-429", "MNT-422"} <= {c.code for c in CATALOGUE}


def test_exact_code_in_text(matcher):
    out = matcher.match(FakeSIE(), "Assign karte time ASN-409 aa raha hai", trace_id="t")
    assert [(r["code"], r["source"], r["score"]) for r in out] == [("ASN-409", "exact", 1.0)]
    assert out[0]["sop"] == "SOP-ASN-02" and out[0]["module"] == "assignment"


def test_unknown_exact_code_falls_through(matcher):
    assert matcher.match(FakeSIE(), "ZZZ-999", trace_id="t") == []


def test_semantic_title_match_uses_sie(matcher):
    out = matcher.match(FakeSIE(), "vehicle already mapped", trace_id="t")
    assert out and out[0]["code"] == "ASN-409" and out[0]["source"] == "semantic"


def test_no_rerank_arm_uses_dense_only(matcher):
    out = matcher.match(FakeSIE(), "vehicle already mapped", trace_id="t", arm="no_rerank")
    assert out and out[0]["code"] == "ASN-409"


def test_junk_abstains(matcher):
    assert matcher.match(FakeSIE(), "qwerty asdf zxcv", trace_id="t") == []
    assert matcher.match(FakeSIE(), "ok", trace_id="t") == []
    assert ErrorCodeMatcher([]).match(FakeSIE(), "vehicle already mapped", trace_id="t") == []
