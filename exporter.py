"""Export all SmartAlexa data as portable JSON.

Attachments are referenced by their stored path; use --include-files to embed
the bytes as base64, which makes the export self-contained.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
from datetime import datetime
from pathlib import Path

import config
import storage
import uploads

TABLES = (
    "projects",
    "conversations",
    "cars",
    "systems",
    "notes",
    "messages",
    "nodes",
    "node_revisions",
    "attachments",
)


def export_data(path=None, include_files: bool = False) -> Path:
    target = Path(path or f"smartalexa-export-{datetime.now():%Y%m%d-%H%M%S}.json")
    payload = {
        "format": "smartalexa-export",
        "version": 1,
        "exported_at": datetime.now().isoformat(timespec="seconds"),
        "include_files": include_files,
    }
    with storage.connect() as conn:
        for table in TABLES:
            rows = conn.execute(f"SELECT * FROM {table} ORDER BY id").fetchall()
            payload[table] = [dict(row) for row in rows]

    if include_files:
        for attachment in payload["attachments"]:
            try:
                source = uploads.resolve_path(attachment["stored_path"])
            except ValueError:
                continue
            if source.is_file():
                attachment["data_base64"] = base64.b64encode(
                    source.read_bytes()
                ).decode("ascii")

    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    os.replace(temporary, target)
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description="Exportera SmartAlexa-data till JSON.")
    parser.add_argument("path", nargs="?", help="Målfil (valfritt)")
    parser.add_argument(
        "--include-files", action="store_true", help="Bädda in bilder/kvitton som base64"
    )
    args = parser.parse_args()
    target = export_data(args.path, include_files=args.include_files)
    print(f"Exporterat till {target}")


if __name__ == "__main__":
    main()
