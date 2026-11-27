"""Voice notes -> text with Cloudflare Workers AI (Whisper).

Same idea as ImageStudio: until CF_ACCOUNT_ID and CF_API_TOKEN are set, `transcribe()` returns
None and the bot asks the user to type instead.
"""

from __future__ import annotations

import asyncio
import base64
import logging
import shutil

import httpx

from .config import Settings
from .images import API

log = logging.getLogger(__name__)
VOICE_OFF_NOTE = "🎙️ Voice notes will work once Cloudflare is set up. For now, please type it out!"


async def to_mp3(audio: bytes) -> bytes:
    """Telegram voice notes are OGG/Opus; convert to MP3 when ffmpeg is installed."""
    if not shutil.which("ffmpeg"):
        return audio
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-i", "pipe:0",
        "-ac", "1", "-ar", "16000", "-f", "mp3", "pipe:1",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    out, err = await proc.communicate(audio)
    if proc.returncode != 0 or not out:
        log.warning("ffmpeg conversion failed, sending original audio: %s", err[:200])
        return audio
    return out


def extract_text(data: dict) -> str:
    result = data.get("result") or {}
    text = result.get("text")
    if text is None and isinstance(result.get("segments"), list):
        text = " ".join(s.get("text", "") for s in result["segments"])
    return (text or "").strip()


class Transcriber:
    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None):
        self.s = settings
        self.client = client

    @property
    def enabled(self) -> bool:
        return self.s.images_enabled  # same Cloudflare keys

    async def transcribe(self, audio: bytes) -> str | None:
        """Transcript, or None when Cloudflare is off or the call fails (never raises)."""
        if not self.enabled or not audio:
            return None
        url = API.format(account=self.s.cf_account_id, model=self.s.cf_stt_model)
        headers = {"Authorization": f"Bearer {self.s.cf_api_token}"}
        try:
            payload = {"audio": base64.b64encode(await to_mp3(audio)).decode()}
            client = self.client or httpx.AsyncClient(timeout=120)
            try:
                r = await client.post(url, headers=headers, json=payload)
            finally:
                if self.client is None:
                    await client.aclose()
            if r.status_code != 200:
                log.error("Cloudflare STT returned %s: %s", r.status_code, r.text[:300])
                return None
            return extract_text(r.json()) or None
        except Exception:
            log.exception("transcription failed")
            return None
