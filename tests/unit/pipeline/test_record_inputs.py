"""Fix 4: inputs[].derived_by is filled from the processed media asset (PDF text layer, OCR, ASR)."""

from __future__ import annotations

from app.contracts.schemas import MsgType
from tests.unit.pipeline.conftest import make_pdf, text_layer_only


def test_pdf_input_records_how_its_text_was_derived(make_world):
    w = make_world()
    text_layer_only(w)
    r = w.send_media("ravi", data=make_pdf("MH01EW6115 assign error ASN-423"), mime="application/pdf",
                     msg_type=MsgType.document, caption="ye dekho", filename="report.pdf")
    (inp,) = r["inputs"]
    assert inp["format"] == "pdf"
    row = w.db.one("SELECT derived_by FROM media_assets WHERE asset_id=?", ("A-test-1",))
    assert row["derived_by"], "the media row itself should carry derived_by"
    assert inp["derived_by"] == row["derived_by"], r["inputs"]
