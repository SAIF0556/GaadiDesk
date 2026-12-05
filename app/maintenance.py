"""Housekeeping jobs. Currently: purge stored media once its retention period is over (docs/privacy.md).

Deleting media removes the file and clears `media_assets.local_path` and `derived_text` (OCR/ASR output can contain
personal data that is not masked). The masked message text, the `messages` rows and the decision record are kept.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from app.db import Database, dumps
from app.settings import Settings

log = logging.getLogger("gaadidesk.maintenance")

ACTIVE_STATUSES = ("BUFFERING", "PROCESSING")  # the pipeline may still need the files of these incidents


@dataclass
class PurgeResult:
    assets: int = 0  # media_assets rows cleared
    files: int = 0  # files actually deleted
    bytes: int = 0
    errors: int = 0


def _parse(ts: str, tz: ZoneInfo) -> datetime | None:
    try:
        d = datetime.fromisoformat(ts)
    except (TypeError, ValueError):
        return None
    return d if d.tzinfo else d.replace(tzinfo=tz)


def purge_expired_media(db: Database, settings: Settings, now: datetime | None = None) -> PurgeResult:
    """Delete media whose `purge_after` has passed. Idempotent; a missing file still clears the row.

    Only files inside `settings.media_dir` are deleted. A file that cannot be deleted keeps its row for the next run.
    """
    tz = ZoneInfo(settings.tz)
    now = now or datetime.now(tz)
    root = Path(settings.media_dir).resolve()
    res = PurgeResult()
    rows = db.query(
        "SELECT a.asset_id, a.local_path, a.purge_after, m.incident_id, i.status AS inc_status"
        " FROM media_assets a LEFT JOIN messages m ON m.wamid = a.wamid LEFT JOIN incidents i ON i.incident_id = m.incident_id"
        " WHERE a.purge_after IS NOT NULL AND (a.local_path IS NOT NULL OR a.derived_text IS NOT NULL)")
    for r in rows:
        due = _parse(r["purge_after"], tz)
        if due is None or due > now or r["inc_status"] in ACTIVE_STATUSES:
            continue
        path = Path(r["local_path"]).resolve() if r["local_path"] else None
        if path is not None:
            if not path.is_relative_to(root):
                log.warning("not deleting %s: outside media_dir", path)
                res.errors += 1
                continue
            try:
                size = path.stat().st_size
                path.unlink()
                res.files, res.bytes = res.files + 1, res.bytes + size
            except FileNotFoundError:
                pass
            except OSError as exc:
                log.warning("could not delete %s: %s", path, exc)
                res.errors += 1
                continue
        db.execute("UPDATE media_assets SET local_path=NULL, derived_text=NULL WHERE asset_id=?", (r["asset_id"],))
        res.assets += 1
    if res.assets or res.errors:
        db.execute("INSERT INTO audit_log (ts, actor, event, ref_id, payload_json) VALUES (?,?,?,?,?)",
                   (now.isoformat(), "maintenance", "media_purged", "media_assets",
                    dumps({"assets": res.assets, "files": res.files, "bytes": res.bytes, "errors": res.errors})))
        log.info("media purge: %s", res)
    return res
