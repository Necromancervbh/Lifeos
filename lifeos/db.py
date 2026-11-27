"""SQLite memory: users, chat history, people, facts, journal entries."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import date, timedelta

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id                INTEGER PRIMARY KEY,          -- Telegram user id (= private chat id)
    name              TEXT,
    mode              TEXT NOT NULL DEFAULT 'advisor',
    style             TEXT,                         -- learned texting style
    practice_scenario TEXT,                         -- active roleplay scenario
    practice_start_id INTEGER,                      -- first message id of the roleplay
    nudges            INTEGER NOT NULL DEFAULT 1,   -- friendship reminders on/off
    checkin           INTEGER NOT NULL DEFAULT 0,   -- daily journal check-in on/off
    created_at        TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS messages (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    role       TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content    TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS people (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL REFERENCES users(id),
    name         TEXT NOT NULL,
    birthday     TEXT,                              -- 'MM-DD'
    last_contact TEXT,                              -- 'YYYY-MM-DD'
    last_nudged  TEXT,                              -- 'YYYY-MM-DD'
    created_at   TEXT NOT NULL DEFAULT (date('now')),
    UNIQUE (user_id, name COLLATE NOCASE)
);
CREATE TABLE IF NOT EXISTS facts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    person_id  INTEGER REFERENCES people(id) ON DELETE CASCADE,  -- NULL = fact about the user
    fact       TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS journal (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    day        TEXT NOT NULL,                       -- 'YYYY-MM-DD' in the user's timezone
    entry      TEXT NOT NULL,
    mood       INTEGER NOT NULL CHECK (mood BETWEEN 1 AND 10),
    emotions   TEXT NOT NULL DEFAULT '[]',          -- JSON list
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS usage (
    user_id INTEGER NOT NULL,
    day     TEXT NOT NULL,
    count   INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, day)
);
CREATE INDEX IF NOT EXISTS idx_messages_user ON messages(user_id, id);
CREATE INDEX IF NOT EXISTS idx_journal_user ON journal(user_id, day);
"""

# columns added after the first release; ALTERed into older databases
MIGRATIONS = {
    "users": {
        "style": "TEXT",
        "practice_scenario": "TEXT",
        "practice_start_id": "INTEGER",
        "nudges": "INTEGER NOT NULL DEFAULT 1",
        "checkin": "INTEGER NOT NULL DEFAULT 0",
    },
    "people": {"birthday": "TEXT", "last_contact": "TEXT", "last_nudged": "TEXT"},
}

MODES = ("advisor", "reply", "analyze", "journal", "roleplay")
MAX_FACTS_PER_SUBJECT = 40


@dataclass
class Person:
    id: int
    name: str
    facts: list[str]
    birthday: str | None = None
    last_contact: str | None = None
    last_nudged: str | None = None
    created_at: str | None = None


@dataclass
class JournalEntry:
    day: str
    entry: str
    mood: int
    emotions: list[str]


@dataclass
class UserRow:
    id: int
    name: str | None
    mode: str
    style: str | None
    practice_scenario: str | None
    practice_start_id: int | None
    nudges: bool
    checkin: bool


