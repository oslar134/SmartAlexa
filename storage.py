"""SQLite storage for projects, conversations, messages and notes.

Uses only Python's built-in sqlite3 module. A fresh connection is opened per
operation so the code is safe with the threaded HTTP server.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from config import DB_PATH


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def connect():
    """Yield a connection that commits on success and rolls back on error."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    """Create the tables if they don't exist yet."""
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

            CREATE INDEX IF NOT EXISTS idx_messages_conversation
                ON messages(conversation_id, id);
            CREATE INDEX IF NOT EXISTS idx_notes_project
                ON notes(project_id, id);
            """
        )


def create_project(name: str) -> dict:
    name = name.strip()
    if not name:
        raise ValueError("Projektnamnet får inte vara tomt.")

    with connect() as conn:
        exists = conn.execute(
            "SELECT 1 FROM projects WHERE name = ?", (name,)
        ).fetchone()
        if exists:
            raise ValueError("Det finns redan ett projekt med det namnet.")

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
    return get_project(project_id)


def list_projects() -> list[dict]:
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
                      ORDER BY m.id DESC LIMIT 1) AS last_message_at
              FROM projects p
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
            SELECT id, role, content, created_at FROM messages
             WHERE conversation_id = ? ORDER BY id
            """,
            (data["conversation_id"],),
        ).fetchall()

    data["notes"] = [dict(row) for row in notes]
    data["messages"] = [dict(row) for row in messages]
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


def add_message(conversation_id: int, role: str, content: str) -> dict:
    if role not in {"user", "assistant"}:
        raise ValueError("Okänd roll för meddelandet.")
    content = content.strip()
    if not content:
        raise ValueError("Meddelandet får inte vara tomt.")

    with connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO messages(conversation_id, role, content, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (conversation_id, role, content, _now()),
        )
        message_id = cur.lastrowid
        row = conn.execute(
            "SELECT id, role, content, created_at FROM messages WHERE id = ?",
            (message_id,),
        ).fetchone()
    return dict(row)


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
