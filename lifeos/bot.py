"""Telegram bot: commands, text and screenshot handling."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import date, datetime, timedelta

from telegram import Bot, Update
from telegram.constants import ChatAction
from telegram.ext import (
    Application,
    ApplicationHandlerStop,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    TypeHandler,
    filters,
)

from . import cards
from .brain import Brain
from .config import Settings
from .db import Memory
from .images import ART_OFF_NOTE, ImageStudio
from .scheduler import Jobs
from .voice import VOICE_OFF_NOTE, Transcriber

log = logging.getLogger(__name__)
TELEGRAM_LIMIT = 4000
CAPTION_LIMIT = 1000

HELP = """\
Hey, I'm LifeOS 👋 your personal relationship and social coach.
Just talk to me about anything: a crush, a fight with a friend, what to text back.

💬 Modes
/advisor - talk through a situation (default)
/reply - send a message or screenshot, get 3 replies
/analyze - send chat screenshots, I'll read the vibe
/journal - journal your day (or /journal <entry>)

🎭 Practice
/practice <scenario> - I roleplay the other person
/done - end practice and get your score

🗂️ Memory
/people  /me - what I remember
/style <paste a few of your own messages> - I learn to sound like you
/forget <name>  /forgetme  /reset

💌 Friendship Keeper
/birthday <name> <DD-MM>
/talked <name> - log that you caught up
/nudges on|off - reminders to stay in touch

📈 Mood Mirror
/mood - your mood chart
/week - weekly recap
/checkin on|off - evening check-in

🎉 Fun
/card <name> - compatibility card
/date <name> - date ideas
/gift <name> [occasion, budget] - gift ideas
/art <idea> - AI artwork
🎙️ Voice notes work too

🔒 /export - download everything I know about you

I suggest, you decide: you always send your own messages. 💛"""

MODE_LABELS = {
    "advisor": "🧠 Advisor mode. Tell me what's going on.",
    "reply": "💬 Reply Helper mode. Paste a message or send a screenshot.",
    "analyze": "🔍 Chat Analyzer mode. Send me screenshots of the chat.",
    "journal": "📓 Journal mode. Tell me about your day; I'll log your mood.",
}


def split_message(text: str, limit: int = TELEGRAM_LIMIT) -> list[str]:
    """Split long replies on paragraph/line boundaries to fit Telegram's limit."""
    chunks: list[str] = []
    while len(text) > limit:
        cut = text.rfind("\n\n", 0, limit)
        if cut < limit // 2:
            cut = text.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = limit
        chunks.append(text[:cut].rstrip())
        text = text[cut:].lstrip()
    if text:
        chunks.append(text)
    return chunks


def command_text(update: Update) -> str:
    """Everything after the /command, keeping newlines."""
    parts = (update.effective_message.text or "").split(maxsplit=1)
    return parts[1].strip() if len(parts) > 1 else ""


def parse_birthday(raw: str) -> str | None:
    """'25-12', '25/12', '25.12' -> '12-25' (MM-DD); None if invalid."""
    m = re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})", raw.strip())
    if not m:
        return None
    day, month = int(m[1]), int(m[2])
    try:
        date(2024, month, day)  # leap year so 29-02 is valid
    except ValueError:
        return None
    return f"{month:02d}-{day:02d}"


def valid_mm_dd(value: str | None) -> bool:
    if not value or not re.fullmatch(r"\d{2}-\d{2}", value):
        return False
    try:
        date(2024, int(value[:2]), int(value[3:]))
        return True
    except ValueError:
        return False


