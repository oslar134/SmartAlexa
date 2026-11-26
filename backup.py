"""Consistent ZIP backups of the SQLite database and all attachments.

The snapshot is taken with SQLite's online backup API, so the server can keep
running while a backup is created.
"""

from __future__ import annotations

import os
import sqlite3
import uuid
import zipfile
from datetime import datetime

import config


def list_backups() -> list[dict]:
    if not config.BACKUP_DIR.is_dir():
        return []
    return [
        {
            "name": path.name,
            "size_bytes": path.stat().st_size,
            "created_at": datetime.fromtimestamp(path.stat().st_mtime).isoformat(
                timespec="seconds"
            ),
        }
        for path in sorted(config.BACKUP_DIR.glob("smartalexa-*.zip"), reverse=True)
    ]


def create_backup() -> Path:
    """Write a timestamped ZIP and keep only the newest `KEEP_BACKUPS` copies."""
    config.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = config.BACKUP_DIR / f"smartalexa-{stamp}.zip"
    temporary_zip = config.BACKUP_DIR / f".{target.name}.{uuid.uuid4().hex}.tmp"
    snapshot = config.BACKUP_DIR / f".snapshot-{uuid.uuid4().hex}.db"

    try:
        source = sqlite3.connect(config.DB_PATH)
        destination = sqlite3.connect(snapshot)
        try:
            # pages=-1 copies the whole database in one blocking step. Doing it
            # this way works on every Python version, unlike the context-manager
            # form which is only available in some releases.
            source.backup(destination)
        finally:
            destination.close()
            source.close()

        with zipfile.ZipFile(temporary_zip, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.write(snapshot, "smartalexa.db")
            if config.ATTACHMENTS_DIR.is_dir():
                for path in sorted(config.ATTACHMENTS_DIR.rglob("*")):
                    if path.is_file():
                        archive.write(
                            path,
                            f"attachments/{path.relative_to(config.ATTACHMENTS_DIR).as_posix()}",
                        )
        os.replace(temporary_zip, target)
    finally:
        snapshot.unlink(missing_ok=True)
        temporary_zip.unlink(missing_ok=True)

    backups = sorted(config.BACKUP_DIR.glob("smartalexa-*.zip"))
    for old in backups[:-max(1, config.KEEP_BACKUPS)]:
        old.unlink(missing_ok=True)
    return target


def main() -> None:
    print(f"Skapade backup: {create_backup().name}")


if __name__ == "__main__":
    main()
