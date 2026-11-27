"""Everything that talks to Claude."""

from __future__ import annotations

import base64
import logging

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


class PersonFacts(BaseModel):
    name: str = Field(description="The person's name as the user refers to them")
    facts: list[str]


class MemoryUpdate(BaseModel):
    about_user: list[str] = Field(default_factory=list)
    people: list[PersonFacts] = Field(default_factory=list)


class CompatibilityCard(BaseModel):
    score: int = Field(description="Compatibility score from 1 to 100")
    vibe: str = Field(description="A catchy one-line summary of the pair, under 60 characters")
    strengths: list[str] = Field(description="Exactly three short strengths, under 45 characters each")
    tip: str = Field(description="One short, kind piece of advice, under 90 characters")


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


class Brain:
    def __init__(self, settings: Settings, client: anthropic.AsyncAnthropic | None = None):
        self.s = settings
        self.client = client or anthropic.AsyncAnthropic()

    async def chat(
        self,
        mode: str,
        memory: str,
        history: list[dict],
        text: str,
        image: bytes | None = None,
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
            output_config={"effort": self.s.claude_effort},
            system=prompts.system_blocks(mode, memory),
            messages=sanitize_history(history) + [{"role": "user", "content": content}],
        )
        if response.stop_reason == "refusal":
            return REFUSAL_TEXT
        return _text(response) or "Hmm, I blanked on that one. Could you say it another way?"

    async def extract_memory(self, memory: str, user_text: str, reply: str) -> MemoryUpdate:
        response = await self.client.messages.parse(
            model=self.s.claude_model,
            max_tokens=4000,
            output_config={"effort": "low"},
            system=prompts.MEMORY_EXTRACTOR,
            messages=[
                {
                    "role": "user",
                    "content": (
                        f"Existing memory:\n{memory or '(empty)'}\n\n"
                        f"User said:\n{user_text}\n\nCoach replied:\n{reply}"
                    ),
                }
            ],
            output_format=MemoryUpdate,
        )
        return response.parsed_output or MemoryUpdate()

    async def art_prompt(self, request: str, memory: str) -> str:
        response = await self.client.messages.create(
            model=self.s.claude_model,
            max_tokens=2000,
            output_config={"effort": "low"},
            system=prompts.ART_DIRECTOR,
            messages=[
                {"role": "user", "content": f"Memory:\n{memory or '(none)'}\n\nRequest: {request}"}
            ],
        )
        return _text(response) or request

    async def compatibility(self, user_name: str, user_facts: list[str], person) -> CompatibilityCard:
        details = (
            f"{user_name}:\n" + "\n".join(f"- {f}" for f in user_facts or ["(little known)"])
            + f"\n\n{person.name}:\n" + "\n".join(f"- {f}" for f in person.facts or ["(little known)"])
        )
        response = await self.client.messages.parse(
            model=self.s.claude_model,
            max_tokens=4000,
            output_config={"effort": "low"},
            system=prompts.COMPATIBILITY,
            messages=[{"role": "user", "content": details}],
            output_format=CompatibilityCard,
        )
        card = response.parsed_output
        if card is None:
            raise RuntimeError("Claude did not return a compatibility card")
        card.score = max(1, min(100, card.score))
        card.strengths = card.strengths[:3]
        return card
