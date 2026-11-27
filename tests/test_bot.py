"""Handler tests with a fake Telegram update and a fake Claude brain."""

from types import SimpleNamespace

from lifeos.bot import LifeOSBot, command_text, parse_birthday, valid_mm_dd
from lifeos.brain import JournalAnalysis, MemoryUpdate, PersonFacts, PracticeFeedback
from lifeos.config import Settings
from lifeos.db import Memory
from lifeos.images import ImageStudio


class FakeMessage:
    def __init__(self, text):
        self.text, self.sent, self.photos = text, [], []
        self.photo, self.document, self.caption = None, None, None

    async def reply_text(self, text):
        self.sent.append(text)

    async def reply_photo(self, photo, caption=None):
        self.photos.append((photo, caption))

    async def reply_document(self, document, filename=None, caption=None):
        self.photos.append((document, filename))


class FakeChat:
    async def send_chat_action(self, action):
        pass


def update_for(text, uid=1):
    msg = FakeMessage(text)
    return SimpleNamespace(
        effective_message=msg, effective_chat=FakeChat(),
        effective_user=SimpleNamespace(id=uid, first_name="Vaibhav"),
    )


class FakeApp:
    instances: list = []

    def __init__(self):
        self.tasks = []
        FakeApp.instances.append(self)

    def create_task(self, coro):
        self.tasks.append(coro)


class FakeBrain:
    def __init__(self):
        self.calls = []

    async def gift_ideas(self, user_facts, person, occasion):
        self.calls.append(("gift", person.name, occasion))
        return "1. a book"

    async def chat(self, mode, memory, history, text, image=None, scenario=None):
        self.calls.append(("chat", mode, scenario, [h["content"] for h in history]))
        return f"[{mode}] reply"

    async def analyze_journal(self, entry):
        return JournalAnalysis(mood=8, emotions=["proud"])

    async def extract_memory(self, memory, user_text, reply):
        return MemoryUpdate(people=[PersonFacts(name="Priya", facts=["Loves chai"], birthday="03-14", talked_today=True)])

    async def practice_feedback(self, scenario, transcript):
        self.calls.append(("feedback", scenario, len(transcript)))
        return PracticeFeedback(score=7, went_well=["clear"], improve=["ask more"], best_line="hey", try_instead="hey!")


import pytest


@pytest.fixture(autouse=True)
def _close_pending_tasks():
    apps = []
    FakeApp.instances = apps
    yield
    for app in apps:
        for coro in app.tasks:
            coro.close()


def make_bot(**kw):
    s = Settings(telegram_token="x", cf_account_id="", cf_api_token="", **kw)
    mem = Memory(":memory:")
    mem.ensure_user(1, "Vaibhav")
    return LifeOSBot(s, mem, FakeBrain(), ImageStudio(s)), SimpleNamespace(application=FakeApp())


def test_helpers():
    assert parse_birthday("14-03") == "03-14" and parse_birthday("1/12") == "12-01"
    assert parse_birthday("31-02") is None and parse_birthday("hello") is None
    assert valid_mm_dd("02-29") and not valid_mm_dd("13-01") and not valid_mm_dd(None)
    assert command_text(update_for("/style\nhaha\nok bro")) == "haha\nok bro"


async def test_chat_stores_history_and_learns_memory():
    bot, ctx = make_bot()
    up = update_for("I like Priya")
    await bot.on_text(up, ctx)
    assert up.effective_message.sent == ["[advisor] reply"]
    assert len(bot.mem.recent_messages(1)) == 2
    await ctx.application.tasks[0]  # background memory extraction
    p = bot.mem.get_person(1, "priya")
    assert p.facts == ["Loves chai"] and p.birthday == "03-14" and p.last_contact


async def test_journal_logs_mood():
    bot, ctx = make_bot()
    up = update_for("/journal aced my exam today")
    await bot.set_mode(up, ctx)
    assert "Logged mood: 8/10 (proud)" in up.effective_message.sent[0]
    assert bot.mem.get_mode(1) == "journal"
    assert bot.mem.journal_since(1, bot.today())[0].mood == 8


async def test_practice_flow_uses_only_session_history():
    bot, ctx = make_bot()
    await bot.on_text(update_for("earlier chat"), ctx)
    await bot.practice(update_for("/practice asking Priya out"), ctx)
    await bot.on_text(update_for("hey, coffee?"), ctx)
    roleplay_call = bot.brain.calls[-1]
    assert roleplay_call[1:3] == ("roleplay", "asking Priya out")
    assert roleplay_call[3] == []  # no pre-practice history leaks into the roleplay
    assert len(ctx.application.tasks) == 1  # no memory extraction during roleplay
    up = update_for("/done")
    await bot.done(up, ctx)
    assert "Score: 7/10" in up.effective_message.sent[0]
    assert bot.brain.calls[-1] == ("feedback", "asking Priya out", 2)
    assert bot.mem.get_mode(1) == "advisor"


async def test_art_without_keys_shows_slot_note():
    bot, ctx = make_bot()
    up = update_for("/art my week")
    await bot.art(up, ctx)
    assert "once Cloudflare" in up.effective_message.sent[0]


async def test_birthday_and_toggles():
    bot, ctx = make_bot()
    await bot.birthday(update_for("/birthday Riya Sharma 05-08"), ctx)
    assert bot.mem.get_person(1, "Riya Sharma").birthday == "08-05"
    up = update_for("/checkin on")
    await bot.checkin(up, ctx)
    assert bot.mem.user(1).checkin


async def test_build_registers_handlers_and_jobs():
    bot, _ = make_bot()
    app = bot.build()
    assert len(app.handlers[0]) == 24
    assert {j.name for j in app.job_queue.jobs()} == {"nudges", "checkins", "weekly"}


async def test_gift_matches_multiword_names_and_occasion():
    bot, ctx = make_bot()
    bot.mem.add_facts(1, ["reads a lot"], person="Riya Sharma")
    bot.mem.add_facts(1, ["x"], person="Riya")
    up = update_for("/gift riya sharma birthday, under 1500")
    await bot.gift(up, ctx)
    assert bot.brain.calls[-1] == ("gift", "Riya Sharma", "birthday, under 1500")
    assert up.effective_message.sent[0].startswith("🎁 Gift ideas for Riya Sharma")
    up = update_for("/gift nobody")
    await bot.gift(up, ctx)
    assert "don't know them" in up.effective_message.sent[0]


async def test_daily_limit_blocks_claude_calls():
    bot, ctx = make_bot(daily_limit=1)
    await bot.on_text(update_for("one"), ctx)
    up = update_for("two")
    await bot.on_text(up, ctx)
    assert "limit" in up.effective_message.sent[0]
    assert len([c for c in bot.brain.calls if c[0] == "chat"]) == 1


async def test_voice_without_keys_and_export():
    bot, ctx = make_bot()
    up = update_for("")
    await bot.on_voice(up, ctx)
    assert "type it out" in up.effective_message.sent[0]
    up = update_for("/export")
    await bot.export(up, ctx)
    doc, name = up.effective_message.photos[0]
    assert name.startswith("lifeos-export-") and b'"about_you"' in doc
