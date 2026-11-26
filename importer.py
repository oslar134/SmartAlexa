"""Import a SmartAlexa JSON export into a (normally empty) database.

The module is called importer.py because "import" is a Python keyword.
Run: python importer.py export.json --dry-run
"""

from __future__ import annotations

import argparse
import base64
import json
import os
from pathlib import Path

import config
import storage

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


def import_data(path: Path, dry_run: bool = False, force: bool = False) -> dict:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if payload.get("format") != "smartalexa-export" or payload.get("version") != 1:
        raise ValueError("Ogiltigt eller för gammalt exportformat.")

    counts = {table: len(payload.get(table) or []) for table in TABLES}
    files = [item for item in payload.get("attachments", []) if item.get("data_base64")]

    with storage.connect() as conn:
        if not dry_run:
            existing = conn.execute("SELECT 1 FROM projects LIMIT 1").fetchone()
            if existing and not force:
                raise ValueError(
                    "Databasen innehåller redan projekt – använd --force eller en tom databas."
                )
            if existing:
                conn.execute("DELETE FROM projects")

            columns = {
                table: {
                    row[1]
                    for row in conn.execute(f"PRAGMA table_info({table})")
                }
                for table in TABLES
            }
            for table in TABLES:
                for row in payload.get(table) or []:
                    usable = {key: value for key, value in row.items() if key in columns[table]}
                    if table == "messages":
                        # committed_node_id points at nodes, inserted later.
                        usable["committed_node_id"] = None
                    names = ",".join(usable)
                    marks = ",".join("?" for _ in usable)
                    conn.execute(
                        f"INSERT INTO {table}({names}) VALUES ({marks})",
                        list(usable.values()),
                    )

            for row in payload.get("messages") or []:
                if row.get("committed_node_id"):
                    conn.execute(
                        "UPDATE messages SET committed_node_id = ? WHERE id = ?",
                        (row["committed_node_id"], row["id"]),
                    )

            for table in TABLES:
                rows = payload.get(table) or []
                if rows and "id" in rows[0]:
                    highest = max(int(row["id"]) for row in rows if row.get("id") is not None)
                    existing = conn.execute(
                        "SELECT seq FROM sqlite_sequence WHERE name = ?", (table,)
                    ).fetchone()
                    if existing:
                        conn.execute(
                            "UPDATE sqlite_sequence SET seq = MAX(seq, ?) WHERE name = ?",
                            (highest, table),
                        )
                    else:
                        conn.execute(
                            "INSERT INTO sqlite_sequence(name, seq) VALUES (?, ?)",
                            (table, highest),
                        )

        for row in files:
            if dry_run:
                continue
            stored = str(row.get("stored_path") or "")
            if not stored.startswith("attachments/") or ".." in Path(stored).parts:
                raise ValueError(f"Osäker bilagsökväg i exporten: {stored}")
            target = (config.DATA_DIR / stored).resolve()
            if not target.is_relative_to(config.DATA_DIR.resolve()):
                raise ValueError(f"Osäker bilagsökväg i exporten: {stored}")
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_suffix(target.suffix + ".tmp")
            temporary.write_bytes(base64.b64decode(row["data_base64"]))
            os.replace(temporary, target)

    return {"ok": True, "dry_run": dry_run, "counts": counts, "files": len(files)}


def main() -> None:
    parser = argparse.ArgumentParser(description="Importera SmartAlexa-JSON.")
    parser.add_argument("path", help="Exportfil att läsa")
    parser.add_argument("--dry-run", action="store_true", help="Kontrollera bara")
    parser.add_argument("--force", action="store_true", help="Ersätt befintlig data")
    args = parser.parse_args()
    result = import_data(Path(args.path), dry_run=args.dry_run, force=args.force)
    print(
        "Kontrollerad" if result["dry_run"] else "Importerad",
        "export:",
        ", ".join(f"{key}={value}" for key, value in result["counts"].items()),
    )


if __name__ == "__main__":
    main()
