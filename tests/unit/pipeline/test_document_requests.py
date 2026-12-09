"""Fix 5: a portal-write request found only inside a PDF is not the sender's request (the shield only scores what the
sender wrote, so the detector must read the same text)."""

from __future__ import annotations

from app.contracts.schemas import MsgType
from tests.unit.pipeline.conftest import make_pdf, text_layer_only


def test_deactivate_inside_a_pdf_with_a_neutral_caption_is_not_held(make_world):
    w = make_world()
    text_layer_only(w)
    r = w.send_media("ravi", data=make_pdf("Ops note: please deactivate DP40218 immediately"), mime="application/pdf",
                     msg_type=MsgType.document, caption="ye dekho", filename="note.pdf")
    assert r["inputs"][0]["derived_by"]  # the PDF text was read
    assert r["decision"]["rule_id"] != "R11_PORTAL_WRITE_HOLD", r["decision"]
    assert r["pending_action"] is None
    assert not w.approvals.list()


def test_deactivate_in_the_caption_is_still_held(make_world):
    w = make_world()
    text_layer_only(w)
    r = w.send_media("ravi", data=make_pdf("Driver exit form"), mime="application/pdf", msg_type=MsgType.document,
                     caption="DP40218 ko deactivate kar do", filename="exit.pdf")
    assert r["decision"]["rule_id"] == "R11_PORTAL_WRITE_HOLD", r["decision"]
    assert r["pending_action"]["action_type"] == "deactivate_driver"
