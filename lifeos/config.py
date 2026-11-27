"""Settings loaded from environment variables (or a local .env file)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv()


def _ids(raw: str) -> frozenset[int]:
    return frozenset(int(x) for x in raw.replace(" ", "").split(",") if x)


def _env(name: str, default: str) -> str:
    return os.getenv(name) or default


@dataclass(frozen=True)
class Settings:
    telegram_token: str = field(default_factory=lambda: _env("TELEGRAM_BOT_TOKEN", ""))
    claude_model: str = field(default_factory=lambda: _env("CLAUDE_MODEL", "claude-opus-5-5"))
    claude_effort: str = field(default_factory=lambda: _env("CLAUDE_EFFORT", "medium"))
    cf_account_id: str = field(default_factory=lambda: _env("CF_ACCOUNT_ID", ""))
    cf_api_token: str = field(default_factory=lambda: _env("CF_API_TOKEN", ""))
    cf_image_model: str = field(
        default_factory=lambda: _env("CF_IMAGE_MODEL", "@cf/black-forest-labs/flux-1-schnell")
    )
    cf_stt_model: str = field(
        default_factory=lambda: _env("CF_STT_MODEL", "@cf/openai/whisper-large-v3-turbo")
    )
    db_path: str = field(default_factory=lambda: _env("DB_PATH", "lifeos.db"))
    allowed_user_ids: frozenset[int] = field(
        default_factory=lambda: _ids(_env("ALLOWED_USER_IDS", ""))
    )
    timezone: str = field(default_factory=lambda: _env("TIMEZONE", "Asia/Kolkata"))
    nudge_hour: int = field(default_factory=lambda: int(_env("NUDGE_HOUR", "11")))
    checkin_hour: int = field(default_factory=lambda: int(_env("CHECKIN_HOUR", "21")))
    nudge_after_days: int = field(default_factory=lambda: int(_env("NUDGE_AFTER_DAYS", "14")))
    daily_limit: int = field(default_factory=lambda: int(_env("DAILY_LIMIT", "150")))  # 0 = unlimited

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @property
    def images_enabled(self) -> bool:
        return bool(self.cf_account_id and self.cf_api_token)

    def is_allowed(self, user_id: int) -> bool:
        return not self.allowed_user_ids or user_id in self.allowed_user_ids
