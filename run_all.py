"""Run every check that can be executed without installing anything."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FILES = (
    "server.py", "storage.py", "config.py", "gemini.py", "ai_provider.py",
    "alexa.py", "backup.py", "uploads.py", "restore.py", "exporter.py",
    "importer.py", "doctor.py", "test_smoke.py",
)


def run(label: str, command: list[str]) -> int:
    print(f"\n=== {label} ===")
    result = subprocess.run(command, cwd=ROOT, check=False)
    return result.returncode


def main() -> int:
    failures = 0
    failures += run("Python-syntax", [sys.executable, "-m", "py_compile", *FILES])
    failures += run("Tester", [sys.executable, "test_smoke.py", "-v"])
    if (ROOT / "web" / "app.js").is_file():
        failures += run("JavaScript-syntax", ["node", "--check", "web/app.js"])
    print("\n" + ("ALLA KONTROLLER OK" if failures == 0 else f"{failures} kontroll(er) misslyckades"))
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
