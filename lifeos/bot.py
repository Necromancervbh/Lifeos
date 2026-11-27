"""Telegram bot: commands, text and screenshot handling."""

from __future__ import annotations

import logging

from telegram import Update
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

from . import cards, images
from .brain import Brain
from .config import Settings
from .db import MODES, Memory

log = logging.getLogger(__name__)
TELEGRAM_LIMIT = 4000

HELP = """\
Hey, I'm LifeOS 👋 your personal relationship and social coach.

Just talk to me about anything: a crush, a fight with a friend, what to text back.

Modes:
/advisor - talk through a situation (default)
/reply - send me a message or screenshot, I'll give you 3 replies to choose from
/analyze - send chat screenshots, I'll read the vibe

Memory:
/people - who I remember
/me - what I remember about you
/forget <name> - forget a person
/forgetme - wipe everything I know about you
/reset - clear our recent chat (keeps memory)

Fun:
/card <name> - shareable compatibility card
/art <idea> - AI artwork (e.g. /art my week as a painting)

I suggest, you decide: you always send your own messages. 💛"""

MODE_LABELS = {
    "advisor": "🧠 Advisor mode. Tell me what's going on.",
    "reply": "💬 Reply Helper mode. Paste a message or send a screenshot.",
    "analyze": "🔍 Chat Analyzer mode. Send me screenshots of the chat.",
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


class LifeOSBot:
    def __init__(self, settings: Settings, memory: Memory, brain: Brain):
        self.s, self.mem, self.brain = settings, memory, brain

    # --- plumbing --------------------------------------------------------
    async def gate(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        user = update.effective_user
        if user is None or not self.s.is_allowed(user.id):
            if update.effective_message:
                await update.effective_message.reply_text("Sorry, this LifeOS bot is private.")
            raise ApplicationHandlerStop
        self.mem.ensure_user(user.id, user.first_name)

    async def _remember(self, user_id: int, memory: str, user_text: str, reply: str) -> None:
        try:
            update = await self.brain.extract_memory(memory, user_text, reply)
            self.mem.add_facts(user_id, update.about_user)
            for p in update.people:
                self.mem.add_facts(user_id, p.facts, person=p.name)
        except Exception:  # memory is best-effort; never break the chat
            log.exception("memory extraction failed")

    async def _respond(self, update: Update, context, text: str, image: bytes | None) -> None:
        uid = update.effective_user.id
        await update.effective_chat.send_chat_action(ChatAction.TYPING)
        memory = self.mem.memory_context(uid)
        mode = self.mem.get_mode(uid)
        try:
            reply = await self.brain.chat(
                mode, memory, self.mem.recent_messages(uid), text, image
            )
        except Exception:
            log.exception("chat failed")
            await update.effective_message.reply_text(
                "Something went wrong on my side 😵 Try again in a moment."
            )
            return

        stored = f"[sent a screenshot] {text}".strip() if image else text
        self.mem.add_message(uid, "user", stored)
        self.mem.add_message(uid, "assistant", reply)
        for chunk in split_message(reply):
            await update.effective_message.reply_text(chunk)
        context.application.create_task(self._remember(uid, memory, stored, reply))

    # --- commands --------------------------------------------------------
    async def start(self, update: Update, context) -> None:
        await update.effective_message.reply_text(HELP)

    async def set_mode(self, update: Update, context) -> None:
        mode = update.effective_message.text.split()[0].lstrip("/").split("@")[0]
        self.mem.set_mode(update.effective_user.id, mode)
        await update.effective_message.reply_text(MODE_LABELS[mode])

    async def people(self, update: Update, context) -> None:
        people = self.mem.list_people(update.effective_user.id)
        if not people:
            await update.effective_message.reply_text(
                "I don't know anyone in your life yet. Tell me about them!"
            )
            return
        lines = []
        for p in people:
            lines.append(f"👤 {p.name}")
            lines += [f"  • {f}" for f in p.facts[-6:]]
        for chunk in split_message("\n".join(lines)):
            await update.effective_message.reply_text(chunk)

    async def me(self, update: Update, context) -> None:
        facts = self.mem.user_facts(update.effective_user.id)
        text = "\n".join(f"• {f}" for f in facts) if facts else "I'm still getting to know you."
        await update.effective_message.reply_text(text)

    async def forget(self, update: Update, context) -> None:
        name = " ".join(context.args).strip()
        if not name:
            await update.effective_message.reply_text("Who should I forget? e.g. /forget Priya")
            return
        ok = self.mem.forget_person(update.effective_user.id, name)
        await update.effective_message.reply_text(
            f"Done, I've forgotten {name}." if ok else f"I don't have anyone called {name}."
        )

    async def forget_me(self, update: Update, context) -> None:
        self.mem.forget_everything(update.effective_user.id)
        await update.effective_message.reply_text("All wiped. Fresh start 🌱")

    async def reset(self, update: Update, context) -> None:
        self.mem.clear_history(update.effective_user.id)
        await update.effective_message.reply_text("Chat cleared. I still remember the important stuff.")

    async def card(self, update: Update, context) -> None:
        uid = update.effective_user.id
        name = " ".join(context.args).strip()
        person = self.mem.get_person(uid, name) if name else None
        if person is None:
            await update.effective_message.reply_text(
                "Tell me about them first, then try /card <their name>."
                + ("" if name else " e.g. /card Priya")
            )
            return
        await update.effective_chat.send_chat_action(ChatAction.UPLOAD_PHOTO)
        me = update.effective_user.first_name or "You"
        try:
            c = await self.brain.compatibility(me, self.mem.user_facts(uid), person)
            png = cards.compatibility_card(me, person.name, c.score, c.vibe, c.strengths, c.tip)
        except Exception:
            log.exception("card failed")
            await update.effective_message.reply_text("Couldn't make the card right now, try again?")
            return
        await update.effective_message.reply_photo(png, caption=f"{c.vibe}\n\nTip: {c.tip}")

    async def art(self, update: Update, context) -> None:
        request = " ".join(context.args).strip()
        if not request:
            await update.effective_message.reply_text("What should I paint? e.g. /art my week as a painting")
            return
        if not self.s.images_enabled:
            await update.effective_message.reply_text(
                "Art is off. Add CF_ACCOUNT_ID and CF_API_TOKEN to turn on Cloudflare image generation."
            )
            return
        await update.effective_chat.send_chat_action(ChatAction.UPLOAD_PHOTO)
        try:
            prompt = await self.brain.art_prompt(request, self.mem.memory_context(update.effective_user.id))
            image = await images.generate_image(self.s, prompt)
        except Exception:
            log.exception("art failed")
            await update.effective_message.reply_text("The paintbrush slipped 🎨 Try again in a bit.")
            return
        await update.effective_message.reply_photo(image, caption=f"🎨 {request}")

    # --- messages --------------------------------------------------------
    async def on_text(self, update: Update, context) -> None:
        await self._respond(update, context, update.effective_message.text, None)

    async def on_image(self, update: Update, context) -> None:
        msg = update.effective_message
        tg_file = await (msg.photo[-1].get_file() if msg.photo else msg.document.get_file())
        data = bytes(await tg_file.download_as_bytearray())
        await self._respond(update, context, msg.caption or "", data)

    # --- wiring ----------------------------------------------------------
    def build(self) -> Application:
        app = Application.builder().token(self.s.telegram_token).build()
        app.add_handler(TypeHandler(Update, self.gate), group=-1)
        app.add_handler(CommandHandler(["start", "help"], self.start))
        app.add_handler(CommandHandler(list(MODES), self.set_mode))
        app.add_handler(CommandHandler("people", self.people))
        app.add_handler(CommandHandler("me", self.me))
        app.add_handler(CommandHandler("forget", self.forget))
        app.add_handler(CommandHandler("forgetme", self.forget_me))
        app.add_handler(CommandHandler("reset", self.reset))
        app.add_handler(CommandHandler("card", self.card))
        app.add_handler(CommandHandler("art", self.art))
        app.add_handler(MessageHandler(filters.PHOTO | filters.Document.IMAGE, self.on_image))
        app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, self.on_text))
        return app
