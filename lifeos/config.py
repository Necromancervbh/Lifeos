"""Settings loaded from environment variables (or a local .env file)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

load_dotenv()


def _ids(raw: str) -> frozenset[int]:
    return frozenset(int(x) for x in raw.replace(" ", "").split(",") if x)


@dataclass(frozen=True)
class Settings:
    telegram_token: str = field(default_factory=lambda: os.getenv("TELEGRAM_BOT_TOKEN", ""))
    claude_model: str = field(default_factory=lambda: os.getenv("CLAUDE_MODEL", "claude-opus-5-5"))
    claude_effort: str = field(default_factory=lambda: os.getenv("CLAUDE_EFFORT", "medium"))
    cf_account_id: str = field(default_factory=lambda: os.getenv("CF_ACCOUNT_ID", ""))
    cf_api_token: str = field(default_factory=lambda: os.getenv("CF_API_TOKEN", ""))
    cf_image_model: str = field(
        default_factory=lambda: os.getenv("CF_IMAGE_MODEL", "@cf/black-forest-labs/flux-1-schnell")
    )
    db_path: str = field(default_factory=lambda: os.getenv("DB_PATH", "lifeos.db"))
    allowed_user_ids: frozenset[int] = field(
        default_factory=lambda: _ids(os.getenv("ALLOWED_USER_IDS", ""))
    )

    @property
    def images_enabled(self) -> bool:
        return bool(self.cf_account_id and self.cf_api_token)

    def is_allowed(self, user_id: int) -> bool:
        return not self.allowed_user_ids or user_id in self.allowed_user_ids
