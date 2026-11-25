"""Smoke tests that run without any installed packages or API key.

Run with: python test_smoke.py -v
"""

from __future__ import annotations

import atexit
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

# Use an isolated database and force mock mode BEFORE importing the app modules.
_TEMP_DIR = tempfile.TemporaryDirectory(prefix="smartalexa-test-")
atexit.register(_TEMP_DIR.cleanup)
os.environ["SMARTALEXA_DB"] = str(Path(_TEMP_DIR.name) / "test.db")
os.environ["SMARTALEXA_MOCK"] = "1"

import gemini  # noqa: E402
import server  # noqa: E402
import storage  # noqa: E402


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

    def test_alexa_endpoint_is_a_stub(self) -> None:
        with self.assertRaises(HTTPError) as context:
            self._request("/alexa", "POST", {})
        self.assertEqual(context.exception.code, 501)

    def test_static_ui_is_served(self) -> None:
        with urlopen(self.base + "/", timeout=5) as response:
            html = response.read().decode("utf-8")
        self.assertIn("SmartAlexa", html)

        with urlopen(self.base + "/app.js", timeout=5) as response:
            self.assertIn("javascript", response.headers["Content-Type"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
