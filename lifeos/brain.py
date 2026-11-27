"""Everything that talks to Claude."""

from __future__ import annotations

import base64
import logging
from typing import TypeVar

import anthropic
from pydantic import BaseModel, Field

from . import prompts
from .config import Settings

log = logging.getLogger(__name__)

FALLBACK_BETA = "server-side-fallback-2026-07-01"
REFUSAL_TEXT = (
    "I can't help with that one, but I'm happy to help with how to handle the situation "
    "in an honest, respectful way. Want to tell me more about what's going on?"
)
T = TypeVar("T", bound=BaseModel)


# --- structured outputs ------------------------------------------------------
class PersonFacts(BaseModel):
    name: str = Field(description="The person's name as the user refers to them")
    facts: list[str] = Field(default_factory=list)
    birthday: str | None = Field(
        default=None, description="Birthday as MM-DD if the user stated it, otherwise null"
    )
    talked_today: bool = Field(
        default=False, description="True if the user says they talked to/met this person recently"
    )


class MemoryUpdate(BaseModel):
    about_user: list[str] = Field(default_factory=list)
    people: list[PersonFacts] = Field(default_factory=list)


class CompatibilityCard(BaseModel):
    score: int = Field(description="Compatibility score from 1 to 100")
    vibe: str = Field(description="A catchy one-line summary of the pair, under 60 characters")
    strengths: list[str] = Field(description="Exactly three short strengths, under 45 characters each")
    tip: str = Field(description="One short, kind piece of advice, under 90 characters")
    art_prompt: str = Field(description="Abstract, romantic background artwork prompt; no people, no text")


class PracticeFeedback(BaseModel):
    score: int = Field(description="Overall communication score from 1 to 10")
    went_well: list[str] = Field(description="2-3 specific things the user did well")
    improve: list[str] = Field(description="2-3 specific, actionable improvements")
    best_line: str = Field(description="The user's best line, quoted exactly")
    try_instead: str = Field(description="A better version of the user's weakest line")


class JournalAnalysis(BaseModel):
    mood: int = Field(description="Mood from 1 (awful) to 10 (amazing)")
    emotions: list[str] = Field(description="Up to 3 single-word emotions")


class WeeklyRecap(BaseModel):
    recap: str
    art_prompt: str


class DatePlan(BaseModel):
    ideas: str = Field(description="The 3 date ideas, formatted as Telegram-friendly plain text")
    art_prompt: str


# --- helpers -----------------------------------------------------------------
def sanitize_history(history: list[dict]) -> list[dict]:
    """The Messages API needs the conversation to start with a user turn."""
    i = 0
    while i < len(history) and history[i]["role"] != "user":
        i += 1
    return history[i:]


def detect_media_type(data: bytes) -> str:
    if data.startswith(b"\x89PNG"):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:3] == b"GIF":
        return "image/gif"
    return "image/jpeg"


def _text(response) -> str:
    return "".join(b.text for b in response.content if b.type == "text").strip()


def _bullets(items: list[str]) -> str:
    return "\n".join(f"- {i}" for i in items) if items else "- (little known)"


def transcript_text(messages: list[dict], user_label: str = "User", other: str = "Character") -> str:
    return "\n".join(
        f"{user_label if m['role'] == 'user' else other}: {m['content']}" for m in messages
    )


