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

HOST = os.getenv("SMARTALEXA_HOST", "127.0.0.1")
PORT = int(os.getenv("SMARTALEXA_PORT", "8000"))

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
GEMINI_TIMEOUT = float(os.getenv("GEMINI_TIMEOUT", "20"))

# Mock mode is used automatically when no API key is present. It lets you test
# the whole project/chat flow without internet access or an API key.
MOCK_MODE = (
    os.getenv("SMARTALEXA_MOCK", "").lower() in {"1", "true", "yes", "on"}
    or not GEMINI_API_KEY
)

MAX_HISTORY = int(os.getenv("SMARTALEXA_MAX_HISTORY", "12"))
MAX_BODY_BYTES = 1024 * 1024  # 1 MB request bodies are plenty for chat messages.
