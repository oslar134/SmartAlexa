"""Configuration for the local SmartAlexa prototype.

Every value can be overridden with an environment variable, which makes it
easy to move the same code between this computer and the garage computer later.
"""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WEB_DIR = ROOT / "web"


def _load_dotenv() -> None:
    """Tiny .env reader so we don't need any third-party packages."""
    env_file = ROOT / ".env"
    if not env_file.is_file():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        # Don't overwrite values that are already set in the real environment.
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()

DB_PATH = Path(os.getenv("SMARTALEXA_DB", str(ROOT / "smartalexa.db"))).expanduser()

# Bilder, kvitton och backupar ligger bredvid databasen. På så sätt flyttas
# hela datasetet med ett enda SMARTALEXA_DB-byte (och testerna får en egen kopia).
DATA_DIR = Path(os.getenv("SMARTALEXA_DATA_DIR", str(DB_PATH.parent / "data"))).expanduser()
ATTACHMENTS_DIR = DATA_DIR / "attachments"
BACKUP_DIR = Path(os.getenv("SMARTALEXA_BACKUP_DIR", str(DB_PATH.parent / "backups"))).expanduser()
MAX_UPLOAD_BYTES = int(os.getenv("SMARTALEXA_MAX_UPLOAD_BYTES", str(20 * 1024 * 1024)))
KEEP_BACKUPS = int(os.getenv("SMARTALEXA_KEEP_BACKUPS", "7"))

HOST = os.getenv("SMARTALEXA_HOST", "127.0.0.1")
PORT = int(os.getenv("SMARTALEXA_PORT", "8000"))

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
GEMINI_TIMEOUT = float(os.getenv("GEMINI_TIMEOUT", "20"))

MAX_HISTORY = int(os.getenv("SMARTALEXA_MAX_HISTORY", "12"))
MAX_BODY_BYTES = 1024 * 1024  # 1 MB request bodies are plenty for chat messages.

# AI provider. "mock" needs nothing; "gemini" needs GEMINI_API_KEY and internet.
# Ollama/other local models can be added later without touching the rest of the app.
_force_mock = os.getenv("SMARTALEXA_MOCK", "").lower() in {"1", "true", "yes", "on"}
AI_PROVIDER = os.getenv("AI_PROVIDER", "").strip().lower() or (
    "mock" if (_force_mock or not GEMINI_API_KEY) else "gemini"
)
if AI_PROVIDER not in {"mock", "gemini"}:
    raise ValueError(f"Okänd AI_PROVIDER: {AI_PROVIDER} (välj mock eller gemini)")
MOCK_MODE = AI_PROVIDER == "mock"

# Optional hardening when the server is reached through Tailscale later.
API_TOKEN = os.getenv("SMARTALEXA_TOKEN", "").strip()
TLS_CERT = Path(os.getenv("SMARTALEXA_TLS_CERT", "")).expanduser() if os.getenv("SMARTALEXA_TLS_CERT") else None
TLS_KEY = Path(os.getenv("SMARTALEXA_TLS_KEY", "")).expanduser() if os.getenv("SMARTALEXA_TLS_KEY") else None

# Backup on shutdown and, optionally, on a timer while the server is running.
BACKUP_ON_EXIT = os.getenv("SMARTALEXA_BACKUP_ON_EXIT", "1").lower() in {"1", "true", "yes", "on"}
BACKUP_INTERVAL_MINUTES = int(os.getenv("SMARTALEXA_BACKUP_INTERVAL", "0"))
