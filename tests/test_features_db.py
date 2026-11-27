import sqlite3
from datetime import date

from lifeos.db import Memory
from lifeos.scheduler import due_nudges

TODAY = date(2026, 11, 27)


def make():
    m = Memory(":memory:")
    m.ensure_user(1, "Vaibhav")
    return m


def test_practice_transcript_only_includes_session():
    m = make()
    m.add_message(1, "user", "before practice")
    m.start_practice(1, "asking Priya out")
    assert m.get_mode(1) == "roleplay"
    m.add_message(1, "user", "hey priya")
    m.add_message(1, "assistant", "oh hi!")
    scenario, transcript = m.end_practice(1)
    assert scenario == "asking Priya out"
    assert [t["content"] for t in transcript] == ["hey priya", "oh hi!"]
    assert m.get_mode(1) == "advisor" and m.end_practice(1) == (None, [])


def test_journal_and_daily_moods():
    m = make()
    m.add_journal(1, TODAY, "great day", 9, ["happy"])
    m.add_journal(1, TODAY, "then a fight", 3, ["sad"])
    m.add_journal(1, date(2026, 11, 1), "old", 5, [])
    assert m.daily_moods(1, date(2026, 11, 20)) == {"2026-11-27": 6.0}
    assert m.has_journal_on(1, TODAY) and not m.has_journal_on(1, date(2026, 11, 26))
    assert [e.entry for e in m.journal_since(1, date(2026, 11, 20))] == ["great day", "then a fight"]
    assert "average 6.0/10" in m.memory_context(1, TODAY)


def test_style_and_flags():
    m = make()
    m.set_style(1, "short lowercase hinglish")
    m.set_flag(1, "checkin", True)
    u = m.user(1)
    assert u.style == "short lowercase hinglish" and u.checkin and u.nudges
    assert "short lowercase hinglish" in m.memory_context(1)
    m.forget_everything(1)
    assert m.user(1).style is None


def test_due_nudges_birthdays_and_quiet_people():
    m = make()
    m.set_birthday(1, "Priya", "11-27")
    m.set_birthday(1, "Aman", "11-28")
    m.mark_contact(1, "Rahul", date(2026, 10, 1))   # 57 days ago
    m.mark_contact(1, "Neha", date(2026, 11, 20))   # recent
    nudges = due_nudges(m, 1, TODAY, after_days=14)
    reasons = [n.reason for n in nudges]
    assert reasons[0] == "It's Priya's birthday today! 🎂"
    assert "Aman's birthday is tomorrow" in reasons[1]
    assert "Rahul in 57 days" in reasons[2]
    assert not any("Neha" in r for r in reasons)

    rahul = m.get_person(1, "Rahul")
    m.mark_nudged(rahul.id, TODAY)
    assert not any(n.person.name == "Rahul" for n in due_nudges(m, 1, TODAY, 14))
    # nudged recently -> not again for 14 days
    assert not any(n.person.name == "Rahul" for n in due_nudges(m, 1, date(2026, 12, 3), 14))
    assert any(n.person.name == "Rahul" for n in due_nudges(m, 1, date(2026, 12, 12), 14))


def test_migrates_old_database(tmp_path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT, mode TEXT NOT NULL DEFAULT 'advisor',
                            created_at TEXT NOT NULL DEFAULT (datetime('now')));
        CREATE TABLE people (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, name TEXT NOT NULL,
                             created_at TEXT NOT NULL DEFAULT (datetime('now')), UNIQUE (user_id, name COLLATE NOCASE));
        INSERT INTO users (id, name) VALUES (1, 'Old');
        INSERT INTO people (user_id, name) VALUES (1, 'Priya');
    """)
    conn.commit()
    conn.close()
    m = Memory(str(path))
    m.set_birthday(1, "Priya", "03-14")
    assert m.get_person(1, "priya").birthday == "03-14"
    assert m.user(1).nudges is True
