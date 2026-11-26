"""Single entry point for AI replies.

Only two providers are supported right now: the built-in mock and Gemini.
Both live in `gemini.py`; this thin layer makes it possible to add a local
model later without touching the server or the UI.
"""

from __future__ import annotations

import config
import gemini


def provider_name() -> str:
    return config.AI_PROVIDER


def generate(project_name: str, notes: list[str], history: list[dict]):
    return gemini.generate(project_name, notes, history)


def generate_structured(project_name, notes, history, systems=None):
    return gemini.generate_structured(project_name, notes, history, systems)


def verify_connection():
    return gemini.verify_connection()
