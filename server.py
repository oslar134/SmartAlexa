"""A dependency-free HTTP server for the SmartAlexa prototype.

Run with: python server.py
Then open: http://localhost:8000
"""

from __future__ import annotations

import json
import re
import sqlite3
import ssl
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import ai_provider
import alexa
import backup
import config
import storage
import uploads

PROJECT_PATH = re.compile(r"^/api/projects/(\d+)$")
NOTE_PATH = re.compile(r"^/api/projects/(\d+)/notes$")
PROJECT_NODES_PATH = re.compile(r"^/api/projects/(\d+)/nodes$")
SYSTEMS_PATH = re.compile(r"^/api/projects/(\d+)/systems$")
SYSTEM_PATH = re.compile(r"^/api/systems/(\d+)$")
CAR_PATH = re.compile(r"^/api/cars/(\d+)$")
CAR_NOTES_PATH = re.compile(r"^/api/cars/(\d+)/notes$")
CAR_NODES_PATH = re.compile(r"^/api/cars/(\d+)/nodes$")
NODE_PATH = re.compile(r"^/api/nodes/(\d+)$")
NODE_RESTORE_PATH = re.compile(r"^/api/nodes/(\d+)/restore$")
NODE_REVISIONS_PATH = re.compile(r"^/api/nodes/(\d+)/revisions$")
NODE_ATTACHMENTS_PATH = re.compile(r"^/api/nodes/(\d+)/attachments$")
ATTACHMENT_PATH = re.compile(r"^/api/attachments/(\d+)$")
PROJECT_STATS_PATH = re.compile(r"^/api/projects/(\d+)/stats$")
STATIC_FILES = {
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}
AI_STATUS = {"ok": True, "detail": "MOCK-läge"}


