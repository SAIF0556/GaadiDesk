"""Media purge job: files and derived text go after the retention period, masked text and decision record stay."""

from pathlib import Path

from app.maintenance import purge_expired_media
from app.settings import Settings

from .conftest import make_msg


def _setup(svc, adapter, clock, close=True):
    adapter.media["M1"] = (b"\x89PNGDATA", "image/png")
    (iid,) = svc.ingest([make_msg("w1", "Aadhaar 2345 6789 0123 plate MH01EW6115", media_id="M1", ts=clock())])
    (m,) = svc.messages(iid)
    m.media.derived_text, m.media.derived_by, m.media.derive_status = "OCR 2345 6789 0123", "ocr", "ok"
    svc.save_media(m.media)
    svc.db.execute("INSERT INTO decision_records (incident_id, record_json, created_at) VALUES (?,?,?)",
                   (iid, '{"decision": {"action": "x"}}', clock().isoformat()))
    if close:
        svc.close(iid)
    return iid, Path(m.media.local_path)


def test_nothing_purged_before_retention(svc, adapter, clock, settings):
    iid, path = _setup(svc, adapter, clock)
    clock.advance(29 * 86400)
    res = purge_expired_media(svc.db, settings, clock())
    assert res.assets == 0 and path.exists()
    assert svc.db.one("SELECT local_path FROM media_assets")["local_path"] == str(path)


def test_purged_after_retention_keeps_masked_text_and_decision(svc, adapter, clock, settings):
    iid, path = _setup(svc, adapter, clock)
    before = svc.db.one("SELECT text_masked FROM messages WHERE incident_id=?", (iid,))["text_masked"]
    clock.advance(31 * 86400)
    res = purge_expired_media(svc.db, settings, clock())
    assert (res.assets, res.files, res.bytes, res.errors) == (1, 1, 8, 0)
    assert not path.exists()
    a = svc.db.one("SELECT * FROM media_assets")
    assert a["local_path"] is None and a["derived_text"] is None and a["sha256"] and a["mime_type"] == "image/png"
    assert svc.db.one("SELECT text_masked FROM messages WHERE incident_id=?", (iid,))["text_masked"] == before
    assert svc.db.one("SELECT record_json FROM decision_records WHERE incident_id=?", (iid,))
    assert svc.db.one("SELECT payload_json FROM audit_log WHERE event='media_purged'")
    (m,) = svc.messages(iid)
    assert m.media.local_path is None


def test_idempotent_and_missing_file_still_clears_row(svc, adapter, clock, settings):
    iid, path = _setup(svc, adapter, clock)
    path.unlink()  # already gone from disk
    clock.advance(31 * 86400)
    assert purge_expired_media(svc.db, settings, clock()).assets == 1
    assert purge_expired_media(svc.db, settings, clock()).assets == 0


def test_retention_is_configurable(tmp_path, adapter, clock):
    from app.conversation import ConversationService
    from app.db import Database

    s = Settings(media_dir=str(tmp_path / "media"), media_retention_days=7, _env_file=None)
    svc = ConversationService(Database(str(tmp_path / "t.db")), adapter, s, clock=clock, send_retry_sleep=0)
    iid, path = _setup(svc, adapter, clock)
    clock.advance(6 * 86400)
    assert purge_expired_media(svc.db, s, clock()).assets == 0
    clock.advance(2 * 86400)
    assert purge_expired_media(svc.db, s, clock()).assets == 1 and not path.exists()


def test_active_incident_media_is_kept(svc, adapter, clock, settings):
    iid, path = _setup(svc, adapter, clock, close=False)  # still BUFFERING
    clock.advance(40 * 86400)
    assert purge_expired_media(svc.db, settings, clock()).assets == 0 and path.exists()


def test_files_outside_media_dir_are_not_deleted(svc, adapter, clock, settings, tmp_path):
    iid, path = _setup(svc, adapter, clock)
    outside = tmp_path / "elsewhere.png"
    outside.write_bytes(b"keep me")
    svc.db.execute("UPDATE media_assets SET local_path=?", (str(outside),))
    clock.advance(31 * 86400)
    res = purge_expired_media(svc.db, settings, clock())
    assert res.errors == 1 and res.assets == 0 and outside.exists()
