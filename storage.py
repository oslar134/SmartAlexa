"""SQLite storage for projects, cars, repair trees, conversations and notes.

Uses only Python's built-in sqlite3 module. A fresh connection is opened per
operation so the code is safe with the threaded HTTP server.
"""

from __future__ import annotations

import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from config import DB_PATH


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


DEFAULT_SYSTEMS = (
    ("Bromsar", "#2f6fed"),
    ("Motor", "#c0392b"),
    ("Kaross", "#16a085"),
    ("Elektrik", "#8e44ad"),
)


def _insert_default_systems(conn: sqlite3.Connection, project_id: int) -> None:
    for name, color in DEFAULT_SYSTEMS:
        conn.execute(
            """
            INSERT INTO systems(project_id, name, color, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (project_id, name, color, _now()),
        )


@contextmanager
def connect():
    """Yield a connection that commits on success and rolls back on error."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    # Writes are flushed before a transaction is reported as committed. This is
    # the default, but stating it makes the crash-safety guarantee explicit.
    conn.execute("PRAGMA synchronous = FULL")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    """Create the tables if they don't exist yet (all additions are additive)."""
    with connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS projects (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                name       TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS conversations (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id INTEGER NOT NULL UNIQUE
                           REFERENCES projects(id) ON DELETE CASCADE,
                title      TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS messages (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                conversation_id INTEGER NOT NULL
                                REFERENCES conversations(id) ON DELETE CASCADE,
                role            TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
                content         TEXT NOT NULL,
                created_at      TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS notes (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id INTEGER NOT NULL
                           REFERENCES projects(id) ON DELETE CASCADE,
                text       TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            -- A car is an ordinary project with a thin metadata row. That way
            -- chat, notes and repair trees all use the same project_id.
            CREATE TABLE IF NOT EXISTS cars (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id   INTEGER NOT NULL UNIQUE
                             REFERENCES projects(id) ON DELETE CASCADE,
                registration TEXT,
                model_year   INTEGER,
                created_at   TEXT NOT NULL
            );

            -- Named branches of the repair tree, with a colour each.
            CREATE TABLE IF NOT EXISTS systems (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id INTEGER NOT NULL
                           REFERENCES projects(id) ON DELETE CASCADE,
                name       TEXT NOT NULL,
                color      TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(project_id, name)
            );

            CREATE TABLE IF NOT EXISTS nodes (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id   INTEGER NOT NULL
                             REFERENCES projects(id) ON DELETE CASCADE,
                parent_id    INTEGER REFERENCES nodes(id) ON DELETE SET NULL,
                system_id    INTEGER REFERENCES systems(id) ON DELETE SET NULL,
                title        TEXT NOT NULL,
                category     TEXT NOT NULL DEFAULT '',
                description  TEXT NOT NULL,
                performed_at TEXT NOT NULL,
                mileage_km   INTEGER,
                cost_sek     INTEGER,
                created_at   TEXT NOT NULL,
                deleted_at   TEXT
            );

            CREATE TABLE IF NOT EXISTS attachments (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                node_id      INTEGER NOT NULL
                             REFERENCES nodes(id) ON DELETE CASCADE,
                filename     TEXT NOT NULL,
                stored_path  TEXT NOT NULL,
                content_type TEXT NOT NULL,
                size_bytes   INTEGER NOT NULL,
                created_at   TEXT NOT NULL
            );

            -- Editing keeps the old row here, so nothing is really overwritten.
            CREATE TABLE IF NOT EXISTS node_revisions (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                node_id    INTEGER NOT NULL
                           REFERENCES nodes(id) ON DELETE CASCADE,
                data_json  TEXT NOT NULL,
                edited_at  TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_messages_conversation
                ON messages(conversation_id, id);
            CREATE INDEX IF NOT EXISTS idx_notes_project
                ON notes(project_id, id);
            CREATE INDEX IF NOT EXISTS idx_cars_project
                ON cars(project_id);
            CREATE INDEX IF NOT EXISTS idx_nodes_project
                ON nodes(project_id, id);
            CREATE INDEX IF NOT EXISTS idx_nodes_parent
                ON nodes(parent_id);
            CREATE INDEX IF NOT EXISTS idx_systems_project
                ON systems(project_id, id);
            CREATE INDEX IF NOT EXISTS idx_attachments_node
                ON attachments(node_id, id);
            CREATE INDEX IF NOT EXISTS idx_revisions_node
                ON node_revisions(node_id, id);
            """
        )

        # Databases created by earlier versions get additive columns only.
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(nodes)")}
        if "system_id" not in columns:
            conn.execute(
                "ALTER TABLE nodes ADD COLUMN system_id "
                "INTEGER REFERENCES systems(id) ON DELETE SET NULL"
            )
        if "updated_at" not in columns:
            conn.execute("ALTER TABLE nodes ADD COLUMN updated_at TEXT")
        message_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(messages)")
        }
        if "structured_json" not in message_columns:
            conn.execute("ALTER TABLE messages ADD COLUMN structured_json TEXT")
        if "committed_node_id" not in message_columns:
            conn.execute(
                "ALTER TABLE messages ADD COLUMN committed_node_id INTEGER "
                "REFERENCES nodes(id) ON DELETE SET NULL"
            )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_nodes_system ON nodes(system_id)")

        # Give existing projects the same default branches as new ones.
        rows = conn.execute(
            """
            SELECT p.id FROM projects p
             WHERE NOT EXISTS (SELECT 1 FROM systems s WHERE s.project_id = p.id)
            """
        ).fetchall()
        for row in rows:
            _insert_default_systems(conn, row["id"])


def _insert_project(conn: sqlite3.Connection, name: str) -> int:
    """Insert a project plus its main conversation inside an existing transaction."""
    cur = conn.execute(
        "INSERT INTO projects(name, created_at) VALUES (?, ?)", (name, _now())
    )
    project_id = cur.lastrowid
    conn.execute(
        """
        INSERT INTO conversations(project_id, title, created_at)
        VALUES (?, 'Huvudsamtal', ?)
        """,
        (project_id, _now()),
    )
    _insert_default_systems(conn, project_id)
    return project_id


def create_project(name: str) -> dict:
    name = name.strip()
    if not name:
        raise ValueError("Projektnamnet får inte vara tomt.")

    with connect() as conn:
        if conn.execute("SELECT 1 FROM projects WHERE name = ?", (name,)).fetchone():
            raise ValueError("Det finns redan ett projekt med det namnet.")
        project_id = _insert_project(conn, name)
    return get_project(project_id)


# ---------- cars ----------


def create_car(name: str, registration: str = "", model_year: int | None = None) -> dict:
    """Create a car and its backing project in one transaction."""
    name = name.strip()
    if not name:
        raise ValueError("Bilens namn får inte vara tomt.")
    registration = registration.strip() or None
    if model_year is not None and not (1900 <= model_year <= 2100):
        raise ValueError("Årsmodellen måste vara mellan 1900 och 2100.")

    with connect() as conn:
        if conn.execute("SELECT 1 FROM projects WHERE name = ?", (name,)).fetchone():
            raise ValueError("Det finns redan ett projekt med det namnet.")
        project_id = _insert_project(conn, name)
        conn.execute(
            """
            INSERT INTO cars(project_id, registration, model_year, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (project_id, registration, model_year, _now()),
        )
    return get_car_by_project_id(project_id)


def get_car(car_id: int) -> dict | None:
    with connect() as conn:
        row = conn.execute(
            """
            SELECT c.id, c.project_id, p.name, c.registration, c.model_year,
                   c.created_at
              FROM cars c JOIN projects p ON p.id = c.project_id
             WHERE c.id = ?
            """,
            (car_id,),
        ).fetchone()
    return dict(row) if row else None


def get_car_by_project_id(project_id: int) -> dict | None:
    with connect() as conn:
        row = conn.execute(
            """
            SELECT c.id, c.project_id, p.name, c.registration, c.model_year,
                   c.created_at
              FROM cars c JOIN projects p ON p.id = c.project_id
             WHERE c.project_id = ?
            """,
            (project_id,),
        ).fetchone()
    return dict(row) if row else None


def list_cars() -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT c.id, c.project_id, p.name, c.registration, c.model_year,
                   c.created_at,
                   (SELECT COUNT(*) FROM messages m
                      JOIN conversations cv ON cv.id = m.conversation_id
                     WHERE cv.project_id = p.id) AS message_count,
                   (SELECT m.created_at FROM messages m
                      JOIN conversations cv ON cv.id = m.conversation_id
                     WHERE cv.project_id = p.id
                      ORDER BY m.id DESC LIMIT 1) AS last_message_at,
                   (SELECT COUNT(*) FROM nodes n
                     WHERE n.project_id = p.id AND n.deleted_at IS NULL) AS node_count
              FROM cars c JOIN projects p ON p.id = c.project_id
             ORDER BY c.id DESC
            """
        ).fetchall()
    return [dict(row) for row in rows]


def delete_car(car_id: int) -> bool:
    """Deleting the backing project cascades to the car and all its content."""
    with connect() as conn:
        cur = conn.execute("DELETE FROM projects WHERE id IN (SELECT project_id FROM cars WHERE id = ?)", (car_id,))
        return cur.rowcount > 0


# ---------- tree systems ----------


def _valid_color(color: str) -> str:
    color = str(color).strip().lower()
    if not re.fullmatch(r"#[0-9a-f]{6}", color):
        raise ValueError("Färgen måste vara ett hexvärde, t.ex. #2f6fed.")
    return color


def list_systems(project_id: int) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT id, project_id, name, color, created_at
              FROM systems WHERE project_id = ? ORDER BY id
            """,
            (project_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def get_system(system_id: int) -> dict | None:
    with connect() as conn:
        row = conn.execute(
            """
            SELECT id, project_id, name, color, created_at
              FROM systems WHERE id = ?
            """,
            (system_id,),
        ).fetchone()
    return dict(row) if row else None


def create_system(project_id: int, name: str, color: str = "#2f6fed") -> dict:
    name = str(name).strip()
    if not name:
        raise ValueError("Systemnamnet får inte vara tomt.")
    color = _valid_color(color)

    with connect() as conn:
        if not conn.execute("SELECT 1 FROM projects WHERE id = ?", (project_id,)).fetchone():
            raise ValueError("Projektet finns inte.")
        if conn.execute(
            "SELECT 1 FROM systems WHERE project_id = ? AND name = ?",
            (project_id, name),
        ).fetchone():
            raise ValueError("Det finns redan ett system med det namnet.")
        cur = conn.execute(
            """
            INSERT INTO systems(project_id, name, color, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (project_id, name, color, _now()),
        )
        system_id = cur.lastrowid
        row = conn.execute(
            """
            SELECT id, project_id, name, color, created_at
              FROM systems WHERE id = ?
            """,
            (system_id,),
        ).fetchone()
    return dict(row)


def update_system(system_id: int, name=None, color=None) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM systems WHERE id = ?", (system_id,)).fetchone()
        if not row:
            return None
        new_name = row["name"] if name is None else str(name).strip()
        if not new_name:
            raise ValueError("Systemnamnet får inte vara tomt.")
        new_color = row["color"] if color is None else _valid_color(color)
        duplicate = conn.execute(
            """
            SELECT 1 FROM systems
             WHERE project_id = ? AND name = ? AND id != ?
            """,
            (row["project_id"], new_name, system_id),
        ).fetchone()
        if duplicate:
            raise ValueError("Det finns redan ett system med det namnet.")
        conn.execute(
            "UPDATE systems SET name = ?, color = ? WHERE id = ?",
            (new_name, new_color, system_id),
        )
        updated = conn.execute(
            """
            SELECT id, project_id, name, color, created_at
              FROM systems WHERE id = ?
            """,
            (system_id,),
        ).fetchone()
    return dict(updated)


def delete_system(system_id: int) -> bool:
    """Nodes in the system become uncategorized instead of being deleted."""
    with connect() as conn:
        cur = conn.execute("DELETE FROM systems WHERE id = ?", (system_id,))
        return cur.rowcount > 0


# ---------- projects ----------


def list_projects() -> list[dict]:
    """List ordinary projects, excluding those that back a car."""
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT p.id, p.name, p.created_at,
                   (SELECT COUNT(*) FROM messages m
                      JOIN conversations c ON c.id = m.conversation_id
                      WHERE c.project_id = p.id) AS message_count,
                   (SELECT m.created_at FROM messages m
                      JOIN conversations c ON c.id = m.conversation_id
                      WHERE c.project_id = p.id
                       ORDER BY m.id DESC LIMIT 1) AS last_message_at,
                   (SELECT COUNT(*) FROM nodes n
                     WHERE n.project_id = p.id AND n.deleted_at IS NULL) AS node_count
              FROM projects p
             WHERE NOT EXISTS (SELECT 1 FROM cars c WHERE c.project_id = p.id)
             ORDER BY p.id DESC
            """
        ).fetchall()
    return [dict(row) for row in rows]


def get_conversation_id(project_id: int) -> int:
    """Return the project's main conversation, creating one if it is missing."""
    with connect() as conn:
        row = conn.execute(
            "SELECT id FROM conversations WHERE project_id = ?", (project_id,)
        ).fetchone()
        if row:
            return row["id"]
        cur = conn.execute(
            """
            INSERT INTO conversations(project_id, title, created_at)
            VALUES (?, 'Huvudsamtal', ?)
            """,
            (project_id, _now()),
        )
        return cur.lastrowid


def get_project(project_id: int) -> dict | None:
    with connect() as conn:
        project = conn.execute(
            "SELECT id, name, created_at FROM projects WHERE id = ?", (project_id,)
        ).fetchone()
        if not project:
            return None

        data = dict(project)
        data["conversation_id"] = get_conversation_id(project_id)

        notes = conn.execute(
            """
            SELECT id, text, created_at FROM notes
             WHERE project_id = ? ORDER BY id
            """,
            (project_id,),
        ).fetchall()
        messages = conn.execute(
            """
            SELECT id, role, content, created_at, structured_json, committed_node_id
              FROM messages WHERE conversation_id = ? ORDER BY id
            """,
            (data["conversation_id"],),
        ).fetchall()

    data["notes"] = [dict(row) for row in notes]
    parsed_messages = []
    for row in messages:
        item = dict(row)
        raw = item.pop("structured_json", None)
        try:
            item["structured"] = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            item["structured"] = None
        parsed_messages.append(item)
    data["messages"] = parsed_messages
    return data


def delete_project(project_id: int) -> bool:
    with connect() as conn:
        cur = conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
        return cur.rowcount > 0


def add_note(project_id: int, text: str) -> dict:
    text = text.strip()
    if not text:
        raise ValueError("Anteckningen får inte vara tom.")
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO notes(project_id, text, created_at) VALUES (?, ?, ?)",
            (project_id, text, _now()),
        )
        note_id = cur.lastrowid
        row = conn.execute(
            "SELECT id, text, created_at FROM notes WHERE id = ?", (note_id,)
        ).fetchone()
    return dict(row)


def list_notes(project_id: int) -> list[str]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT text FROM notes WHERE project_id = ? ORDER BY id", (project_id,)
        ).fetchall()
    return [row["text"] for row in rows]


def add_message(
    conversation_id: int, role: str, content: str, structured: dict | None = None
) -> dict:
    if role not in {"user", "assistant"}:
        raise ValueError("Okänd roll för meddelandet.")
    content = content.strip()
    if not content:
        raise ValueError("Meddelandet får inte vara tomt.")
    structured_json = (
        json.dumps(structured, ensure_ascii=False) if structured is not None else None
    )

    with connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO messages(conversation_id, role, content, structured_json,
                                 created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (conversation_id, role, content, structured_json, _now()),
        )
        message_id = cur.lastrowid
        row = conn.execute(
            "SELECT id, role, content, structured_json FROM messages WHERE id = ?",
            (message_id,),
        ).fetchone()
    result = dict(row)
    result["structured"] = structured
    return result


def recent_messages(conversation_id: int, limit: int) -> list[dict]:
    """Return the last `limit` messages in chronological order."""
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT role, content FROM messages
             WHERE conversation_id = ?
             ORDER BY id DESC LIMIT ?
            """,
            (conversation_id, limit),
        ).fetchall()
    return [dict(row) for row in reversed(rows)]


def get_message(message_id: int) -> dict | None:
    with connect() as conn:
        row = conn.execute(
            """
            SELECT id, conversation_id, role, content, structured_json,
                   committed_node_id
              FROM messages WHERE id = ?
            """,
            (message_id,),
        ).fetchone()
    if not row:
        return None
    result = dict(row)
    raw = result.pop("structured_json", None)
    try:
        result["structured"] = json.loads(raw) if raw else None
    except json.JSONDecodeError:
        result["structured"] = None
    return result


def mark_message_committed(message_id: int, node_id: int) -> bool:
    with connect() as conn:
        cur = conn.execute(
            "UPDATE messages SET committed_node_id = ? WHERE id = ?",
            (node_id, message_id),
        )
        return cur.rowcount > 0


# ---------- repair tree ----------

NODE_COLUMNS = (
    "id, project_id, parent_id, system_id, title, category, description, "
    "performed_at, mileage_km, cost_sek, created_at, updated_at, deleted_at"
)


def get_node(node_id: int) -> dict | None:
    with connect() as conn:
        row = conn.execute(
            f"SELECT {NODE_COLUMNS} FROM nodes WHERE id = ?", (node_id,)
        ).fetchone()
    return dict(row) if row else None


def _non_negative_int(value, label: str) -> int | None:
    if value is None or value == "":
        return None
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} måste vara ett heltal.") from exc
    if number < 0:
        raise ValueError(f"{label} kan inte vara negativt.")
    return number


def create_node(
    project_id: int,
    title: str,
    description: str,
    *,
    category: str = "",
    performed_at: str = "",
    mileage_km=None,
    cost_sek=None,
    parent_id: int | None = None,
    system_id: int | None = None,
) -> dict:
    """Append one repair event. Never edits history; replies point at a parent."""
    title = str(title).strip()
    description = str(description).strip()
    category = str(category).strip()
    performed_at = str(performed_at).strip() or _now()[:10]
    mileage_km = _non_negative_int(mileage_km, "Mätarställningen")
    cost_sek = _non_negative_int(cost_sek, "Kostnaden")

    if not title:
        raise ValueError("Titeln får inte vara tom.")
    if not description:
        raise ValueError("Beskrivningen får inte vara tom.")
    if not performed_at or len(performed_at) != 10:
        raise ValueError("Datumet måste vara ÅÅÅÅ-MM-DD.")

    with connect() as conn:
        if not conn.execute("SELECT 1 FROM projects WHERE id = ?", (project_id,)).fetchone():
            raise ValueError("Projektet finns inte.")

        if system_id is not None:
            system = conn.execute(
                "SELECT project_id FROM systems WHERE id = ?", (system_id,)
            ).fetchone()
            if not system or system["project_id"] != project_id:
                raise ValueError("Systemet måste tillhöra samma bil/projekt.")

        if parent_id is not None:
            parent = conn.execute(
                "SELECT project_id, parent_id, deleted_at FROM nodes WHERE id = ?",
                (parent_id,),
            ).fetchone()
            if not parent or parent["project_id"] != project_id or parent["deleted_at"]:
                raise ValueError("Föräldern måste vara en aktiv post i samma träd.")
            # Walk upwards to rule out cycles (and runaway depth).
            seen = {parent_id}
            cursor = parent["parent_id"]
            while cursor is not None:
                if cursor in seen or len(seen) > 200:
                    raise ValueError("Trädet får inte innehålla en cykel.")
                seen.add(cursor)
                ancestor = conn.execute(
                    "SELECT parent_id FROM nodes WHERE id = ?", (cursor,)
                ).fetchone()
                cursor = ancestor["parent_id"] if ancestor else None

        cur = conn.execute(
            """
            INSERT INTO nodes(project_id, parent_id, system_id, title, category,
                              description, performed_at, mileage_km, cost_sek,
                              created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                project_id,
                parent_id,
                system_id,
                title,
                category,
                description,
                performed_at,
                mileage_km,
                cost_sek,
                _now(),
                _now(),
            ),
        )
        node_id = cur.lastrowid
        row = conn.execute(
            f"SELECT {NODE_COLUMNS} FROM nodes WHERE id = ?", (node_id,)
        ).fetchone()
    result = dict(row)
    result["attachments"] = []
    return result


def list_nodes(project_id: int) -> list[dict]:
    """Return the whole tree as a flat list; the UI builds the nesting."""
    with connect() as conn:
        rows = conn.execute(
            f"SELECT {NODE_COLUMNS} FROM nodes WHERE project_id = ? ORDER BY id",
            (project_id,),
        ).fetchall()
        nodes = [dict(row) for row in rows]
        for node in nodes:
            node["attachments"] = []

        if nodes:
            placeholders = ",".join("?" for _ in nodes)
            files = conn.execute(
                f"""
                SELECT id, node_id, filename, content_type, size_bytes, created_at
                  FROM attachments
                 WHERE node_id IN ({placeholders})
                 ORDER BY id
                """,
                [node["id"] for node in nodes],
            ).fetchall()
            by_node: dict[int, list[dict]] = {}
            for row in files:
                item = dict(row)
                item["url"] = f"/api/attachments/{item['id']}"
                by_node.setdefault(item["node_id"], []).append(item)
            for node in nodes:
                node["attachments"] = by_node.get(node["id"], [])
    return nodes


def delete_node(node_id: int) -> bool:
    """Soft delete: children and history stay intact."""
    with connect() as conn:
        cur = conn.execute(
            "UPDATE nodes SET deleted_at = ? WHERE id = ? AND deleted_at IS NULL",
            (_now(), node_id),
        )
        return cur.rowcount > 0


def restore_node(node_id: int) -> bool:
    """Undo a soft delete."""
    with connect() as conn:
        cur = conn.execute(
            "UPDATE nodes SET deleted_at = NULL, updated_at = ? "
            "WHERE id = ? AND deleted_at IS NOT NULL",
            (_now(), node_id),
        )
        return cur.rowcount > 0


def update_node(node_id: int, **fields) -> dict | None:
    """Edit a repair while keeping the previous row in node_revisions."""
    allowed = {
        "title", "description", "category", "performed_at", "mileage_km",
        "cost_sek", "parent_id", "system_id",
    }
    with connect() as conn:
        row = conn.execute(
            f"SELECT {NODE_COLUMNS} FROM nodes WHERE id = ?", (node_id,)
        ).fetchone()
        if not row:
            return None
        current = dict(row)
        merged = dict(current)
        for key, value in fields.items():
            if key in allowed:
                merged[key] = value

        title = str(merged["title"] or "").strip()
        description = str(merged["description"] or "").strip()
        category = str(merged["category"] or "").strip()
        performed_at = str(merged["performed_at"] or "").strip() or _now()[:10]
        mileage_km = _non_negative_int(merged["mileage_km"], "Mätarställningen")
        cost_sek = _non_negative_int(merged["cost_sek"], "Kostnaden")
        if not title:
            raise ValueError("Titeln får inte vara tom.")
        if not description:
            raise ValueError("Beskrivningen får inte vara tom.")
        if len(performed_at) != 10:
            raise ValueError("Datumet måste vara ÅÅÅÅ-MM-DD.")

        system_id = merged["system_id"]
        if system_id not in (None, ""):
            try:
                system_id = int(system_id)
            except (TypeError, ValueError) as exc:
                raise ValueError("system_id måste vara ett heltal.") from exc
            system = conn.execute(
                "SELECT project_id FROM systems WHERE id = ?", (system_id,)
            ).fetchone()
            if not system or system["project_id"] != current["project_id"]:
                raise ValueError("Systemet måste tillhöra samma bil/projekt.")
        else:
            system_id = None

        parent_id = merged["parent_id"]
        if parent_id not in (None, ""):
            try:
                parent_id = int(parent_id)
            except (TypeError, ValueError) as exc:
                raise ValueError("parent_id måste vara ett heltal.") from exc
            if parent_id == node_id:
                raise ValueError("En post kan inte vara sin egen förälder.")
            parent = conn.execute(
                "SELECT project_id, parent_id, deleted_at FROM nodes WHERE id = ?",
                (parent_id,),
            ).fetchone()
            if not parent or parent["project_id"] != current["project_id"] or parent["deleted_at"]:
                raise ValueError("Föräldern måste vara en aktiv post i samma träd.")
            seen = {node_id, parent_id}
            cursor = parent["parent_id"]
            while cursor is not None:
                if cursor in seen or len(seen) > 200:
                    raise ValueError("Trädet får inte innehålla en cykel.")
                seen.add(cursor)
                ancestor = conn.execute(
                    "SELECT parent_id FROM nodes WHERE id = ?", (cursor,)
                ).fetchone()
                cursor = ancestor["parent_id"] if ancestor else None
        else:
            parent_id = None

        revision = {
            key: current[key] for key in current if key != "attachments"
        }
        conn.execute(
            "INSERT INTO node_revisions(node_id, data_json, edited_at) VALUES (?, ?, ?)",
            (node_id, json.dumps(revision, ensure_ascii=False), _now()),
        )
        conn.execute(
            """
            UPDATE nodes
               SET title = ?, description = ?, category = ?, performed_at = ?,
                   mileage_km = ?, cost_sek = ?, parent_id = ?, system_id = ?,
                   updated_at = ?
             WHERE id = ?
            """,
            (
                title, description, category, performed_at, mileage_km, cost_sek,
                parent_id, system_id, _now(), node_id,
            ),
        )
        updated = conn.execute(
            f"SELECT {NODE_COLUMNS} FROM nodes WHERE id = ?", (node_id,)
        ).fetchone()
    return dict(updated)


def list_node_revisions(node_id: int) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT id, data_json, edited_at FROM node_revisions
             WHERE node_id = ? ORDER BY id DESC
            """,
            (node_id,),
        ).fetchall()
    result = []
    for row in rows:
        item = {"id": row["id"], "edited_at": row["edited_at"]}
        try:
            item["data"] = json.loads(row["data_json"])
        except json.JSONDecodeError:
            item["data"] = {}
        result.append(item)
    return result


def create_node_from_chat(project_id: int, repair: dict) -> dict:
    """Turn a structured AI reply into an ordinary tree node."""
    if not isinstance(repair, dict):
        raise ValueError("AI:n lämnade ingen reparation att spara.")
    title = str(repair.get("title") or "").strip()
    if not title:
        raise ValueError("Reparationen saknar en titel.")

    system_id = None
    name = repair.get("system")
    if name not in (None, ""):
        with connect() as conn:
            row = conn.execute(
                """
                SELECT id FROM systems
                 WHERE project_id = ? AND lower(name) = lower(?)
                """,
                (project_id, str(name).strip()),
            ).fetchone()
            if row:
                system_id = row["id"]

    return create_node(
        project_id,
        title,
        str(repair.get("description") or title),
        performed_at=str(repair.get("performed_at") or ""),
        mileage_km=repair.get("mileage_km"),
        cost_sek=repair.get("cost_sek"),
        parent_id=repair.get("parent_id"),
        system_id=system_id,
    )


def search(query: str, limit: int = 50) -> dict:
    """Small case-insensitive search across the most useful tables."""
    term = str(query or "").strip()
    if not term:
        return {"projects": [], "notes": [], "nodes": [], "messages": []}
    pattern = f"%{term}%"
    with connect() as conn:
        projects = conn.execute(
            "SELECT id, name FROM projects WHERE name LIKE ? ORDER BY id LIMIT ?",
            (pattern, limit),
        ).fetchall()
        notes = conn.execute(
            """
            SELECT id, project_id, text FROM notes
             WHERE text LIKE ? ORDER BY id DESC LIMIT ?
            """,
            (pattern, limit),
        ).fetchall()
        nodes = conn.execute(
            f"""
            SELECT {NODE_COLUMNS} FROM nodes
             WHERE (title LIKE ? OR description LIKE ?)
             ORDER BY id DESC LIMIT ?
            """,
            (pattern, pattern, limit),
        ).fetchall()
        messages = conn.execute(
            """
            SELECT id, conversation_id, role, content FROM messages
             WHERE content LIKE ? ORDER BY id DESC LIMIT ?
            """,
            (pattern, limit),
        ).fetchall()
    return {
        "projects": [dict(row) for row in projects],
        "notes": [dict(row) for row in notes],
        "nodes": [dict(row) for row in nodes],
        "messages": [dict(row) for row in messages],
    }


def stats(project_id: int) -> dict:
    """Aggregated numbers for the selected car/project."""
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT n.cost_sek, n.mileage_km, n.performed_at,
                   s.name AS system_name, s.color AS system_color
              FROM nodes n
              LEFT JOIN systems s ON s.id = n.system_id
             WHERE n.project_id = ? AND n.deleted_at IS NULL
            """,
            (project_id,),
        ).fetchall()

    by_system: dict[str, dict] = {}
    mileages: list[int] = []
    dates: list[str] = []
    total = 0
    for row in rows:
        cost = row["cost_sek"] or 0
        total += cost
        if row["mileage_km"] is not None:
            mileages.append(row["mileage_km"])
        if row["performed_at"]:
            dates.append(row["performed_at"])
        name = row["system_name"] or "Övrigt"
        group = by_system.setdefault(
            name,
            {
                "name": name,
                "color": row["system_color"] or "#687386",
                "cost_sek": 0,
                "count": 0,
            },
        )
        group["cost_sek"] += cost
        group["count"] += 1

    return {
        "repair_count": len(rows),
        "total_cost_sek": total,
        "min_km": min(mileages) if mileages else None,
        "max_km": max(mileages) if mileages else None,
        "last_performed_at": max(dates) if dates else None,
        "systems": sorted(
            by_system.values(), key=lambda item: -item["cost_sek"]
        ),
    }


def add_attachment(
    node_id: int, filename: str, stored_path: str, content_type: str, size_bytes: int
) -> dict | None:
    with connect() as conn:
        if not conn.execute("SELECT 1 FROM nodes WHERE id = ?", (node_id,)).fetchone():
            return None
        cur = conn.execute(
            """
            INSERT INTO attachments(node_id, filename, stored_path, content_type,
                                    size_bytes, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (node_id, filename, stored_path, content_type, size_bytes, _now()),
        )
        attachment_id = cur.lastrowid
        row = conn.execute(
            """
            SELECT id, node_id, filename, content_type, size_bytes, created_at
              FROM attachments WHERE id = ?
            """,
            (attachment_id,),
        ).fetchone()
    result = dict(row)
    result["url"] = f"/api/attachments/{attachment_id}"
    return result


def get_attachment(attachment_id: int) -> dict | None:
    with connect() as conn:
        row = conn.execute(
            """
            SELECT id, node_id, filename, stored_path, content_type, size_bytes,
                   created_at
              FROM attachments WHERE id = ?
            """,
            (attachment_id,),
        ).fetchone()
    return dict(row) if row else None


def delete_attachment(attachment_id: int) -> str | None:
    """Remove the metadata row and return the file path to clean up."""
    with connect() as conn:
        row = conn.execute(
            "SELECT stored_path FROM attachments WHERE id = ?", (attachment_id,)
        ).fetchone()
        if not row:
            return None
        conn.execute("DELETE FROM attachments WHERE id = ?", (attachment_id,))
    return row["stored_path"]


def attachment_paths_for_project(project_id: int) -> list[str]:
    """All stored files for a project, collected before a cascade delete."""
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT a.stored_path FROM attachments a
              JOIN nodes n ON n.id = a.node_id
             WHERE n.project_id = ?
            """,
            (project_id,),
        ).fetchall()
    return [row["stored_path"] for row in rows]
