"""Gemini API adapter with a built-in mock mode.

The adapter speaks plain HTTPS with urllib, so no `google-generativeai` or
`requests` package is needed. `ai_provider.py` is the single entry point for
the rest of the app; this module keeps both the plain-text and the structured
JSON conversation formats in one place.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from datetime import datetime

from config import (
    GEMINI_API_KEY,
    GEMINI_MODEL,
    GEMINI_TIMEOUT,
    MOCK_MODE,
)

BASE_URL = "https://generativelanguage.googleapis.com/v1beta"


def build_system_instruction(project_name: str, notes: list[str], systems=None) -> str:
    note_block = "\n".join(f"- {note}" for note in notes) or "- (inga anteckningar ännu)"
    return (
        "Du är SmartAlexa, en svensktalande AI-assistent som hjälper användaren "
        "att bolla idéer och felsöka problem.\n"
        f"Aktuellt projekt: {project_name}\n"
        f"Anteckningar som hör till projektet:\n{note_block}\n\n"
        "Svara alltid på svenska. Håll svaret kort – högst tre meningar och gärna "
        "under 80 ord – eftersom svaret senare kan läsas högt av en Alexa-enhet. "
        "Var konkret och hjälpsam. Om något är värt att spara till projektet, "
        "föreslå det uttryckligen."
    )


def _to_gemini_contents(history: list[dict]) -> list[dict]:
    contents = []
    for message in history:
        role = "model" if message["role"] == "assistant" else "user"
        contents.append({"role": role, "parts": [{"text": message["content"]}]})
    return contents


def _last_user_text(history: list[dict]) -> str:
    return next(
        (m["content"] for m in reversed(history) if m["role"] == "user"), ""
    )


def _mock_answer(project_name: str, notes: list[str], history: list[dict]) -> str:
    user_text = _last_user_text(history)
    previous = len(history) - 1
    if previous > 0:
        context = f" Jag har {previous} tidigare meddelanden i projektet."
    else:
        context = " Det här är första meddelandet i projektet."
    last_note = notes[-1] if notes else "ingen anteckning alls"
    return (
        f"[MOCK] Jag hörde: ”{user_text}”. Projektet är ”{project_name}”.{context} "
        f"Senaste anteckningen var: ”{last_note}”. "
        "Sätt GEMINI_API_KEY för att få riktiga AI-svar."
    )


def _generate_content(payload: dict) -> str:
    """POST a generateContent payload and return the concatenated text."""
    url = f"{BASE_URL}/models/{GEMINI_MODEL}:generateContent"
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": GEMINI_API_KEY,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=GEMINI_TIMEOUT) as response:
            body = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:500]
        raise RuntimeError(f"Gemini API fel {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Kunde inte nå Gemini API: {exc.reason}") from exc
    except json.JSONDecodeError as exc:
        raise RuntimeError("Gemini returnerade ogiltig JSON.") from exc

    candidates = body.get("candidates") or []
    text = "".join(
        part.get("text", "")
        for candidate in candidates
        for part in candidate.get("content", {}).get("parts", [])
    ).strip()
    if not text:
        raise RuntimeError(
            "Gemini returnerade inget textinnehåll "
            f"(finishReason={candidates[0].get('finishReason') if candidates else 'unknown'})."
        )
    return text


def generate(project_name: str, notes: list[str], history: list[dict]) -> tuple[str, bool]:
    """Generate a plain reply. Returns (answer, used_mock)."""
    if MOCK_MODE:
        return _mock_answer(project_name, notes, history), True

    payload = {
        "systemInstruction": {
            "parts": [{"text": build_system_instruction(project_name, notes)}]
        },
        "contents": _to_gemini_contents(history),
        "generationConfig": {"temperature": 0.7, "maxOutputTokens": 512},
    }
    return _generate_content(payload), False


# ---------- structured replies (chat -> repair tree) ----------

REPAIR_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "reply": {"type": "STRING"},
        "repair": {
            "type": "OBJECT",
            "properties": {
                "title": {"type": "STRING"},
                "description": {"type": "STRING"},
                "system": {"type": "STRING"},
                "performed_at": {"type": "STRING"},
                "mileage_km": {"type": "INTEGER"},
                "cost_sek": {"type": "INTEGER"},
                "parent_id": {"type": "INTEGER"},
            },
        },
    },
    "required": ["reply"],
}


def build_structured_instruction(
    project_name: str, notes: list[str], systems: list[dict] | None
) -> str:
    names = ", ".join(system["name"] for system in (systems or [])) or "Övrigt"
    return (
        build_system_instruction(project_name, notes)
        + "\n\nSvara med JSON enligt detta schema: "
        '{"reply": "kort svar på svenska", "repair": null eller '
        '{"title", "description", "system", "performed_at" (ÅÅÅÅ-MM-DD), '
        '"mileage_km", "cost_sek", "parent_id"}}. '
        f"Tillåtna systemnamn är: {names}. "
        "Sätt repair till null om användaren inte beskriver en konkret reparation. "
        "Använd dagens datum om inget datum nämns. Gissa aldrig km eller kostnad – "
        "lämna fälten null om de inte anges."
    )


def _optional_int(value) -> int | None:
    if value in (None, ""):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None


def _validate_structured(data: dict) -> dict:
    if not isinstance(data, dict):
        raise ValueError("AI:n returnerade inte ett JSON-objekt.")
    reply = str(data.get("reply") or "").strip()
    repair = data.get("repair")
    if not isinstance(repair, dict):
        return {"reply": reply, "repair": None}

    title = str(repair.get("title") or "").strip()
    description = str(repair.get("description") or "").strip()
    if not title:
        return {"reply": reply, "repair": None}

    performed_at = str(repair.get("performed_at") or "").strip()
    if len(performed_at) != 10:
        performed_at = datetime.now().strftime("%Y-%m-%d")
    system = repair.get("system")
    system = str(system).strip() if system not in (None, "") else None

    return {
        "reply": reply,
        "repair": {
            "title": title,
            "description": description or title,
            "system": system,
            "performed_at": performed_at,
            "mileage_km": _optional_int(repair.get("mileage_km")),
            "cost_sek": _optional_int(repair.get("cost_sek")),
            "parent_id": _optional_int(repair.get("parent_id")),
        },
    }


def generate_structured(
    project_name: str,
    notes: list[str],
    history: list[dict],
    systems: list[dict] | None = None,
) -> tuple[dict, bool]:
    """Return ({"reply": str, "repair": dict|None}, used_mock)."""
    if MOCK_MODE:
        user_text = _last_user_text(history)
        system_name = (systems or [{}])[0].get("name") or "Övrigt"
        payload = {
            "reply": (
                f"[MOCK] Noterat: ”{user_text}”. Vill du spara detta som reparation "
                f"under {system_name}?"
            ),
            "repair": {
                "title": (user_text[:60] or "Ny reparation").strip(),
                "description": user_text,
                "system": system_name,
                "performed_at": datetime.now().strftime("%Y-%m-%d"),
                "mileage_km": None,
                "cost_sek": None,
                "parent_id": None,
            },
        }
        return _validate_structured(payload), True

    payload = {
        "systemInstruction": {
            "parts": [
                {"text": build_structured_instruction(project_name, notes, systems)}
            ]
        },
        "contents": _to_gemini_contents(history),
        "generationConfig": {
            "temperature": 0.2,
            "maxOutputTokens": 512,
            "responseMimeType": "application/json",
            "responseSchema": REPAIR_SCHEMA,
        },
    }
    text = _generate_content(payload)
    try:
        return _validate_structured(json.loads(text)), False
    except (json.JSONDecodeError, ValueError):
        # Never lose the answer just because the model did not obey the schema.
        return {"reply": text, "repair": None}, False


def verify_connection() -> tuple[bool, str]:
    """Cheap startup check for the key and configured model name."""
    if MOCK_MODE:
        return True, "MOCK-läge – ingen nyckel behövs"
    request = urllib.request.Request(
        f"{BASE_URL}/models", headers={"x-goog-api-key": GEMINI_API_KEY}
    )
    try:
        with urllib.request.urlopen(request, timeout=GEMINI_TIMEOUT) as response:
            body = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return False, f"Gemini API fel {exc.code}"
    except urllib.error.URLError as exc:
        return False, f"Kunde inte nå Gemini API: {exc.reason}"
    except json.JSONDecodeError:
        return False, "Gemini returnerade ogiltig JSON."

    names = {item.get("name", "").split("/")[-1] for item in body.get("models", [])}
    if GEMINI_MODEL not in names:
        return False, f"Modellen {GEMINI_MODEL} finns inte i kontot"
    return True, f"Gemini OK ({GEMINI_MODEL})"