class Brain:
    def __init__(self, settings: Settings, client: anthropic.AsyncAnthropic | None = None):
        self.s = settings
        self.client = client or anthropic.AsyncAnthropic()

    async def _parse(self, system: str, content: str, schema: type[T], effort: str = "low") -> T:
        response = await self.client.messages.parse(
            model=self.s.claude_model,
            max_tokens=8000,
            output_config={"effort": effort},
            system=system,
            messages=[{"role": "user", "content": content}],
            output_format=schema,
        )
        if response.parsed_output is None:
            raise RuntimeError(f"Claude returned no {schema.__name__} (stop: {response.stop_reason})")
        return response.parsed_output

    async def _write(self, system: str, content: str, effort: str = "low") -> str:
        response = await self.client.messages.create(
            model=self.s.claude_model,
            max_tokens=4000,
            output_config={"effort": effort},
            system=system,
            messages=[{"role": "user", "content": content}],
        )
        return _text(response)

    # --- conversation ----------------------------------------------------
    async def chat(
        self,
        mode: str,
        memory: str,
        history: list[dict],
        text: str,
        image: bytes | None = None,
        scenario: str | None = None,
    ) -> str:
        content: list[dict] = []
        if image:
            content.append(
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": detect_media_type(image),
                        "data": base64.standard_b64encode(image).decode(),
                    },
                }
            )
        content.append({"type": "text", "text": text or "(see the screenshot)"})

        response = await self.client.beta.messages.create(
            model=self.s.claude_model,
            max_tokens=16000,
            betas=[FALLBACK_BETA],
            fallbacks="default",  # if a request is declined, the API retries on a fallback model
            output_config={"effort": "low" if mode == "roleplay" else self.s.claude_effort},
            system=prompts.system_blocks(mode, memory, scenario),
            messages=sanitize_history(history) + [{"role": "user", "content": content}],
        )
        if response.stop_reason == "refusal":
            return REFUSAL_TEXT
        return _text(response) or "Hmm, I blanked on that one. Could you say it another way?"

    async def extract_memory(self, memory: str, user_text: str, reply: str) -> MemoryUpdate:
        return await self._parse(
            prompts.MEMORY_EXTRACTOR,
            f"Existing memory:\n{memory or '(empty)'}\n\nUser said:\n{user_text}\n\nCoach replied:\n{reply}",
            MemoryUpdate,
        )

    # --- features --------------------------------------------------------
    async def art_prompt(self, request: str, memory: str) -> str:
        return await self._write(
            prompts.ART_DIRECTOR, f"Memory:\n{memory or '(none)'}\n\nRequest: {request}"
        ) or request

    async def compatibility(self, user_name: str, user_facts: list[str], person) -> CompatibilityCard:
        card = await self._parse(
            prompts.COMPATIBILITY,
            f"{user_name}:\n{_bullets(user_facts)}\n\n{person.name}:\n{_bullets(person.facts)}",
            CompatibilityCard,
        )
        card.score = max(1, min(100, card.score))
        card.strengths = card.strengths[:3]
        return card

    async def practice_feedback(self, scenario: str, transcript: list[dict]) -> PracticeFeedback:
        fb = await self._parse(
            prompts.PRACTICE_FEEDBACK,
            f"Scenario: {scenario}\n\nTranscript:\n{transcript_text(transcript)}",
            PracticeFeedback,
            effort=self.s.claude_effort,
        )
        fb.score = max(1, min(10, fb.score))
        return fb

    async def analyze_journal(self, entry: str) -> JournalAnalysis:
        a = await self._parse(prompts.JOURNAL_ANALYZER, entry, JournalAnalysis)
        a.mood = max(1, min(10, a.mood))
        a.emotions = [e.lower().strip() for e in a.emotions][:3]
        return a

    async def weekly_recap(self, entries) -> WeeklyRecap:
        lines = "\n".join(f"{e.day} (mood {e.mood}/10, {', '.join(e.emotions)}): {e.entry}" for e in entries)
        return await self._parse(prompts.WEEKLY, f"Journal entries:\n{lines}", WeeklyRecap,
                                 effort=self.s.claude_effort)

    async def learn_style(self, samples: str) -> str:
        return await self._write(prompts.STYLE, f"Messages written by the user:\n{samples}")

    async def plan_date(self, user_facts: list[str], person) -> DatePlan:
        return await self._parse(
            prompts.DATE_PLANNER,
            f"The user:\n{_bullets(user_facts)}\n\n{person.name}:\n{_bullets(person.facts)}",
            DatePlan,
            effort=self.s.claude_effort,
        )

    async def gift_ideas(self, user_facts: list[str], person, occasion: str) -> str:
        return await self._write(
            prompts.GIFT,
            f"Occasion / budget: {occasion or 'not specified'}\n\n"
            f"About {person.name}:\n{_bullets(person.facts)}\n\nAbout the user (the giver):\n{_bullets(user_facts)}",
            effort=self.s.claude_effort,
        )

    async def nudge_message(self, style: str | None, person, reason: str) -> str:
        return await self._write(
            prompts.NUDGE,
            f"Reason for reaching out: {reason}\nUser's texting style: {style or 'unknown'}\n\n"
            f"About {person.name}:\n{_bullets(person.facts)}",
        )
