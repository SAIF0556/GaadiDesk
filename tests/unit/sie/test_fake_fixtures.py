import json

import pytest

from app.sie.fake import FakeSIE, FixtureMissing, fixture_path, media_key


def test_media_extract_needs_fixture(tmp_path):
    s = FakeSIE(fixtures_dir=tmp_path)
    with pytest.raises(FixtureMissing):
        s.extract("lightonai/LightOnOCR-3-4B", {"images": [b"\x89PNG"]}, step="t", trace_id="i")


def test_fixture_roundtrip_and_keying(tmp_path):
    item = {"images": [b"abc"]}
    p = fixture_path(tmp_path, "extract", "lightonai/LightOnOCR-3-4B", media_key(item))
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps({"entities": [{"label": "markdown", "text": "hi"}]}))
    out = FakeSIE(fixtures_dir=tmp_path).extract("lightonai/LightOnOCR-3-4B", item, step="t", trace_id="i")
    assert out["entities"][0]["text"] == "hi"


def test_generate_echo_and_guard_safe(tmp_path):
    s = FakeSIE(fixtures_dir=tmp_path)
    assert s.generate("tencent/Hy-MT2-1.8B", "translate\nhello", step="t", trace_id="i")["text"] == "hello"
    assert s.guard_verdict("anything", trace_id="i")[0] == "Safe"


def test_ledger_counts(tmp_path):
    s = FakeSIE(fixtures_dir=tmp_path)
    s.score("m", {"text": "a b"}, [{"id": "1", "text": "a"}, {"id": "2", "text": "z"}], step="t", trace_id="i")
    assert s.snapshot()["m"]["calls"] == 1
    scores = s.score("m", {"text": "a b"}, [{"id": "1", "text": "a"}, {"id": "2", "text": "z"}], step="t", trace_id="i")["scores"]
    assert scores[0]["score"] > scores[1]["score"] or scores[0]["rank"] == 0