class LifeOSBot:
    def __init__(
        self,
        settings: Settings,
        memory: Memory,
        brain: Brain,
        studio: ImageStudio | None = None,
        transcriber: Transcriber | None = None,
    ):
        self.s, self.mem, self.brain = settings, memory, brain
        self.studio = studio or ImageStudio(settings)
        self.transcriber = transcriber or Transcriber(settings)
        self.jobs = Jobs(self)

    def today(self) -> date:
        return datetime.now(self.s.tz).date()

    # --- plumbing --------------------------------------------------------
    async def gate(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        user = update.effective_user
        if user is None or not self.s.is_allowed(user.id):
            if update.effective_message:
                await update.effective_message.reply_text("Sorry, this LifeOS bot is private.")
            raise ApplicationHandlerStop
        self.mem.ensure_user(user.id, user.first_name)

    async def _budget(self, update: Update) -> bool:
        """Count a Claude-powered action against the daily cap."""
        if self.mem.use(update.effective_user.id, self.today(), self.s.daily_limit):
            return True
        await update.effective_message.reply_text(
            "You've hit today's LifeOS limit 🔋 (it keeps API costs in check). See you tomorrow!"
        )
        return False

    @staticmethod
    async def _say(update: Update, text: str) -> None:
        for chunk in split_message(text):
            await update.effective_message.reply_text(chunk)

    async def _photo(self, update: Update, image: bytes, caption: str) -> None:
        if len(caption) <= CAPTION_LIMIT:
            await update.effective_message.reply_photo(image, caption=caption)
        else:
            await update.effective_message.reply_photo(image)
            await self._say(update, caption)

    async def remember(self, user_id: int, memory: str, user_text: str, reply: str) -> None:
        try:
            upd = await self.brain.extract_memory(memory, user_text, reply)
            self.mem.add_facts(user_id, upd.about_user)
            for p in upd.people:
                if not p.name.strip():
                    continue
                self.mem.add_facts(user_id, p.facts, person=p.name)
                if valid_mm_dd(p.birthday):
                    self.mem.set_birthday(user_id, p.name, p.birthday)
                if p.talked_today:
                    self.mem.mark_contact(user_id, p.name, self.today())
        except Exception:  # memory is best-effort; never break the chat
            log.exception("memory extraction failed")

    async def _respond(self, update: Update, context, text: str, image: bytes | None) -> None:
        if not await self._budget(update):
            return
        uid = update.effective_user.id
        user = self.mem.user(uid)
        await update.effective_chat.send_chat_action(ChatAction.TYPING)
        memory = self.mem.memory_context(uid, self.today())
        roleplay = user.mode == "roleplay"
        history = (
            self.mem.recent_messages(uid, limit=60, since_id=user.practice_start_id)
            if roleplay else self.mem.recent_messages(uid)
        )
        try:
            chat = self.brain.chat(user.mode, memory, history, text, image, user.practice_scenario)
            if user.mode == "journal" and text:
                reply, analysis = await asyncio.gather(chat, self.brain.analyze_journal(text))
                self.mem.add_journal(uid, self.today(), text, analysis.mood, analysis.emotions)
                feel = f" ({', '.join(analysis.emotions)})" if analysis.emotions else ""
                reply += f"\n\n📈 Logged mood: {analysis.mood}/10{feel}"
            else:
                reply = await chat
        except Exception:
            log.exception("chat failed")
            await update.effective_message.reply_text("Something went wrong on my side 😵 Try again in a moment.")
            return

        stored = f"[sent a screenshot] {text}".strip() if image else text
        self.mem.add_message(uid, "user", stored)
        self.mem.add_message(uid, "assistant", reply)
        await self._say(update, reply)
        if not roleplay:  # roleplay is fiction; don't learn "facts" from it
            context.application.create_task(self.remember(uid, memory, stored, reply))

    # --- basics & modes --------------------------------------------------
    async def start(self, update: Update, context) -> None:
        await self._say(update, HELP)

    async def set_mode(self, update: Update, context) -> None:
        uid = update.effective_user.id
        mode = update.effective_message.text.split()[0].lstrip("/").split("@")[0]
        if self.mem.get_mode(uid) == "roleplay":
            self.mem.end_practice(uid)
        if mode == "journal" and (entry := command_text(update)):
            self.mem.set_mode(uid, "journal")
            await self._respond(update, context, entry, None)
            return
        self.mem.set_mode(uid, mode)
        await update.effective_message.reply_text(MODE_LABELS[mode])

    # --- roleplay practice -----------------------------------------------
    async def practice(self, update: Update, context) -> None:
        scenario = command_text(update)
        if not scenario:
            await self._say(update, (
                "What do you want to practise? Examples:\n"
                "/practice asking my classmate Priya out for coffee\n"
                "/practice telling my friend he hurt me by ditching my birthday\n"
                "/practice salary negotiation with my manager\n"
                "/practice HR round of a campus interview"
            ))
            return
        self.mem.start_practice(update.effective_user.id, scenario)
        await self._say(update, (
            f"🎭 Practice started: {scenario}\n\n"
            "I'm in character now. Send your first message like it's the real thing.\n"
            "When you're done, send /done for your score and feedback."
        ))

    async def done(self, update: Update, context) -> None:
        uid = update.effective_user.id
        scenario, transcript = self.mem.end_practice(uid)
        if scenario is None:
            await update.effective_message.reply_text("You're not in a practice session. Start one with /practice <scenario>.")
            return
        if not any(m["role"] == "user" for m in transcript):
            await update.effective_message.reply_text("Practice ended. You didn't send anything, so no score this time!")
            return
        if not await self._budget(update):
            return
        await update.effective_chat.send_chat_action(ChatAction.TYPING)
        try:
            fb = await self.brain.practice_feedback(scenario, transcript)
        except Exception:
            log.exception("feedback failed")
            await update.effective_message.reply_text("Practice ended, but I couldn't score it right now.")
            return
        lines = [f"🎭 Practice complete: {scenario}", f"\n⭐ Score: {fb.score}/10", "\n✅ What went well:"]
        lines += [f"• {x}" for x in fb.went_well]
        lines += ["\n🔧 Work on:"] + [f"• {x}" for x in fb.improve]
        lines += [f"\n💎 Best line: “{fb.best_line}”", f"\n✍️ Try instead: “{fb.try_instead}”",
                  "\nBack in advisor mode. /practice again any time!"]
        await self._say(update, "\n".join(lines))

    # --- memory ----------------------------------------------------------
    async def people(self, update: Update, context) -> None:
        people = self.mem.list_people(update.effective_user.id)
        if not people:
            await update.effective_message.reply_text("I don't know anyone in your life yet. Tell me about them!")
            return
        lines = []
        for p in people:
            meta = []
            if p.birthday:
                meta.append(f"🎂 {p.birthday[3:]}-{p.birthday[:2]}")
            if p.last_contact:
                meta.append(f"last talked {p.last_contact}")
            lines.append(f"👤 {p.name}" + (f"  ({', '.join(meta)})" if meta else ""))
            lines += [f"  • {f}" for f in p.facts[-6:]]
        await self._say(update, "\n".join(lines))

    async def me(self, update: Update, context) -> None:
        uid = update.effective_user.id
        facts = self.mem.user_facts(uid)
        style = self.mem.user(uid).style
        text = "\n".join(f"• {f}" for f in facts) if facts else "I'm still getting to know you."
        if style:
            text += f"\n\n✍️ Your texting style: {style}"
        await self._say(update, text)

    async def style(self, update: Update, context) -> None:
        uid = update.effective_user.id
        samples = command_text(update)
        if samples.lower() == "reset":
            self.mem.set_style(uid, None)
            await update.effective_message.reply_text("Style forgotten.")
            return
        if len(samples) < 40:
            current = self.mem.user(uid).style
            await self._say(update, (
                (f"✍️ Your current style: {current}\n\n" if current else "")
                + "Paste 5-10 messages you've actually sent (any chat) after /style, one per line, "
                "and I'll learn to write suggestions that sound like you.\n\n"
                "Example:\n/style\nhaha no way 😂\nbro i'm literally outside\nkal milte hai then"
            ))
            return
        if not await self._budget(update):
            return
        await update.effective_chat.send_chat_action(ChatAction.TYPING)
        try:
            style = await self.brain.learn_style(samples)
        except Exception:
            log.exception("style failed")
            await update.effective_message.reply_text("Couldn't read your style right now, try again?")
            return
        self.mem.set_style(uid, style)
        await self._say(update, f"Got it ✍️ Here's how you text:\n{style}\n\nReply suggestions will sound like this now.")

    async def forget(self, update: Update, context) -> None:
        name = command_text(update)
        if not name:
            await update.effective_message.reply_text("Who should I forget? e.g. /forget Priya")
            return
        ok = self.mem.forget_person(update.effective_user.id, name)
        await update.effective_message.reply_text(
            f"Done, I've forgotten {name}." if ok else f"I don't have anyone called {name}."
        )

    async def forget_me(self, update: Update, context) -> None:
        self.mem.forget_everything(update.effective_user.id)
        await update.effective_message.reply_text("All wiped: memories, journal and chat. Fresh start 🌱")

    async def reset(self, update: Update, context) -> None:
        self.mem.clear_history(update.effective_user.id)
        await update.effective_message.reply_text("Chat cleared. I still remember the important stuff.")

    # --- friendship keeper -----------------------------------------------
    async def birthday(self, update: Update, context) -> None:
        args = command_text(update).rsplit(maxsplit=1)
        mm_dd = parse_birthday(args[1]) if len(args) == 2 else None
        if mm_dd is None:
            await update.effective_message.reply_text("Usage: /birthday <name> <DD-MM>, e.g. /birthday Priya 14-03")
            return
        self.mem.set_birthday(update.effective_user.id, args[0], mm_dd)
        await update.effective_message.reply_text(f"🎂 Saved! I'll remind you the day before {args[0]}'s birthday.")

    async def talked(self, update: Update, context) -> None:
        name = command_text(update)
        if not name:
            await update.effective_message.reply_text("Who did you talk to? e.g. /talked Rahul")
            return
        self.mem.mark_contact(update.effective_user.id, name, self.today())
        await update.effective_message.reply_text(f"Nice, logged that you caught up with {name} 🤝")

    async def _toggle(self, update: Update, flag: str, on_text: str, off_text: str) -> None:
        arg = command_text(update).lower()
        if arg not in ("on", "off"):
            state = getattr(self.mem.user(update.effective_user.id), flag)
            await update.effective_message.reply_text(f"Currently {'on' if state else 'off'}. Use /{flag} on or /{flag} off.")
            return
        self.mem.set_flag(update.effective_user.id, flag, arg == "on")
        await update.effective_message.reply_text(on_text if arg == "on" else off_text)

    async def nudges(self, update: Update, context) -> None:
        await self._toggle(
            update, "nudges",
            f"💌 Nudges on. Around {self.s.nudge_hour}:00 I'll remind you about birthdays and people you haven't talked to in a while.",
            "Nudges paused.",
        )

    async def checkin(self, update: Update, context) -> None:
        await self._toggle(
            update, "checkin",
            f"🌙 Check-ins on. I'll ask about your day around {self.s.checkin_hour}:00, and send a weekly recap on Sundays.",
            "Check-ins off.",
        )

    # --- mood mirror -----------------------------------------------------
    async def mood(self, update: Update, context) -> None:
        uid, today = update.effective_user.id, self.today()
        moods = self.mem.daily_moods(uid, today - timedelta(days=29))
        if not moods:
            await update.effective_message.reply_text("No journal entries yet. Try /journal <how your day went>.")
            return
        chart = cards.mood_chart(moods, today)
        await self._photo(update, chart, "📈 Your Mood Mirror. /week for a recap.")

    async def send_weekly(self, bot: Bot, user_id: int, auto: bool = False) -> bool:
        today = self.today()
        entries = self.mem.journal_since(user_id, today - timedelta(days=6))
        if len(entries) < (3 if auto else 1):
            if not auto:
                await bot.send_message(user_id, "No journal entries this week yet. Try /journal <how your day went>.")
            return False
        recap = await self.brain.weekly_recap(entries)
        art = await self.studio.create(recap.art_prompt)
        chart = cards.mood_chart(self.mem.daily_moods(user_id, today - timedelta(days=6)), today, days=7)
        await bot.send_photo(user_id, chart)
        for chunk in split_message(f"🪞 Your week\n\n{recap.recap}"):
            await bot.send_message(user_id, chunk)
        if art:
            await bot.send_photo(user_id, art, caption="🎨 Your week, as art")
        return True

    async def week(self, update: Update, context) -> None:
        if not await self._budget(update):
            return
        await update.effective_chat.send_chat_action(ChatAction.TYPING)
        try:
            await self.send_weekly(context.bot, update.effective_user.id)
        except Exception:
            log.exception("weekly failed")
            await update.effective_message.reply_text("Couldn't make your recap right now, try again?")

    # --- fun -------------------------------------------------------------
    async def _person_arg(self, update: Update, usage: str):
        name = command_text(update)
        person = self.mem.get_person(update.effective_user.id, name) if name else None
        if person is None:
            await update.effective_message.reply_text(
                ("I don't know them yet. Tell me about them first!\n" if name else "") + f"Usage: {usage}"
            )
        return person

    async def card(self, update: Update, context) -> None:
        uid = update.effective_user.id
        person = await self._person_arg(update, "/card <name>, e.g. /card Priya")
        if person is None or not await self._budget(update):
            return
        await update.effective_chat.send_chat_action(ChatAction.UPLOAD_PHOTO)
        me = update.effective_user.first_name or "You"
        try:
            c = await self.brain.compatibility(me, self.mem.user_facts(uid), person)
            background = await self.studio.create(c.art_prompt)  # None -> gradient
            png = cards.compatibility_card(me, person.name, c.score, c.vibe, c.strengths, c.tip, background)
        except Exception:
            log.exception("card failed")
            await update.effective_message.reply_text("Couldn't make the card right now, try again?")
            return
        await self._photo(update, png, f"{c.vibe}\n\nTip: {c.tip}")

    async def date(self, update: Update, context) -> None:
        uid = update.effective_user.id
        person = await self._person_arg(update, "/date <name>, e.g. /date Priya")
        if person is None or not await self._budget(update):
            return
        await update.effective_chat.send_chat_action(ChatAction.TYPING)
        try:
            plan = await self.brain.plan_date(self.mem.user_facts(uid), person)
        except Exception:
            log.exception("date failed")
            await update.effective_message.reply_text("Couldn't plan right now, try again?")
            return
        text = f"💡 Ideas for you & {person.name}\n\n{plan.ideas}"
        art = await self.studio.create(plan.art_prompt)
        if art:
            await self._photo(update, art, text)
        else:
            await self._say(update, text)

    async def gift(self, update: Update, context) -> None:
        uid = update.effective_user.id
        raw = command_text(update)
        # longest known name at the start wins: "/gift Riya Sharma birthday under 1000"
        person, occasion = None, ""
        for p in sorted(self.mem.list_people(uid), key=lambda p: -len(p.name)):
            if raw.lower() == p.name.lower() or raw.lower().startswith(p.name.lower() + " "):
                person, occasion = p, raw[len(p.name):].strip(" ,")
                break
        if person is None:
            await update.effective_message.reply_text(
                ("I don't know them yet. Tell me about them first!\n" if raw else "")
                + "Usage: /gift <name> [occasion, budget], e.g. /gift Priya birthday under ₹1500"
            )
            return
        if not await self._budget(update):
            return
        await update.effective_chat.send_chat_action(ChatAction.TYPING)
        try:
            ideas = await self.brain.gift_ideas(self.mem.user_facts(uid), person, occasion)
        except Exception:
            log.exception("gift failed")
            await update.effective_message.reply_text("Couldn't think of gifts right now, try again?")
            return
        await self._say(update, f"🎁 Gift ideas for {person.name}\n\n{ideas}")

    async def export(self, update: Update, context) -> None:
        data = json.dumps(self.mem.export(update.effective_user.id), ensure_ascii=False, indent=2)
        await update.effective_message.reply_document(
            data.encode(), filename=f"lifeos-export-{self.today().isoformat()}.json",
            caption="🔒 Everything LifeOS knows about you. /forgetme deletes it all.",
        )

    async def art(self, update: Update, context) -> None:
        request = command_text(update)
        if not request:
            await update.effective_message.reply_text("What should I paint? e.g. /art my week as a painting")
            return
        if not self.studio.enabled:
            await update.effective_message.reply_text(ART_OFF_NOTE)
            return
        if not await self._budget(update):
            return
        await update.effective_chat.send_chat_action(ChatAction.UPLOAD_PHOTO)
        try:
            prompt = await self.brain.art_prompt(request, self.mem.memory_context(update.effective_user.id))
        except Exception:
            log.exception("art prompt failed")
            prompt = request
        image = await self.studio.create(prompt)
        if image is None:
            await update.effective_message.reply_text("The paintbrush slipped 🎨 Try again in a bit.")
            return
        await self._photo(update, image, f"🎨 {request}")

    # --- messages --------------------------------------------------------
    async def on_text(self, update: Update, context) -> None:
        await self._respond(update, context, update.effective_message.text, None)

    async def on_voice(self, update: Update, context) -> None:
        if not self.transcriber.enabled:
            await update.effective_message.reply_text(VOICE_OFF_NOTE)
            return
        msg = update.effective_message
        await update.effective_chat.send_chat_action(ChatAction.TYPING)
        audio = msg.voice or msg.audio
        data = bytes(await (await audio.get_file()).download_as_bytearray())
        text = await self.transcriber.transcribe(data)
        if not text:
            await msg.reply_text("I couldn't make that out 🙉 Could you try again or type it?")
            return
        await msg.reply_text(f"🎙️ “{text}”")
        await self._respond(update, context, text, None)

    async def on_image(self, update: Update, context) -> None:
        msg = update.effective_message
        tg_file = await (msg.photo[-1].get_file() if msg.photo else msg.document.get_file())
        data = bytes(await tg_file.download_as_bytearray())
        await self._respond(update, context, msg.caption or "", data)

    # --- wiring ----------------------------------------------------------
    @staticmethod
    async def _post_init(app: Application) -> None:
        """Populate Telegram's '/' command menu."""
        await app.bot.set_my_commands([
            ("advisor", "Talk through a situation"),
            ("reply", "Get 3 reply suggestions"),
            ("analyze", "Read the vibe of a chat"),
            ("journal", "Journal your day"),
            ("practice", "Roleplay a hard conversation"),
            ("done", "End practice and get scored"),
            ("people", "Who I remember"),
            ("style", "Teach me how you text"),
            ("birthday", "Save a birthday"),
            ("talked", "Log that you caught up"),
            ("mood", "Your mood chart"),
            ("week", "Weekly recap"),
            ("card", "Compatibility card"),
            ("date", "Date ideas"),
            ("gift", "Gift ideas"),
            ("art", "AI artwork"),
            ("export", "Download your data"),
            ("help", "Everything I can do"),
        ])

    def build(self) -> Application:
        app = Application.builder().token(self.s.telegram_token).post_init(self._post_init).build()
        app.add_handler(TypeHandler(Update, self.gate), group=-1)
        commands = {
            ("start", "help"): self.start,
            ("advisor", "reply", "analyze", "journal"): self.set_mode,
            ("practice",): self.practice,
            ("done",): self.done,
            ("people",): self.people,
            ("me",): self.me,
            ("style",): self.style,
            ("forget",): self.forget,
            ("forgetme",): self.forget_me,
            ("reset",): self.reset,
            ("birthday",): self.birthday,
            ("talked",): self.talked,
            ("nudges",): self.nudges,
            ("checkin",): self.checkin,
            ("mood",): self.mood,
            ("week",): self.week,
            ("card",): self.card,
            ("date",): self.date,
            ("gift",): self.gift,
            ("export",): self.export,
            ("art",): self.art,
        }
        for names, handler in commands.items():
            app.add_handler(CommandHandler(list(names), handler))
        app.add_handler(MessageHandler(filters.PHOTO | filters.Document.IMAGE, self.on_image))
        app.add_handler(MessageHandler(filters.VOICE | filters.AUDIO, self.on_voice))
        app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, self.on_text))
        self.jobs.schedule(app)
        return app
