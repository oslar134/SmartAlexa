"""Gemini API adapter with a built-in mock mode.

The adapter speaks plain HTTPS with urllib, so no `google-generativeai` or
`requests` package is needed. Swap this module later if you want a different
model provider – the rest of the app only calls `generate()`.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request

from config import (
    GEMINI_API_KEY,
    GEMINI_MODEL,
    GEMINI_TIMEOUT,
    MOCK_MODE,
)


def build_system_instruction(project_name: str, notes: list[str]) -> str:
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


def _mock_answer(project_name: str, notes: list[str], history: list[dict]) -> str:
    user_text = next(
        (m["content"] for m in reversed(history) if m["role"] == "user"), ""
    )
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


def generate(project_name: str, notes: list[str], history: list[dict]) -> tuple[str, bool]:
    """Generate a reply.

    `history` must include the newest user message. Returns (answer, used_mock).
    """
    if MOCK_MODE:
        return _mock_answer(project_name, notes, history), True

    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{GEMINI_MODEL}:generateContent"
    )
    payload = {
        "systemInstruction": {
            "parts": [{"text": build_system_instruction(project_name, notes)}]
        },
        "contents": _to_gemini_contents(history),
        "generationConfig": {"temperature": 0.7, "maxOutputTokens": 512},
    }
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
    return text, False
