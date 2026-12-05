from app.channels.signature import sign, verify


def test_sign_verify_round_trip():
    body = '{"a":"नमस्ते"}'.encode()
    sig = sign("secret", body)
    assert sig.startswith("sha256=") and len(sig) == 7 + 64
    assert verify("secret", body, sig)


def test_verify_rejects_bad_inputs():
    body = b"{}"
    sig = sign("secret", body)
    assert not verify("other", body, sig)
    assert not verify("secret", body + b" ", sig)
    assert not verify("secret", body, None)
    assert not verify("secret", body, "")
    assert not verify("secret", body, sig.replace("sha256=", ""))