class Memory:
    def __init__(self, path: str = "lifeos.db"):
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self._migrate()
        self.conn.executescript(SCHEMA)

    def _migrate(self) -> None:
        for table, cols in MIGRATIONS.items():
            existing = {r["name"] for r in self.conn.execute(f"PRAGMA table_info({table})")}
            if not existing:
                continue  # table will be created fresh by SCHEMA
            for col, decl in cols.items():
                if col not in existing:
                    self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
        self.conn.commit()

    # --- users -----------------------------------------------------------
    def ensure_user(self, user_id: int, name: str | None = None) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO users (id, name) VALUES (?, ?) "
                "ON CONFLICT(id) DO UPDATE SET name = COALESCE(excluded.name, users.name)",
                (user_id, name),
            )

    def user(self, user_id: int) -> UserRow | None:
        r = self.conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if r is None:
            return None
        return UserRow(
            r["id"], r["name"], r["mode"], r["style"], r["practice_scenario"],
            r["practice_start_id"], bool(r["nudges"]), bool(r["checkin"]),
        )

    def all_users(self) -> list[UserRow]:
        ids = [r["id"] for r in self.conn.execute("SELECT id FROM users")]
        return [u for i in ids if (u := self.user(i))]

    def get_mode(self, user_id: int) -> str:
        u = self.user(user_id)
        return u.mode if u else "advisor"

    def set_mode(self, user_id: int, mode: str) -> None:
        if mode not in MODES:
            raise ValueError(f"unknown mode: {mode}")
        with self.conn:
            self.conn.execute("UPDATE users SET mode = ? WHERE id = ?", (mode, user_id))

    def set_style(self, user_id: int, style: str | None) -> None:
        with self.conn:
            self.conn.execute("UPDATE users SET style = ? WHERE id = ?", (style, user_id))

    def set_flag(self, user_id: int, flag: str, on: bool) -> None:
        if flag not in ("nudges", "checkin"):
            raise ValueError(flag)
        with self.conn:
            self.conn.execute(f"UPDATE users SET {flag} = ? WHERE id = ?", (int(on), user_id))

    # --- roleplay practice ----------------------------------------------
    def start_practice(self, user_id: int, scenario: str) -> None:
        row = self.conn.execute("SELECT COALESCE(MAX(id), 0) AS m FROM messages").fetchone()
        with self.conn:
            self.conn.execute(
                "UPDATE users SET mode = 'roleplay', practice_scenario = ?, practice_start_id = ? "
                "WHERE id = ?",
                (scenario, row["m"] + 1, user_id),
            )

    def end_practice(self, user_id: int) -> tuple[str | None, list[dict]]:
        """Leave roleplay; return (scenario, transcript)."""
        u = self.user(user_id)
        if u is None or u.practice_scenario is None:
            return None, []
        transcript = self.recent_messages(user_id, limit=200, since_id=u.practice_start_id)
        with self.conn:
            self.conn.execute(
                "UPDATE users SET mode = 'advisor', practice_scenario = NULL, "
                "practice_start_id = NULL WHERE id = ?",
                (user_id,),
            )
        return u.practice_scenario, transcript

    # --- chat history ----------------------------------------------------
    def add_message(self, user_id: int, role: str, content: str) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO messages (user_id, role, content) VALUES (?, ?, ?)",
                (user_id, role, content),
            )

    def recent_messages(self, user_id: int, limit: int = 20, since_id: int | None = None) -> list[dict]:
        rows = self.conn.execute(
            "SELECT role, content FROM messages WHERE user_id = ? AND id >= ? "
            "ORDER BY id DESC LIMIT ?",
            (user_id, since_id or 0, limit),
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
        if not create or not name:
            return None
        with self.conn:
            cur = self.conn.execute("INSERT INTO people (user_id, name) VALUES (?, ?)", (user_id, name))
        return cur.lastrowid

    def add_person(self, user_id: int, name: str) -> int:
        return self._person_id(user_id, name, create=True)

    def add_facts(self, user_id: int, facts: list[str], person: str | None = None) -> int:
        """Store facts about the user (person=None) or a named person. Returns # added."""
        facts = [f.strip() for f in facts if f and f.strip()]
        if not facts:
            return 0
        person_id = self._person_id(user_id, person, create=True) if person else None
        added = 0
        with self.conn:
            for fact in facts:
                exists = self.conn.execute(
                    "SELECT 1 FROM facts WHERE user_id = ? AND person_id IS ? AND fact = ? COLLATE NOCASE",
                    (user_id, person_id, fact),
                ).fetchone()
                if not exists:
                    self.conn.execute(
                        "INSERT INTO facts (user_id, person_id, fact) VALUES (?, ?, ?)",
                        (user_id, person_id, fact),
                    )
                    added += 1
            self.conn.execute(  # keep only the newest facts per subject so prompts stay small
                "DELETE FROM facts WHERE user_id = ? AND person_id IS ? AND id NOT IN ("
                " SELECT id FROM facts WHERE user_id = ? AND person_id IS ? ORDER BY id DESC LIMIT ?)",
                (user_id, person_id, user_id, person_id, MAX_FACTS_PER_SUBJECT),
            )
        return added

    def user_facts(self, user_id: int) -> list[str]:
        rows = self.conn.execute(
            "SELECT fact FROM facts WHERE user_id = ? AND person_id IS NULL ORDER BY id", (user_id,)
        ).fetchall()
        return [r["fact"] for r in rows]

    def _person(self, row: sqlite3.Row) -> Person:
        facts = self.conn.execute(
            "SELECT fact FROM facts WHERE person_id = ? ORDER BY id", (row["id"],)
        ).fetchall()
        return Person(
            row["id"], row["name"], [f["fact"] for f in facts], row["birthday"],
            row["last_contact"], row["last_nudged"], row["created_at"],
        )

    def get_person(self, user_id: int, name: str) -> Person | None:
        row = self.conn.execute(
            "SELECT * FROM people WHERE user_id = ? AND name = ? COLLATE NOCASE", (user_id, name.strip())
        ).fetchone()
        return self._person(row) if row else None

    def list_people(self, user_id: int) -> list[Person]:
        rows = self.conn.execute(
            "SELECT * FROM people WHERE user_id = ? ORDER BY name COLLATE NOCASE", (user_id,)
        ).fetchall()
        return [self._person(r) for r in rows]

    def set_birthday(self, user_id: int, name: str, mm_dd: str) -> None:
        pid = self.add_person(user_id, name)
        with self.conn:
            self.conn.execute("UPDATE people SET birthday = ? WHERE id = ?", (mm_dd, pid))

    def mark_contact(self, user_id: int, name: str, day: date) -> None:
        pid = self.add_person(user_id, name)
        with self.conn:
            self.conn.execute("UPDATE people SET last_contact = ? WHERE id = ?", (day.isoformat(), pid))

    def mark_nudged(self, person_id: int, day: date) -> None:
        with self.conn:
            self.conn.execute("UPDATE people SET last_nudged = ? WHERE id = ?", (day.isoformat(), person_id))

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
            for table in ("facts", "people", "messages", "journal", "usage"):
                self.conn.execute(f"DELETE FROM {table} WHERE user_id = ?", (user_id,))
            self.conn.execute("UPDATE users SET style = NULL WHERE id = ?", (user_id,))

    # --- journal ---------------------------------------------------------
    def add_journal(self, user_id: int, day: date, entry: str, mood: int, emotions: list[str]) -> None:
        mood = max(1, min(10, int(mood)))
        with self.conn:
            self.conn.execute(
                "INSERT INTO journal (user_id, day, entry, mood, emotions) VALUES (?, ?, ?, ?, ?)",
                (user_id, day.isoformat(), entry, mood, json.dumps(emotions)),
            )

    def journal_since(self, user_id: int, since: date) -> list[JournalEntry]:
        rows = self.conn.execute(
            "SELECT day, entry, mood, emotions FROM journal WHERE user_id = ? AND day >= ? ORDER BY id",
            (user_id, since.isoformat()),
        ).fetchall()
        return [JournalEntry(r["day"], r["entry"], r["mood"], json.loads(r["emotions"])) for r in rows]

    def daily_moods(self, user_id: int, since: date) -> dict[str, float]:
        rows = self.conn.execute(
            "SELECT day, AVG(mood) AS m FROM journal WHERE user_id = ? AND day >= ? GROUP BY day",
            (user_id, since.isoformat()),
        ).fetchall()
        return {r["day"]: r["m"] for r in rows}

    def has_journal_on(self, user_id: int, day: date) -> bool:
        return bool(
            self.conn.execute(
                "SELECT 1 FROM journal WHERE user_id = ? AND day = ?", (user_id, day.isoformat())
            ).fetchone()
        )

    # --- usage cap -------------------------------------------------------
    def use(self, user_id: int, day: date, limit: int) -> bool:
        """Count one Claude-powered action. False if the daily limit is reached (0 = unlimited)."""
        row = self.conn.execute(
            "SELECT count FROM usage WHERE user_id = ? AND day = ?", (user_id, day.isoformat())
        ).fetchone()
        if limit and row and row["count"] >= limit:
            return False
        with self.conn:
            self.conn.execute(
                "INSERT INTO usage (user_id, day, count) VALUES (?, ?, 1) "
                "ON CONFLICT(user_id, day) DO UPDATE SET count = count + 1",
                (user_id, day.isoformat()),
            )
        return True

    # --- export ----------------------------------------------------------
    def export(self, user_id: int) -> dict:
        u = self.user(user_id)
        journal = self.conn.execute(
            "SELECT day, entry, mood, emotions FROM journal WHERE user_id = ? ORDER BY id", (user_id,)
        ).fetchall()
        return {
            "name": u.name if u else None,
            "texting_style": u.style if u else None,
            "about_you": self.user_facts(user_id),
            "people": [
                {"name": p.name, "birthday_mm_dd": p.birthday, "last_contact": p.last_contact, "facts": p.facts}
                for p in self.list_people(user_id)
            ],
            "journal": [
                {"day": r["day"], "entry": r["entry"], "mood": r["mood"], "emotions": json.loads(r["emotions"])}
                for r in journal
            ],
            "recent_chat": self.recent_messages(user_id, limit=200),
        }

    # --- context for Claude ---------------------------------------------
    def memory_context(self, user_id: int, today: date | None = None) -> str:
        lines: list[str] = []
        u = self.user(user_id)
        about_user = self.user_facts(user_id)
        if about_user:
            lines.append("About the user:")
            lines += [f"- {f}" for f in about_user]
        if u and u.style:
            lines.append(f"\nThe user's texting style: {u.style}")
        for p in self.list_people(user_id):
            extra = []
            if p.birthday:
                extra.append(f"birthday {p.birthday} (MM-DD)")
            if p.last_contact:
                extra.append(f"last talked {p.last_contact}")
            lines.append(f"\nAbout {p.name}" + (f" ({', '.join(extra)})" if extra else "") + ":")
            lines += [f"- {f}" for f in p.facts] or ["- (no details yet)"]
        if today:
            recent = self.journal_since(user_id, today - timedelta(days=7))
            if recent:
                avg = sum(e.mood for e in recent) / len(recent)
                lines.append(f"\nRecent mood (last 7 days, journal): average {avg:.1f}/10")
        return "\n".join(lines).strip()
