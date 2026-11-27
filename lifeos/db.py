"""SQLite memory: users, chat history, people they talk about, and remembered facts."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id         INTEGER PRIMARY KEY,          -- Telegram user id
    name       TEXT,
    mode       TEXT NOT NULL DEFAULT 'advisor',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS messages (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    role       TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content    TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS people (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    name       TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (user_id, name COLLATE NOCASE)
);
CREATE TABLE IF NOT EXISTS facts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    person_id  INTEGER REFERENCES people(id) ON DELETE CASCADE,  -- NULL = fact about the user
    fact       TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (user_id, person_id, fact COLLATE NOCASE)
);
"""

MODES = ("advisor", "reply", "analyze")
MAX_FACTS_PER_SUBJECT = 40


@dataclass
class Person:
    id: int
    name: str
    facts: list[str]


class Memory:
    def __init__(self, path: str = "lifeos.db"):
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA)

    # --- users -----------------------------------------------------------
    def ensure_user(self, user_id: int, name: str | None = None) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO users (id, name) VALUES (?, ?) "
                "ON CONFLICT(id) DO UPDATE SET name = COALESCE(excluded.name, users.name)",
                (user_id, name),
            )

    def get_mode(self, user_id: int) -> str:
        row = self.conn.execute("SELECT mode FROM users WHERE id = ?", (user_id,)).fetchone()
        return row["mode"] if row else "advisor"

    def set_mode(self, user_id: int, mode: str) -> None:
        if mode not in MODES:
            raise ValueError(f"unknown mode: {mode}")
        with self.conn:
            self.conn.execute("UPDATE users SET mode = ? WHERE id = ?", (mode, user_id))

    # --- chat history ----------------------------------------------------
    def add_message(self, user_id: int, role: str, content: str) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO messages (user_id, role, content) VALUES (?, ?, ?)",
                (user_id, role, content),
            )

    def recent_messages(self, user_id: int, limit: int = 20) -> list[dict]:
        rows = self.conn.execute(
            "SELECT role, content FROM messages WHERE user_id = ? ORDER BY id DESC LIMIT ?",
            (user_id, limit),
        ).fetchall()
        return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]

    def clear_history(self, user_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM messages WHERE user_id = ?", (user_id,))

    # --- people & facts --------------------------------------------------
    def _person_id(self, user_id: int, name: str, create: bool) -> int | None:
        name = name.strip()
        row = self.conn.execute(
            "SELECT id FROM people WHERE user_id = ? AND name = ? COLLATE NOCASE", (user_id, name)
        ).fetchone()
        if row:
            return row["id"]
        if not create:
            return None
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO people (user_id, name) VALUES (?, ?)", (user_id, name)
            )
        return cur.lastrowid

    def add_facts(self, user_id: int, facts: list[str], person: str | None = None) -> int:
        """Store facts about the user (person=None) or about a named person. Returns # added."""
        facts = [f.strip() for f in facts if f and f.strip()]
        if not facts:
            return 0
        person_id = self._person_id(user_id, person, create=True) if person else None
        added = 0
        with self.conn:
            for fact in facts:
                exists = self.conn.execute(
                    "SELECT 1 FROM facts WHERE user_id = ? AND person_id IS ? "
                    "AND fact = ? COLLATE NOCASE",
                    (user_id, person_id, fact),
                ).fetchone()
                if not exists:
                    self.conn.execute(
                        "INSERT INTO facts (user_id, person_id, fact) VALUES (?, ?, ?)",
                        (user_id, person_id, fact),
                    )
                    added += 1
            # keep only the newest facts per subject so prompts stay small
            self.conn.execute(
                "DELETE FROM facts WHERE user_id = ? AND person_id IS ? AND id NOT IN ("
                " SELECT id FROM facts WHERE user_id = ? AND person_id IS ? "
                " ORDER BY id DESC LIMIT ?)",
                (user_id, person_id, user_id, person_id, MAX_FACTS_PER_SUBJECT),
            )
        return added

    def user_facts(self, user_id: int) -> list[str]:
        rows = self.conn.execute(
            "SELECT fact FROM facts WHERE user_id = ? AND person_id IS NULL ORDER BY id",
            (user_id,),
        ).fetchall()
        return [r["fact"] for r in rows]

    def get_person(self, user_id: int, name: str) -> Person | None:
        pid = self._person_id(user_id, name, create=False)
        if pid is None:
            return None
        row = self.conn.execute("SELECT name FROM people WHERE id = ?", (pid,)).fetchone()
        facts = self.conn.execute(
            "SELECT fact FROM facts WHERE person_id = ? ORDER BY id", (pid,)
        ).fetchall()
        return Person(pid, row["name"], [f["fact"] for f in facts])

    def list_people(self, user_id: int) -> list[Person]:
        rows = self.conn.execute(
            "SELECT name FROM people WHERE user_id = ? ORDER BY name COLLATE NOCASE", (user_id,)
        ).fetchall()
        return [p for r in rows if (p := self.get_person(user_id, r["name"]))]

    def forget_person(self, user_id: int, name: str) -> bool:
        pid = self._person_id(user_id, name, create=False)
        if pid is None:
            return False
        with self.conn:
            self.conn.execute("DELETE FROM facts WHERE person_id = ?", (pid,))
            self.conn.execute("DELETE FROM people WHERE id = ?", (pid,))
        return True

    def forget_everything(self, user_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM facts WHERE user_id = ?", (user_id,))
            self.conn.execute("DELETE FROM people WHERE user_id = ?", (user_id,))
            self.conn.execute("DELETE FROM messages WHERE user_id = ?", (user_id,))

    def memory_context(self, user_id: int) -> str:
        """Plain-text summary of everything remembered, injected into Claude's system prompt."""
        lines: list[str] = []
        about_user = self.user_facts(user_id)
        if about_user:
            lines.append("About the user:")
            lines += [f"- {f}" for f in about_user]
        for p in self.list_people(user_id):
            lines.append(f"\nAbout {p.name}:")
            lines += [f"- {f}" for f in p.facts] or ["- (no details yet)"]
        return "\n".join(lines).strip()