class Handler(BaseHTTPRequestHandler):
    server_version = "SmartAlexaPrototype/0.2"

    def do_GET(self) -> None:
        self._dispatch("GET")

    def do_POST(self) -> None:
        self._dispatch("POST")

    def do_DELETE(self) -> None:
        self._dispatch("DELETE")

    def do_PUT(self) -> None:
        self._dispatch("PUT")

    def log_message(self, fmt: str, *args) -> None:
        print(f"[{self.command}] {fmt % args}")

    # ---------- dispatch ----------

    def _dispatch(self, method: str) -> None:
        path = urlparse(self.path).path
        if config.API_TOKEN and path != "/api/health" and (
            path.startswith("/api/") or path in {"/alexa", "/voice"}
        ):
            supplied = self.headers.get("X-Token") or self.headers.get(
                "Authorization", ""
            ).removeprefix("Bearer ").strip()
            if supplied != config.API_TOKEN:
                return self._json(401, {"error": "Fel eller saknad API-token."})
        try:
            if method == "GET":
                self._get(path)
            elif method == "POST":
                self._post(path)
            elif method == "PUT":
                self._put(path)
            elif method == "DELETE":
                self._delete(path)
        except ValueError as exc:
            self._json(400, {"error": str(exc)})
        except RuntimeError as exc:
            self._json(502, {"error": str(exc)})
        except sqlite3.Error as exc:
            self._json(500, {"error": f"Databasfel: {exc}"})
        except OSError as exc:
            self._json(500, {"error": f"Filfel: {exc}"})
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
                    "provider": ai_provider.provider_name(),
                    "model": None if config.MOCK_MODE else config.GEMINI_MODEL,
                    "ai_status": AI_STATUS,
                    "db": str(config.DB_PATH),
                },
            )
        if path == "/api/projects":
            return self._json(200, {"projects": storage.list_projects()})
        if path == "/api/cars":
            return self._json(200, {"cars": storage.list_cars()})
        if path == "/api/backups":
            return self._json(200, {"backups": backup.list_backups()})
        if path == "/api/search":
            query = parse_qs(urlparse(self.path).query).get("q", [""])[0]
            return self._json(200, storage.search(query))

        match = PROJECT_STATS_PATH.match(path)
        if match:
            project_id = int(match.group(1))
            if not storage.get_project(project_id):
                return self._json(404, {"error": "Projektet finns inte."})
            return self._json(200, storage.stats(project_id))

        match = PROJECT_PATH.match(path)
        if match:
            project = storage.get_project(int(match.group(1)))
            if not project:
                return self._json(404, {"error": "Projektet finns inte."})
            return self._json(200, project)

        match = CAR_PATH.match(path)
        if match:
            car = storage.get_car(int(match.group(1)))
            if not car:
                return self._json(404, {"error": "Bilen finns inte."})
            project = storage.get_project(car["project_id"])
            return self._json(200, {**project, "car": car})

        match = PROJECT_NODES_PATH.match(path)
        if match:
            project_id = int(match.group(1))
            if not storage.get_project(project_id):
                return self._json(404, {"error": "Projektet finns inte."})
            return self._json(
                200,
                {
                    "nodes": storage.list_nodes(project_id),
                    "systems": storage.list_systems(project_id),
                },
            )

        match = SYSTEMS_PATH.match(path)
        if match:
            project_id = int(match.group(1))
            if not storage.get_project(project_id):
                return self._json(404, {"error": "Projektet finns inte."})
            return self._json(200, {"systems": storage.list_systems(project_id)})

        match = CAR_NODES_PATH.match(path)
        if match:
            car = storage.get_car(int(match.group(1)))
            if not car:
                return self._json(404, {"error": "Bilen finns inte."})
            return self._json(
                200,
                {
                    "nodes": storage.list_nodes(car["project_id"]),
                    "systems": storage.list_systems(car["project_id"]),
                },
            )

        match = NODE_REVISIONS_PATH.match(path)
        if match:
            node_id = int(match.group(1))
            if not storage.get_node(node_id):
                return self._json(404, {"error": "Reparationsposten finns inte."})
            return self._json(
                200, {"revisions": storage.list_node_revisions(node_id)}
            )

        match = ATTACHMENT_PATH.match(path)
        if match:
            return self._serve_attachment(int(match.group(1)))

        if path in {"/alexa", "/voice"}:
            return self._stub(path)
        return self._json(404, {"error": "Okänd väg."})

    def _post(self, path: str) -> None:
        if path == "/api/projects":
            data = self._read_json()
            project = storage.create_project(str(data.get("name", "")))
            return self._json(201, project)

        if path == "/api/cars":
            data = self._read_json()
            year = data.get("model_year")
            if year in (None, ""):
                model_year = None
            else:
                try:
                    model_year = int(year)
                except (TypeError, ValueError) as exc:
                    raise ValueError("Årsmodellen måste vara ett heltal.") from exc
            car = storage.create_car(
                str(data.get("name", "")),
                registration=str(data.get("registration", "")),
                model_year=model_year,
            )
            return self._json(201, car)

        if path == "/api/backup":
            result = backup.create_backup()
            return self._json(201, {"file": result.name, "size_bytes": result.stat().st_size})

        match = SYSTEMS_PATH.match(path)
        if match:
            project_id = int(match.group(1))
            if not storage.get_project(project_id):
                return self._json(404, {"error": "Projektet finns inte."})
            data = self._read_json()
            color = data.get("color") or "#2f6fed"
            system = storage.create_system(
                project_id,
                str(data.get("name", "")),
                color=str(color),
            )
            return self._json(201, system)

        match = SYSTEM_PATH.match(path)
        if match:
            system_id = int(match.group(1))
            if not storage.get_system(system_id):
                return self._json(404, {"error": "Systemet finns inte."})
            data = self._read_json()
            system = storage.update_system(
                system_id,
                name=data.get("name"),
                color=data["color"] if "color" in data else None,
            )
            return self._json(200, system)

        match = NOTE_PATH.match(path)
        if match:
            project_id = int(match.group(1))
            if not storage.get_project(project_id):
                return self._json(404, {"error": "Projektet finns inte."})
            data = self._read_json()
            note = storage.add_note(project_id, str(data.get("text", "")))
            return self._json(201, note)

        match = CAR_NOTES_PATH.match(path)
        if match:
            car = storage.get_car(int(match.group(1)))
            if not car:
                return self._json(404, {"error": "Bilen finns inte."})
            data = self._read_json()
            note = storage.add_note(car["project_id"], str(data.get("text", "")))
            return self._json(201, note)

        match = PROJECT_NODES_PATH.match(path)
        if match:
            project_id = int(match.group(1))
            if not storage.get_project(project_id):
                return self._json(404, {"error": "Projektet finns inte."})
            data = self._read_json()
            node = storage.create_node(project_id, **self._node_fields(data))
            return self._json(201, node)

        match = CAR_NODES_PATH.match(path)
        if match:
            car = storage.get_car(int(match.group(1)))
            if not car:
                return self._json(404, {"error": "Bilen finns inte."})
            data = self._read_json()
            node = storage.create_node(car["project_id"], **self._node_fields(data))
            return self._json(201, node)

        match = NODE_ATTACHMENTS_PATH.match(path)
        if match:
            node_id = int(match.group(1))
            if not storage.get_node(node_id):
                return self._json(404, {"error": "Reparationsposten finns inte."})
            _, files = self._read_multipart()
            saved = uploads.save_attachment(files[0]["filename"], files[0]["data"])
            attachment = storage.add_attachment(node_id, **saved)
            return self._json(201, attachment)

        if path == "/api/chat":
            data = self._read_json()
            project_id = self._project_id_from_chat(data)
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
            try:
                structured, used_mock = ai_provider.generate_structured(
                    project["name"], notes, history, storage.list_systems(project_id)
                )
            except RuntimeError as exc:
                # Weak school/garage Wi-Fi must not kill the chat flow.
                structured = {
                    "reply": f"[Lägesmeddelande] {exc}",
                    "repair": None,
                }
                used_mock = True
            reply = structured["reply"]
            storage.add_message(
                project["conversation_id"], "assistant", reply, structured["repair"]
            )
            return self._json(
                200,
                {
                    "reply": reply,
                    "structured": structured["repair"],
                    "mock": used_mock,
                    "project_id": project_id,
                },
            )

        if path == "/api/chat/commit":
            data = self._read_json()
            if data.get("car_id") not in (None, ""):
                try:
                    car = storage.get_car(int(data["car_id"]))
                except (TypeError, ValueError) as exc:
                    raise ValueError("car_id måste vara ett heltal.") from exc
                if not car:
                    raise ValueError("Bilen finns inte.")
                project_id = car["project_id"]
            else:
                try:
                    project_id = int(data.get("project_id"))
                except (TypeError, ValueError) as exc:
                    raise ValueError("project_id måste vara ett heltal.") from exc
            try:
                message_id = int(data.get("message_id"))
            except (TypeError, ValueError) as exc:
                raise ValueError("message_id måste vara ett heltal.") from exc

            message = storage.get_message(message_id)
            if not message or message["role"] != "assistant":
                raise ValueError("Meddelandet finns inte.")
            repair = data.get("repair") or message["structured"]
            if not isinstance(repair, dict):
                raise ValueError("Det finns ingen reparation att spara i svaret.")

            conversation = storage.get_conversation_id(project_id)
            if message["conversation_id"] != conversation:
                raise ValueError("Meddelandet hör inte till det här projektet.")
            node = storage.create_node_from_chat(project_id, repair)
            storage.mark_message_committed(message_id, node["id"])
            return self._json(201, node)

        if path == "/api/alexa-simulate":
            data = self._read_json()
            result = alexa.simulate(
                str(data.get("utterance", "")), data.get("project_id")
            )
            return self._json(200, {**result, "speech": alexa.speech_text(result)})

        if path in {"/alexa", "/voice"}:
            return self._json(200, alexa.handle(self._read_json()))

        match = NODE_RESTORE_PATH.match(path)
        if match:
            if not storage.restore_node(int(match.group(1))):
                return self._json(404, {"error": "Reparationsposten finns inte."})
            return self._json(200, {"restored": True})

        return self._json(404, {"error": "Okänd väg."})

    def _put(self, path: str) -> None:
        match = NODE_PATH.match(path)
        if match:
            node_id = int(match.group(1))
            current = storage.get_node(node_id)
            if not current:
                return self._json(404, {"error": "Reparationsposten finns inte."})
            data = self._read_json()
            fields = self._node_fields({**current, **data})
            node = storage.update_node(node_id, **fields)
            return self._json(200, node)
        return self._json(404, {"error": "Okänd väg."})

    def _delete(self, path: str) -> None:
        match = PROJECT_PATH.match(path)
        if match:
            project_id = int(match.group(1))
            files = storage.attachment_paths_for_project(project_id)
            if not storage.delete_project(project_id):
                return self._json(404, {"error": "Projektet finns inte."})
            for stored_path in files:
                uploads.remove_file(stored_path)
            return self._json(200, {"deleted": True})

        match = CAR_PATH.match(path)
        if match:
            car = storage.get_car(int(match.group(1)))
            if not car:
                return self._json(404, {"error": "Bilen finns inte."})
            files = storage.attachment_paths_for_project(car["project_id"])
            storage.delete_car(car["id"])
            for stored_path in files:
                uploads.remove_file(stored_path)
            return self._json(200, {"deleted": True})

        match = SYSTEM_PATH.match(path)
        if match:
            if not storage.delete_system(int(match.group(1))):
                return self._json(404, {"error": "Systemet finns inte."})
            return self._json(200, {"deleted": True})

        match = NODE_PATH.match(path)
        if match:
            if not storage.delete_node(int(match.group(1))):
                return self._json(404, {"error": "Reparationsposten finns inte."})
            return self._json(200, {"deleted": True})

        match = ATTACHMENT_PATH.match(path)
        if match:
            stored_path = storage.delete_attachment(int(match.group(1)))
            if stored_path is None:
                return self._json(404, {"error": "Bilagan finns inte."})
            uploads.remove_file(stored_path)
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

    def _project_id_from_chat(self, data: dict) -> int:
        if data.get("car_id") not in (None, ""):
            try:
                car = storage.get_car(int(data["car_id"]))
            except (TypeError, ValueError) as exc:
                raise ValueError("car_id måste vara ett heltal.") from exc
            if not car:
                raise ValueError("Bilen finns inte.")
            return car["project_id"]
        try:
            return int(data.get("project_id"))
        except (TypeError, ValueError) as exc:
            raise ValueError("project_id måste vara ett heltal.") from exc

    def _node_fields(self, data: dict) -> dict:
        raw_parent = data.get("parent_id")
        if raw_parent in (None, "", 0, "0"):
            parent_id = None
        else:
            try:
                parent_id = int(raw_parent)
            except (TypeError, ValueError) as exc:
                raise ValueError("parent_id måste vara ett heltal.") from exc

        raw_system = data.get("system_id")
        if raw_system in (None, "", 0, "0"):
            system_id = None
        else:
            try:
                system_id = int(raw_system)
            except (TypeError, ValueError) as exc:
                raise ValueError("system_id måste vara ett heltal.") from exc

        def number(key: str, label: str):
            value = data.get(key)
            if value in (None, ""):
                return None
            try:
                result = int(value)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"{label} måste vara ett heltal.") from exc
            if result < 0:
                raise ValueError(f"{label} kan inte vara negativt.")
            return result

        return {
            "title": str(data.get("title", "")),
            "description": str(data.get("description", "")),
            "category": str(data.get("category", "")),
            "performed_at": str(data.get("performed_at", "")),
            "mileage_km": number("mileage_km", "Mätarställningen"),
            "cost_sek": number("cost_sek", "Kostnaden"),
            "parent_id": parent_id,
            "system_id": system_id,
        }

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

    def _read_multipart(self) -> tuple[dict[str, str], list[dict]]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            raise ValueError("Tom uppladdning.")
        if length > config.MAX_UPLOAD_BYTES + 1024 * 1024:
            raise ValueError("Uppladdningen är för stor.")
        return uploads.parse_multipart(
            self.rfile.read(length), self.headers.get("Content-Type", "")
        )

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

    def _serve_attachment(self, attachment_id: int) -> None:
        attachment = storage.get_attachment(attachment_id)
        if not attachment:
            return self._json(404, {"error": "Bilagan finns inte."})
        path = uploads.resolve_path(attachment["stored_path"])
        if not path.is_file():
            return self._json(404, {"error": "Filen finns inte på disken."})
        body = path.read_bytes()
        safe_name = attachment["filename"].replace('"', "").replace("\r", "").replace("\n", "")
        disposition = (
            "attachment" if attachment["content_type"] == "application/pdf" else "inline"
        )
        self.send_response(200)
        self.send_header("Content-Type", attachment["content_type"])
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Disposition", f'{disposition}; filename="{safe_name}"')
        self.end_headers()
        self.wfile.write(body)


