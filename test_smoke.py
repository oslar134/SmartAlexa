"""Smoke tests that run without any installed packages or API key.

Run with: python test_smoke.py -v
"""

from __future__ import annotations

import atexit
import base64
import json
import os
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

# Use an isolated database and force mock mode BEFORE importing the app modules.
_TEMP_DIR = tempfile.TemporaryDirectory(prefix="smartalexa-test-")
atexit.register(_TEMP_DIR.cleanup)
os.environ["SMARTALEXA_DB"] = str(Path(_TEMP_DIR.name) / "test.db")
os.environ["SMARTALEXA_MOCK"] = "1"

import alexa  # noqa: E402
import backup  # noqa: E402
import config  # noqa: E402
import exporter  # noqa: E402
import gemini  # noqa: E402
import importer  # noqa: E402
import restore  # noqa: E402
import server  # noqa: E402
import storage  # noqa: E402

_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/vL8AAAAASUVORK5CYII="
)


def _clear_database() -> None:
    with storage.connect() as conn:
        conn.execute("DELETE FROM projects")


class StorageAndGeminiTests(unittest.TestCase):
    def setUp(self) -> None:
        storage.init_db()
        _clear_database()

    def test_project_lifecycle(self) -> None:
        project = storage.create_project("Smokeprojekt")
        self.assertEqual(project["name"], "Smokeprojekt")
        self.assertEqual(project["messages"], [])

        with self.assertRaises(ValueError):
            storage.create_project("Smokeprojekt")

        storage.add_note(project["id"], "Idé: använd en jordfuktighetssensor")
        storage.add_message(project["conversation_id"], "user", "Hej!")

        history = storage.recent_messages(project["conversation_id"], 10)
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["content"], "Hej!")

        answer, used_mock = gemini.generate(
            project["name"], storage.list_notes(project["id"]), history
        )
        self.assertTrue(used_mock)
        self.assertIn("Smokeprojekt", answer)
        self.assertIn("Hej!", answer)

        summary = storage.list_projects()
        self.assertEqual(summary[0]["message_count"], 1)

        self.assertTrue(storage.delete_project(project["id"]))
        self.assertIsNone(storage.get_project(project["id"]))
        self.assertEqual(storage.list_projects(), [])

    def test_car_is_a_project_with_metadata(self) -> None:
        car = storage.create_car("Volvo V70", "ABC123", 2018)
        self.assertEqual(car["name"], "Volvo V70")
        self.assertEqual(car["registration"], "ABC123")
        self.assertEqual(car["model_year"], 2018)
        self.assertIsNotNone(storage.get_project(car["project_id"]))

        # Cars live in their own tab: they must not show up among projects.
        self.assertEqual(storage.list_projects(), [])
        self.assertEqual(len(storage.list_cars()), 1)
        self.assertEqual(
            storage.get_car_by_project_id(car["project_id"])["id"], car["id"]
        )

        self.assertTrue(storage.delete_car(car["id"]))
        self.assertIsNone(storage.get_car(car["id"]))
        self.assertIsNone(storage.get_project(car["project_id"]))

    def test_repair_tree_validation_and_soft_delete(self) -> None:
        project = storage.create_project("Trädtest")
        root = storage.create_node(
            project["id"],
            "Service",
            "Bytte olja och filter",
            performed_at="2025-01-10",
            mileage_km=15000,
            cost_sek=1200,
        )
        child = storage.create_node(
            project["id"], "Oljeläcka", "Upptäckt läcka", parent_id=root["id"]
        )
        grandchild = storage.create_node(
            project["id"], "Byt packning", "Åtgärdat", parent_id=child["id"]
        )

        nodes = storage.list_nodes(project["id"])
        self.assertEqual([node["parent_id"] for node in nodes], [None, root["id"], child["id"]])
        self.assertEqual(nodes[0]["mileage_km"], 15000)

        with self.assertRaises(ValueError):
            storage.create_node(project["id"], "Fel förälder", "x", parent_id=9999)
        other = storage.create_project("Annat projekt")
        with self.assertRaises(ValueError):
            storage.create_node(other["id"], "Korsprojekt", "x", parent_id=root["id"])

        self.assertTrue(storage.delete_node(child["id"]))
        self.assertIsNotNone(storage.get_node(child["id"])["deleted_at"])
        self.assertFalse(storage.delete_node(child["id"]))
        self.assertEqual(storage.get_node(grandchild["id"])["parent_id"], child["id"])

    def test_systems_group_the_tree(self) -> None:
        project = storage.create_project("Systemtest")
        systems = storage.list_systems(project["id"])
        self.assertEqual(
            [system["name"] for system in systems],
            ["Bromsar", "Motor", "Kaross", "Elektrik"],
        )
        brakes = systems[0]
        node = storage.create_node(
            project["id"],
            "Bytte bromsskivor",
            "Fram",
            system_id=brakes["id"],
        )
        self.assertEqual(node["system_id"], brakes["id"])

        other = storage.create_project("Annat fordon")
        foreign_system = storage.list_systems(other["id"])[0]
        with self.assertRaises(ValueError):
            storage.create_node(
                project["id"], "Fel system", "x", system_id=foreign_system["id"]
            )

        renamed = storage.update_system(
            brakes["id"], name="Bromsar fram", color="#123456"
        )
        self.assertEqual(renamed["name"], "Bromsar fram")
        self.assertEqual(renamed["color"], "#123456")

        self.assertTrue(storage.delete_system(brakes["id"]))
        self.assertIsNone(storage.get_node(node["id"])["system_id"])

    def test_update_node_keeps_revisions_and_can_be_restored(self) -> None:
        project = storage.create_project("Redigeringstest")
        node = storage.create_node(
            project["id"], "Gammal titel", "Beskrivning", cost_sek=100
        )
        updated = storage.update_node(node["id"], title="Ny titel", cost_sek=250)
        self.assertEqual(updated["title"], "Ny titel")
        self.assertEqual(updated["cost_sek"], 250)

        revisions = storage.list_node_revisions(node["id"])
        self.assertEqual(len(revisions), 1)
        self.assertEqual(revisions[0]["data"]["title"], "Gammal titel")
        self.assertEqual(revisions[0]["data"]["cost_sek"], 100)

        with self.assertRaises(ValueError):
            storage.update_node(node["id"], parent_id=node["id"])

        self.assertTrue(storage.delete_node(node["id"]))
        self.assertTrue(storage.restore_node(node["id"]))
        self.assertIsNone(storage.get_node(node["id"])["deleted_at"])

    def test_create_node_from_chat_maps_system(self) -> None:
        project = storage.create_project("Chattilägg")
        brakes = storage.list_systems(project["id"])[0]
        node = storage.create_node_from_chat(
            project["id"],
            {
                "title": "Bytte bromsar",
                "description": "Båda fram",
                "system": "bromsar",
                "performed_at": "2026-01-15",
                "cost_sek": 800,
            },
        )
        self.assertEqual(node["system_id"], brakes["id"])
        self.assertEqual(node["title"], "Bytte bromsar")

        unknown = storage.create_node_from_chat(
            project["id"], {"title": "Okänt", "system": "Rymdskepp"}
        )
        self.assertIsNone(unknown["system_id"])

    def test_storage_search_and_stats(self) -> None:
        project = storage.create_project("Söktest")
        brakes = storage.list_systems(project["id"])[0]
        storage.create_node(
            project["id"],
            "Bytte bromsskivor",
            "Fram på båda sidor",
            system_id=brakes["id"],
            performed_at="2026-02-02",
            mileage_km=31000,
            cost_sek=900,
        )
        storage.add_note(project["id"], "Bromsar låter")
        storage.add_message(
            storage.get_conversation_id(project["id"]), "user", "Kolla bromsarna"
        )

        results = storage.search("broms")
        self.assertEqual(len(results["nodes"]), 1)
        self.assertEqual(len(results["notes"]), 1)
        self.assertEqual(len(results["messages"]), 1)
        self.assertEqual(storage.search("")["nodes"], [])

        stats = storage.stats(project["id"])
        self.assertEqual(stats["repair_count"], 1)
        self.assertEqual(stats["total_cost_sek"], 900)
        self.assertEqual(stats["max_km"], 31000)
        self.assertEqual(stats["systems"][0]["name"], "Bromsar")

    def test_structured_mock_and_connection_check(self) -> None:
        structured, used_mock = gemini.generate_structured(
            "Testprojekt",
            [],
            [{"role": "user", "content": "Bytte bromsar"}],
            [{"name": "Bromsar"}],
        )
        self.assertTrue(used_mock)
        self.assertEqual(structured["repair"]["system"], "Bromsar")
        self.assertIn("Bytte bromsar", structured["reply"])

        ok, detail = gemini.verify_connection()
        self.assertTrue(ok)
        self.assertIn("MOCK", detail)

    def test_backup_restore_roundtrip(self) -> None:
        project = storage.create_project("Backupprojekt")
        storage.create_node(project["id"], "Byt däck", "Fram")
        archive = backup.create_backup()

        target_db = Path(_TEMP_DIR.name) / "restored.db"
        target_data = Path(_TEMP_DIR.name) / "restored-data"
        check = restore.restore_backup(
            archive, target_db=target_db, target_data=target_data, dry_run=True
        )
        self.assertTrue(check["ok"])
        self.assertTrue(check["dry_run"])
        self.assertFalse(target_db.exists())

        result = restore.restore_backup(
            archive, target_db=target_db, target_data=target_data
        )
        self.assertTrue(result["ok"])
        with self.assertRaises(ValueError):
            restore.restore_backup(archive, target_db=target_db, target_data=target_data)
        restore.restore_backup(
            archive, target_db=target_db, target_data=target_data, force=True
        )

        with patch.object(storage, "DB_PATH", target_db):
            restored = storage.get_project(project["id"])
        self.assertIsNotNone(restored)
        self.assertEqual(restored["name"], "Backupprojekt")

    def test_export_import_roundtrip(self) -> None:
        project = storage.create_project("Exportprojekt")
        storage.create_node(project["id"], "Service", "Oljebyte", cost_sek=400)
        export_path = Path(_TEMP_DIR.name) / "export.json"
        exporter.export_data(export_path)

        target_db = Path(_TEMP_DIR.name) / "imported.db"
        with patch.object(storage, "DB_PATH", target_db):
            storage.init_db()
            result = importer.import_data(export_path)
            self.assertTrue(result["ok"])
            restored = storage.get_project(project["id"])
            nodes = storage.list_nodes(project["id"])
        self.assertEqual(restored["name"], "Exportprojekt")
        self.assertEqual(nodes[0]["title"], "Service")
        self.assertEqual(nodes[0]["cost_sek"], 400)


class HttpApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        storage.init_db()
        cls.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.httpd.server_port}"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=5)

    def setUp(self) -> None:
        _clear_database()

    def _request(self, path: str, method: str = "GET", payload: dict | None = None):
        data = None
        headers = {}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with urlopen(request, timeout=5) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            # Consume the body before closing, otherwise Windows may reset the
            # connection and hide the real HTTP status from the test.
            exc.read()
            exc.close()
            raise

    def _upload(self, path: str, filename: str, data: bytes):
        boundary = "----smoketest"
        head = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n"
        ).encode("utf-8")
        body = head + data + f"\r\n--{boundary}--\r\n".encode("utf-8")
        request = Request(
            self.base + path,
            data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            method="POST",
        )
        try:
            with urlopen(request, timeout=5) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            exc.read()
            exc.close()
            raise

    def test_health_and_chat_flow(self) -> None:
        status, health = self._request("/api/health")
        self.assertEqual(status, 200)
        self.assertTrue(health["mock"])

        status, project = self._request(
            "/api/projects", "POST", {"name": "Webbprojekt"}
        )
        self.assertEqual(status, 201)

        status, note = self._request(
            f"/api/projects/{project['id']}/notes",
            "POST",
            {"text": "Testa Alexa senare"},
        )
        self.assertEqual(status, 201)

        status, chat = self._request(
            "/api/chat",
            "POST",
            {"project_id": project["id"], "message": "Hej där"},
        )
        self.assertEqual(status, 200)
        self.assertTrue(chat["mock"])
        self.assertIn("Hej där", chat["reply"])

        status, detailed = self._request(f"/api/projects/{project['id']}")
        self.assertEqual(status, 200)
        self.assertEqual(len(detailed["messages"]), 2)
        self.assertEqual(len(detailed["notes"]), 1)

        status, listing = self._request("/api/projects")
        self.assertEqual(status, 200)
        self.assertEqual(listing["projects"][0]["message_count"], 2)

    def test_car_tab_chat_and_tree(self) -> None:
        status, car = self._request(
            "/api/cars",
            "POST",
            {"name": "Saab 9-3", "registration": "XYZ789", "model_year": 2007},
        )
        self.assertEqual(status, 201)
        self.assertEqual(car["registration"], "XYZ789")

        status, projects = self._request("/api/projects")
        self.assertEqual(projects["projects"], [])

        status, chat = self._request(
            "/api/chat", "POST", {"car_id": car["id"], "message": "Hej bil"}
        )
        self.assertEqual(status, 200)
        self.assertEqual(chat["project_id"], car["project_id"])

        status, root = self._request(
            f"/api/cars/{car['id']}/nodes",
            "POST",
            {
                "title": "Bytte kamrem",
                "description": "Kamrem och vattenpump bytta",
                "performed_at": "2024-04-02",
                "mileage_km": 82000,
                "cost_sek": 6400,
            },
        )
        self.assertEqual(status, 201)

        status, child = self._request(
            f"/api/projects/{car['project_id']}/nodes",
            "POST",
            {"title": "Kontroll", "description": "Allt ser bra ut", "parent_id": root["id"]},
        )
        self.assertEqual(status, 201)
        self.assertEqual(child["parent_id"], root["id"])

        status, tree = self._request(f"/api/cars/{car['id']}/nodes")
        self.assertEqual(len(tree["nodes"]), 2)

        status, detail = self._request(f"/api/cars/{car['id']}")
        self.assertEqual(detail["name"], "Saab 9-3")
        self.assertEqual(len(detail["messages"]), 2)

        status, deleted = self._request(f"/api/nodes/{child['id']}", method="DELETE")
        self.assertEqual(status, 200)
        status, tree = self._request(f"/api/cars/{car['id']}/nodes")
        self.assertIsNotNone(tree["nodes"][1]["deleted_at"])

    def test_system_endpoints(self) -> None:
        status, car = self._request(
            "/api/cars", "POST", {"name": "Audi A4", "model_year": 2015}
        )
        self.assertEqual(status, 201)

        status, tree = self._request(f"/api/cars/{car['id']}/nodes")
        self.assertEqual(status, 200)
        self.assertEqual(len(tree["systems"]), 4)

        status, custom = self._request(
            f"/api/projects/{car['project_id']}/systems",
            "POST",
            {"name": "Bränsle", "color": "#00ff00"},
        )
        self.assertEqual(status, 201)

        status, node = self._request(
            f"/api/cars/{car['id']}/nodes",
            "POST",
            {
                "title": "Byt bränslefilter",
                "description": "Filter bytt",
                "system_id": custom["id"],
            },
        )
        self.assertEqual(status, 201)
        self.assertEqual(node["system_id"], custom["id"])

        status, tree = self._request(f"/api/cars/{car['id']}/nodes")
        self.assertEqual(len(tree["systems"]), 5)
        self.assertEqual(tree["nodes"][0]["system_id"], custom["id"])

        status, renamed = self._request(
            f"/api/systems/{custom['id']}",
            "POST",
            {"name": "Bränsle och avgas", "color": "#ff00ff"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(renamed["color"], "#ff00ff")

        status, deleted = self._request(
            f"/api/systems/{custom['id']}", method="DELETE"
        )
        self.assertEqual(status, 200)
        status, tree = self._request(f"/api/cars/{car['id']}/nodes")
        self.assertIsNone(tree["nodes"][0]["system_id"])

    def test_attachments_and_backup(self) -> None:
        status, project = self._request("/api/projects", "POST", {"name": "Bildtest"})
        status, node = self._request(
            f"/api/projects/{project['id']}/nodes",
            "POST",
            {"title": "Repa", "description": "Kvitto bifogas"},
        )
        self.assertEqual(status, 201)

        status, attachment = self._upload(
            f"/api/nodes/{node['id']}/attachments", "kvitto.png", _PNG
        )
        self.assertEqual(status, 201)
        self.assertEqual(attachment["content_type"], "image/png")

        with urlopen(self.base + attachment["url"], timeout=5) as response:
            self.assertEqual(response.read(), _PNG)
            self.assertEqual(response.headers["Content-Type"], "image/png")

        status, tree = self._request(f"/api/projects/{project['id']}/nodes")
        self.assertEqual(len(tree["nodes"][0]["attachments"]), 1)

        status, result = self._request("/api/backup", "POST")
        self.assertEqual(status, 201)
        archive_path = config.BACKUP_DIR / result["file"]
        self.assertTrue(archive_path.is_file())
        with zipfile.ZipFile(archive_path) as archive:
            names = archive.namelist()
            self.assertIn("smartalexa.db", names)
            self.assertTrue(any(name.startswith("attachments/") for name in names))

        status, deleted = self._request(
            f"/api/attachments/{attachment['id']}", method="DELETE"
        )
        self.assertEqual(status, 200)
        with self.assertRaises(HTTPError) as context:
            self._request(f"/api/attachments/{attachment['id']}")
        self.assertEqual(context.exception.code, 404)

    def test_alexa_contract_and_simulator(self) -> None:
        status, car = self._request(
            "/api/cars", "POST", {"name": "Volvo V70", "model_year": 2018}
        )
        self.assertEqual(status, 201)

        status, launched = self._request("/alexa", "POST", {
            "request": {"type": "LaunchRequest"}, "session": {"attributes": {}}
        })
        self.assertEqual(status, 200)
        self.assertIn("SmartAlexa", alexa.speech_text(launched))
        self.assertEqual(launched["version"], "1.0")

        status, logged = self._request("/alexa", "POST", {
            "request": {
                "type": "IntentRequest",
                "intent": {
                    "name": "LogRepair",
                    "slots": {
                        "car": {"value": "Volvo"},
                        "title": {"value": "Bytte bromsskivor"},
                        "system": {"value": "Bromsar"},
                        "km": {"value": "42000"},
                        "cost": {"value": "1200"},
                    },
                },
            },
            "session": {"attributes": {}},
        })
        self.assertEqual(status, 200)
        self.assertIn("Sparat", alexa.speech_text(logged))

        status, tree = self._request(f"/api/cars/{car['id']}/nodes")
        self.assertEqual(len(tree["nodes"]), 1)
        self.assertEqual(tree["nodes"][0]["title"], "Bytte bromsskivor")

        status, simulated = self._request("/api/alexa-simulate", "POST", {
            "utterance": "senaste reparation på Volvon", "project_id": car["project_id"]
        })
        self.assertEqual(status, 200)
        self.assertIn("Bytte bromsskivor", simulated["speech"])

    def test_chat_commit_saves_structured_repair(self) -> None:
        status, car = self._request(
            "/api/cars", "POST", {"name": "Saab 9-5", "model_year": 2009}
        )
        status, chat = self._request(
            "/api/chat", "POST", {"car_id": car["id"], "message": "Bytte olja"}
        )
        self.assertEqual(status, 200)
        self.assertTrue(chat["mock"])
        self.assertIsNotNone(chat["structured"])

        status, committed = self._request("/api/chat/commit", "POST", {
            "car_id": car["id"], "message_id": self._latest_message_id(car["project_id"])
        })
        self.assertEqual(status, 201)
        self.assertEqual(committed["title"], chat["structured"]["title"])

        status, tree = self._request(f"/api/cars/{car['id']}/nodes")
        self.assertEqual(len(tree["nodes"]), 1)

    def _latest_message_id(self, project_id: int) -> int:
        detail = self._request(f"/api/projects/{project_id}")[1]
        assistant = [m for m in detail["messages"] if m["role"] == "assistant"]
        return assistant[-1]["id"]

    def test_edit_restore_search_and_stats(self) -> None:
        status, project = self._request("/api/projects", "POST", {"name": "Statistik"})
        status, node = self._request(
            f"/api/projects/{project['id']}/nodes",
            "POST",
            {
                "title": "Byt filter",
                "description": "Filter bytt",
                "performed_at": "2025-03-01",
                "cost_sek": 500,
            },
        )

        status, updated = self._request(f"/api/nodes/{node['id']}", "PUT", {
            "title": "Byt filter och olja", "cost_sek": 900
        })
        self.assertEqual(status, 200)
        self.assertEqual(updated["title"], "Byt filter och olja")

        status, revisions = self._request(f"/api/nodes/{node['id']}/revisions")
        self.assertEqual(status, 200)
        self.assertEqual(revisions["revisions"][0]["data"]["title"], "Byt filter")

        status, stats = self._request(f"/api/projects/{project['id']}/stats")
        self.assertEqual(status, 200)
        self.assertEqual(stats["total_cost_sek"], 900)
        self.assertEqual(stats["repair_count"], 1)

        status, results = self._request("/api/search?q=filter")
        self.assertEqual(status, 200)
        self.assertTrue(any(item["title"] == "Byt filter och olja" for item in results["nodes"]))

        self._request(f"/api/nodes/{node['id']}", method="DELETE")
        status, restored = self._request(
            f"/api/nodes/{node['id']}/restore", method="POST"
        )
        self.assertEqual(status, 200)
        self.assertTrue(restored["restored"])

    def test_ai_failure_falls_back_to_mock(self) -> None:
        status, project = self._request("/api/projects", "POST", {"name": "Nätverksfel"})
        original_mock = gemini.MOCK_MODE
        original_key = gemini.GEMINI_API_KEY
        gemini.MOCK_MODE = False
        gemini.GEMINI_API_KEY = "test-nyckel"
        try:
            with patch("gemini.urllib.request.urlopen", side_effect=URLError("offline")):
                status, chat = self._request(
                    "/api/chat", "POST",
                    {"project_id": project["id"], "message": "Hej utan nät"},
                )
        finally:
            gemini.MOCK_MODE = original_mock
            gemini.GEMINI_API_KEY = original_key
        self.assertEqual(status, 200)
        self.assertTrue(chat["mock"])
        self.assertIn("Lägesmeddelande", chat["reply"])

    def test_static_ui_is_served(self) -> None:
        with urlopen(self.base + "/", timeout=5) as response:
            html = response.read().decode("utf-8")
        self.assertIn("SmartAlexa", html)
        self.assertIn("Reparationsträd", html)
        self.assertIn("Årsmodell", html)

        with urlopen(self.base + "/app.js", timeout=5) as response:
            self.assertIn("javascript", response.headers["Content-Type"])
            javascript = response.read().decode("utf-8")
        self.assertIn("cars-mode", javascript)
        self.assertIn("system-children", javascript)


if __name__ == "__main__":
    unittest.main(verbosity=2)
