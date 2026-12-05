import json

import scripts.redact_sample as r


def aadhaar_valid() -> str:
    base = "23456789012"  # compute the Verhoeff check digit so the number is valid
    for d in range(10):
        if r.verhoeff_ok(base + str(d)):
            return base + str(d)
    raise AssertionError


def test_masks_aadhaar_pan_phone_dl_bank():
    a = aadhaar_valid()
    text = f"Aadhaar {a[:4]} {a[4:8]} {a[8:]} PAN ABCDE1234F phone 9876543210 DL MH-12 20150012345 a/c 123456789012"
    out = r.mask(text)
    assert a[:8] not in out.replace(" ", "") and f"XXXX XXXX {a[-4:]}" in out
    assert "ABXXX1234X" in out
    assert "+91 98XXXXXX10" in out
    assert "9012" in out and "1234567890" not in out
    assert r.find_pii(out) == []


def test_keeps_plates_dp_ids_and_fake_personas():
    text = "MH01EW6115 DP20931 KA05MJ1234 from 919800000011"
    assert r.mask(text) == text and r.find_pii(text) == []


def test_invalid_aadhaar_like_number_is_left_alone():
    assert r.mask("order 2345 6789 0120") == "order 2345 6789 0120" or r.verhoeff_ok("234567890120")


def test_redact_file_fails_when_pii_left(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"messages": [{"text": "call 9876543210"}]}))
    assert r.redact_file(p, check_only=True)  # found
    assert r.redact_file(p) == []  # masked, nothing left
    assert "98XXXXXX10" in p.read_text()
