"""Restore a SmartAlexa ZIP backup into a chosen database directory.

Use --dry-run to only validate the archive. This is intentionally separate
from the running server so a restore can be tested on the school computer
before anything is installed on the garage computer.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
import tempfile
import zipfile
from pathlib import Path

import config

DB_MEMBER = "smartalexa.db"
ATTACHMENT_PREFIX = "attachments/"


def restore_backup(
    archive: Path,
    target_db: Path | None = None,
    target_data: Path | None = None,
    dry_run: bool = False,
    force: bool = False,
) -> dict:
    archive = Path(archive)
    database = Path(target_db or config.DB_PATH)
    data_dir = Path(target_data or config.DATA_DIR)

    with zipfile.ZipFile(archive) as bundle:
        names = bundle.namelist()
        if DB_MEMBER not in names:
            raise ValueError("Backupen saknar smartalexa.db.")

        attachments = []
        for name in names:
            if name == DB_MEMBER:
                continue
            parts = Path(name).parts
            if (
                not name.startswith(ATTACHMENT_PREFIX)
                or name.endswith("/")
                or ".." in parts
                or Path(name).is_absolute()
            ):
                raise ValueError(f"Osäker sökväg i backupen: {name}")
            attachments.append(name)

        with tempfile.TemporaryDirectory(prefix="smartalexa-restore-") as temporary:
            staged_db = Path(temporary) / DB_MEMBER
            staged_db.write_bytes(bundle.read(DB_MEMBER))
            connection = sqlite3.connect(staged_db)
            try:
                check = connection.execute("PRAGMA integrity_check").fetchone()[0]
            finally:
                connection.close()
            if check != "ok":
                raise ValueError(f"Databasen i backupen är skadad: {check}")

            if dry_run:
                return {
                    "ok": True,
                    "dry_run": True,
                    "database": str(database),
                    "integrity": check,
                    "attachments": len(attachments),
                }

            if database.exists() and not force:
                raise ValueError("Databasen finns redan – använd --force för att skriva över.")

            database.parent.mkdir(parents=True, exist_ok=True)
            for suffix in ("-wal", "-shm"):
                Path(str(database) + suffix).unlink(missing_ok=True)
            temporary_db = database.with_name(f".{database.name}.restore.tmp")
            shutil.copy2(staged_db, temporary_db)
            os.replace(temporary_db, database)

            data_dir.mkdir(parents=True, exist_ok=True)
            for name in attachments:
                relative = name[len(ATTACHMENT_PREFIX):]
                target = (data_dir / relative).resolve()
                if not target.is_relative_to(data_dir.resolve()):
                    raise ValueError(f"Osäker bilagsökväg: {name}")
                target.parent.mkdir(parents=True, exist_ok=True)
                staged_file = target.with_suffix(target.suffix + ".tmp")
                staged_file.write_bytes(bundle.read(name))
                os.replace(staged_file, target)

            return {
                "ok": True,
                "dry_run": False,
                "database": str(database),
                "attachments": len(attachments),
                "integrity": check,
            }


def main() -> None:
    parser = argparse.ArgumentParser(description="Återställ en SmartAlexa-ZIP-backup.")
    parser.add_argument("archive", help="Sökväg till ZIP-filen")
    parser.add_argument("--target-db", help="Alternativ databassökväg")
    parser.add_argument("--target-data", help="Alternativ mapp för bilagor")
    parser.add_argument("--dry-run", action="store_true", help="Kontrollera bara")
    parser.add_argument("--force", action="store_true", help="Skriv över befintlig databas")
    args = parser.parse_args()

    result = restore_backup(
        Path(args.archive),
        Path(args.target_db) if args.target_db else None,
        Path(args.target_data) if args.target_data else None,
        dry_run=args.dry_run,
        force=args.force,
    )
    verb = "Kontrollerad" if result["dry_run"] else "Återställd"
    print(
        f"{verb} backup: {result['database']} "
        f"({result['attachments']} bilagor, integritet {result['integrity']})"
    )


if __name__ == "__main__":
    main()