def main() -> None:
    global AI_STATUS

    storage.init_db()
    try:
        latest = backup.create_backup()
        print(f"Automatisk start-backup: {latest.name}")
    except Exception as exc:  # a failed backup must not prevent the server starting
        print(f"Kunde inte ta start-backup: {exc}")

    ok, detail = ai_provider.verify_connection()
    AI_STATUS = {"ok": ok, "detail": detail}
    print(f"AI: {detail}")

    mode = "MOCK (ingen API-nyckel)" if config.MOCK_MODE else f"Gemini ({config.GEMINI_MODEL})"
    scheme = "https" if config.TLS_CERT and config.TLS_KEY else "http"
    print("SmartAlexa – lokal prototyp")
    print(f"Öppna {scheme}://{config.HOST}:{config.PORT} i webbläsaren")
    print(f"Läge: {mode}")
    print(f"Databas: {config.DB_PATH}")
    print("Avsluta med Ctrl+C")

    server = ThreadingHTTPServer((config.HOST, config.PORT), Handler)
    if config.TLS_CERT and config.TLS_KEY:
        try:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(str(config.TLS_CERT), str(config.TLS_KEY))
            server.socket = context.wrap_socket(server.socket, server_side=True)
        except OSError as exc:
            print(f"Kunde inte aktivera TLS: {exc} – kör utan kryptering.")

    stop = threading.Event()

    def backup_loop() -> None:
        while not stop.wait(config.BACKUP_INTERVAL_MINUTES * 60):
            try:
                print(f"Tidsbackup: {backup.create_backup().name}")
            except Exception as exc:
                print(f"Tidsbackup misslyckades: {exc}")

    timer = None
    if config.BACKUP_INTERVAL_MINUTES > 0:
        timer = threading.Thread(target=backup_loop, daemon=True)
        timer.start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStänger ner...")
    finally:
        stop.set()
        server.server_close()
        if config.BACKUP_ON_EXIT:
            try:
                print(f"Avslutningsbackup: {backup.create_backup().name}")
            except Exception as exc:
                print(f"Avslutningsbackup misslyckades: {exc}")


if __name__ == "__main__":
    main()
