"""Pre-installation check: python doctor.py

Prints a readable status report without changing anything.
"""

from __future__ import annotations

import socket
import sqlite3
import sys

import ai_provider
import backup
import config


def check(label: str, ok: bool, detail: str = "") -> bool:
    mark = "OK  " if ok else "FEL "
    print(f"[{mark}] {label}{(': ' + detail) if detail else ''}")
    return ok


def main() -> int:
    print("SmartAlexa – hälsokontroll")
    print("-" * 40)
    failures = 0

    ok = sys.version_info >= (3, 10)
    failures += not check("Python 3.10+", ok, ".".join(map(str, sys.version_info[:3])))

    db_ok = config.DB_PATH.is_file() if config.DB_PATH.exists() else False
    if config.DB_PATH.exists():
        connection = sqlite3.connect(config.DB_PATH)
        try:
            integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
            db_ok = integrity == "ok"
        finally:
            connection.close()
        detail = f"{config.DB_PATH} ({integrity})"
    else:
        detail = f"{config.DB_PATH} (skapas vid första start)"
        db_ok = True
    failures += not check("Databas", db_ok, detail)

    backups = backup.list_backups()
    failures += not check("Backupar", bool(backups), f"{len(backups)} ZIP-filer")

    ai_ok, ai_detail = ai_provider.verify_connection()
    failures += not check("AI", ai_ok, ai_detail)

    failures += not check(
        "API-token", True,
        "satt" if config.API_TOKEN else "ej satt (ok om servern bara nås lokalt)",
    )

    if config.TLS_CERT and config.TLS_KEY:
        tls_ok = config.TLS_CERT.is_file() and config.TLS_KEY.is_file()
    else:
        tls_ok = True
    failures += not check(
        "TLS", tls_ok,
        "aktiverat" if config.TLS_CERT else "ej aktiverat (ok lokalt)",
    )

    probe = socket.socket()
    probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        probe.bind((config.HOST, config.PORT))
        port_ok = True
        port_detail = "ledig"
    except OSError as exc:
        port_ok = False
        port_detail = str(exc)
    finally:
        probe.close()
    failures += not check("Port", port_ok, f"{config.HOST}:{config.PORT} {port_detail}")

    print("-" * 40)
    print("Allt ser bra ut." if not failures else f"{failures} kontroll(er) behöver åtgärdas.")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
