"""Daily jobs: Friendship Keeper nudges, journal check-ins and the Sunday weekly recap."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from telegram.ext import Application, ContextTypes

from .db import Memory, Person

log = logging.getLogger(__name__)
MAX_NUDGES_PER_DAY = 3


@dataclass
class Nudge:
    person: Person
    reason: str
    birthday: bool = False


def _as_date(value: str | None) -> date | None:
    try:
        return date.fromisoformat(value[:10]) if value else None
    except ValueError:
        return None


def due_nudges(memory: Memory, user_id: int, today: date, after_days: int) -> list[Nudge]:
    """Birthdays today/tomorrow first, then people the user hasn't talked to in a while."""
    today_bdays, soon_bdays, quiet = [], [], []
    tomorrow = today + timedelta(days=1)
    for p in memory.list_people(user_id):
        nudged = _as_date(p.last_nudged)
        if nudged == today:
            continue
        if p.birthday == today.strftime("%m-%d"):
            today_bdays.append(Nudge(p, f"It's {p.name}'s birthday today! 🎂", birthday=True))
            continue
        if p.birthday == tomorrow.strftime("%m-%d"):
            soon_bdays.append(Nudge(p, f"{p.name}'s birthday is tomorrow 🎁", birthday=True))
            continue
        last = _as_date(p.last_contact) or _as_date(p.created_at)
        if last is None:
            continue
        gap = (today - last).days
        recently_nudged = nudged is not None and (today - nudged).days < after_days
        if gap >= after_days and not recently_nudged:
            quiet.append((gap, Nudge(p, f"You haven't talked to {p.name} in {gap} days.")))
    quiet.sort(key=lambda x: -x[0])
    return (today_bdays + soon_bdays + [n for _, n in quiet])[:MAX_NUDGES_PER_DAY]


class Jobs:
    def __init__(self, bot):  # bot: LifeOSBot (avoid circular import)
        self.bot = bot

    @property
    def mem(self) -> Memory:
        return self.bot.mem

    def schedule(self, app: Application) -> None:
        s = self.bot.s
        app.job_queue.run_daily(self.nudges, time(s.nudge_hour, 0, tzinfo=s.tz), name="nudges")
        app.job_queue.run_daily(self.checkins, time(s.checkin_hour, 0, tzinfo=s.tz), name="checkins")
        # python-telegram-bot counts days from 0 = Sunday
        app.job_queue.run_daily(
            self.weekly, time(s.checkin_hour, 30, tzinfo=s.tz), days=(0,), name="weekly"
        )

    def today(self) -> date:
        return datetime.now(self.bot.s.tz).date()

    async def nudges(self, context: ContextTypes.DEFAULT_TYPE) -> None:
        today = self.today()
        for user in self.mem.all_users():
            if not user.nudges:
                continue
            for n in due_nudges(self.mem, user.id, today, self.bot.s.nudge_after_days):
                try:
                    suggestion = await self.bot.brain.nudge_message(user.style, n.person, n.reason)
                    await context.bot.send_message(
                        user.id,
                        f"💌 {n.reason}\n\nYou could send:\n“{suggestion}”\n\n"
                        f"(Tell me /talked {n.person.name} when you do. /nudges off to pause these.)",
                    )
                    self.mem.mark_nudged(n.person.id, today)
                except Exception:
                    log.exception("nudge failed for user %s", user.id)

    async def checkins(self, context: ContextTypes.DEFAULT_TYPE) -> None:
        today = self.today()
        for user in self.mem.all_users():
            if not user.checkin or user.mode == "roleplay" or self.mem.has_journal_on(user.id, today):
                continue
            try:
                self.mem.set_mode(user.id, "journal")
                await context.bot.send_message(
                    user.id,
                    "🌙 Evening check-in: how was your day? Just reply and I'll log it in your "
                    "Mood Mirror.\n(I've switched to journal mode. /advisor to switch back.)",
                )
            except Exception:
                log.exception("check-in failed for user %s", user.id)

    async def weekly(self, context: ContextTypes.DEFAULT_TYPE) -> None:
        for user in self.mem.all_users():
            if user.checkin:
                try:
                    await self.bot.send_weekly(context.bot, user.id, auto=True)
                except Exception:
                    log.exception("weekly recap failed for user %s", user.id)
