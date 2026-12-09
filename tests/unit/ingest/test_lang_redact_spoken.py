from app.contracts.schemas import Lang
from app.ingest.lang import detect_language
from app.ingest.redact import contains_pii, find_pii, mask, verhoeff_valid
from app.ingest.spoken_numbers import normalise_spoken


def test_language_detection():
    assert detect_language("How do I download the monthly report") == Lang.en
    assert detect_language("gaadi assign nahi ho rahi, error aa raha hai") == Lang.hi_latn
    assert detect_language("पोर्टल पर गाड़ी दिख नहीं रही, कृपया देखें") == Lang.hi_deva
    assert detect_language("") == Lang.other


def _valid_aadhaar() -> str:
    for n in range(234512340000, 234512349999):
        if verhoeff_valid(str(n)):
            return str(n)
    raise AssertionError


def test_aadhaar_valid_verhoeff_masked():
    num = _valid_aadhaar()
    spaced = f"{num[:4]} {num[4:8]} {num[8:]}"
    out = mask(f"mera aadhaar {spaced} hai")
    assert spaced not in out and num not in out
    assert out.count("XXXX") >= 1 and spaced[-4:] in out


def test_aadhaar_with_keyword_masked_even_if_checksum_fails():
    assert "2345 1234 0000" not in mask("aadhaar number 2345 1234 0000")


def test_other_pii_masked_and_ids_survive():
    text = "PAN ABCDE1234F mobile 9876543210 A/c no 123456789012 IFSC HDFC0001234 plate MH01EW6115 DP20931"
    out = mask(text)
    for raw in ("ABCDE1234F", "9876543210", "123456789012", "HDFC0001234"):
        assert raw not in out
    assert "MH01EW6115" in out and "DP20931" in out
    kinds = {k for k, _ in find_pii(text)}
    assert {"pan", "mobile", "bank", "ifsc"} <= kinds


def test_our_generated_ids_are_not_phone_numbers():
    # Hold ids are 'act_' + 10 hex chars and media ids 'A-' + 10 hex chars (about 1 in 280 is all digits starting 6-9).
    # Masking them broke the id in records and exports; a real number next to them is still masked.
    text = "Ref act_9876543210: deactivate driver DP40218; media A-7012345678; call 9876501234"
    out = mask(text)
    assert "act_9876543210" in out and "A-7012345678" in out
    assert "9876501234" not in out
    assert find_pii("act_9876543210 A-7012345678") == []
    assert not contains_pii("Ref act_9876543210: approve maintenance invoice WO-311 Rs 18,500")


def test_no_pii_in_plain_message():
    assert not contains_pii("MH12QW4471 assign nahi ho rahi, ASN-409 aa raha hai, 3 baar resend kiya")


def test_spoken_plate_english_hinglish_devanagari():
    assert normalise_spoken("em ech zero one ee double-u six one one five") == "MH01EW6115"
    assert normalise_spoken("DL one C A B double two three four, assign page pe") == "DL1CAB2234, assign page pe"
    assert normalise_spoken("डी एल वन सी ए बी डबल टू थ्री फोर") == "DL1CAB2234"


def test_spoken_leaves_ordinary_text_alone():
    for t in ("How do I download the report", "teen baar resend kiya", "one moment please"):
        assert normalise_spoken(t) == t


def test_whisper_style_fragments_join_into_plates():
    # Live Whisper output for the D3 voice note: digits and letters separated by commas or hyphens.
    assert normalise_spoken("DL-1-CAB-22-3-4 Assign Page Pay") == "DL1CAB2234 Assign Page Pay"
    assert normalise_spoken("DL, 1, CAB, 22, 3, 4 Assign Page Pay.") == "DL1CAB2234 Assign Page Pay."
    assert normalise_spoken("UP 14 AB 1234 aur DL 1 C AB 2234") == "UP14AB1234 aur DL1CAB2234"


def test_fragment_joiner_ignores_non_plates():
    for t in ("DL 1 CAB hello world", "Please call me 1 2 3", "MH 12 hello 1234", "as one or two things"):
        assert normalise_spoken(t) == t
