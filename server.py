"""A dependency-free HTTP server for the SmartAlexa prototype.

Run with: python server.py
Then open: http://localhost:8000
"""

from __future__ import annotations

import json
import re
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import config
import gemini
import storage

PROJECT_PATH = re.compile(r"^/api/projects/(\d+)$")
NOTE_PATH = re.compile(r"^/api/projects/(\d+)/notes$")
STATIC_FILES = {
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}


class Handler(BaseHTTPRequestHandler):
    server_version = "SmartAlexaPrototype/0.1"

    def do_GET(self) -> None:
        self._dispatch("GET")

    def do_POST(self) -> None:
        self._dispatch("POST")

    def do_DELETE(self) -> None:
        self._dispatch("DELETE")

    def log_message(self, fmt: str, *args) -> None:
        print(f"[{self.command}] {fmt % args}")

    # ---------- dispatch ----------

    def _dispatch(self, method: str) -> None:
        path = urlparse(self.path).path
        try:
            if method == "GET":
                self._get(path)
            elif method == "POST":
                self._post(path)
            elif method == "DELETE":
                self._delete(path)
        except ValueError as exc:
            self._json(400, {"error": str(exc)})
        except RuntimeError as exc:
            self._json(502, {"error": str(exc)})
        except sqlite3.Error as exc:
            self._json(500, {"error": f"Databasfel: {exc}"})
        except Exception as exc:  # pragma: no cover - safety net
            self._json(500, {"error": f"Oväntat fel: {exc}"})

    def _get(self, path: str) -> None:
        if path == "/":
            return self._serve_file(
                config.WEB_DIR / "index.html", "text/html; charset=utf-8"
            )
        if path in STATIC_FILES:
            filename, content_type = STATIC_FILES[path]
            return self._serve_file(config.WEB_DIR / filename, content_type)

        if path == "/api/health":
            return self._json(
                200,
                {
                    "status": "ok",
                    "mock": config.MOCK_MODE,
                    "model": None if config.MOCK_MODE else config.GEMINI_MODEL,
                    "db": str(config.DB_PATH),
                },
            )
        if path == "/api/projects":
            return self._json(200, {"projects": storage.list_projects()})

        match = PROJECT_PATH.match(path)
        if match:
            project = storage.get_project(int(match.group(1)))
            if not project:
                return self._json(404, {"error": "Projektet finns inte."})
            return self._json(200, project)

        if path in {"/alexa", "/voice"}:
            return self._stub(path)
        return self._json(404, {"error": "Okänd väg."})

    def _post(self, path: str) -> None:
        if path == "/api/projects":
            data = self._read_json()
            project = storage.create_project(str(data.get("name", "")))
            return self._json(201, project)

        match = NOTE_PATH.match(path)
        if match:
            project_id = int(match.group(1))
            if not storage.get_project(project_id):
                return self._json(404, {"error": "Projektet finns inte."})
            data = self._read_json()
            note = storage.add_note(project_id, str(data.get("text", "")))
            return self._json(201, note)

        if path == "/api/chat":
            data = self._read_json()
            try:
                project_id = int(data.get("project_id"))
            except (TypeError, ValueError):
                raise ValueError("project_id måste vara ett heltal.")
            message = str(data.get("message", "")).strip()
            if not message:
                raise ValueError("Meddelandet får inte vara tomt.")

            project = storage.get_project(project_id)
            if not project:
                raise ValueError("Projektet finns inte.")

            storage.add_message(project["conversation_id"], "user", message)
            notes = storage.list_notes(project_id)
            history = storage.recent_messages(
                project["conversation_id"], config.MAX_HISTORY
            )
            answer, used_mock = gemini.generate(project["name"], notes, history)
            storage.add_message(project["conversation_id"], "assistant", answer)
            return self._json(
                200, {"reply": answer, "mock": used_mock, "project_id": project_id}
            )

        if path in {"/alexa", "/voice"}:
            return self._stub(path)
        return self._json(404, {"error": "Okänd väg."})

    def _delete(self, path: str) -> None:
        match = PROJECT_PATH.match(path)
        if match:
            deleted = storage.delete_project(int(match.group(1)))
            if not deleted:
                return self._json(404, {"error": "Projektet finns inte."})
            return self._json(200, {"deleted": True})
        return self._json(404, {"error": "Okänd väg."})

    def _stub(self, path: str) -> None:
        return self._json(
            501,
            {
                "error": "Ännu inte byggt i prototypen.",
                "endpoint": path,
                "info": (
                    "Alexa-skillen (/alexa) byggs i fas 3 och Pi-klienten (/voice) "
                    "i fas 5. Använd /api/chat under tiden."
                ),
            },
        )

    # ---------- helpers ----------

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        if length > config.MAX_BODY_BYTES:
            raise ValueError("Begäran är för stor.")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("Ogiltig JSON i begäran.") from exc
        if not isinstance(data, dict):
            raise ValueError("Begäran måste vara ett JSON-objekt.")
        return data

    def _json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _serve_file(self, path: Path, content_type: str) -> None:
        web_dir = config.WEB_DIR.resolve()
        if not path.is_file() or not path.resolve().is_relative_to(web_dir):
            return self._json(404, {"error": "Filen hittades inte."})
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


def main() -> None:
    storage.init_db()
    mode = "MOCK (ingen API-nyckel)" if config.MOCK_MODE else f"Gemini ({config.GEMINI_MODEL})"
    print("SmartAlexa – lokal prototyp")
    print(f"Öppna http://{config.HOST}:{config.PORT} i webbläsaren")
    print(f"Läge: {mode}")
    print(f"Databas: {config.DB_PATH}")
    print("Avsluta med Ctrl+C")
    server = ThreadingHTTPServer((config.HOST, config.PORT), Handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStänger ner...")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
