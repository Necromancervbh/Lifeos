"""Image generation with Cloudflare Workers AI (Flux by default).

Every feature asks `ImageStudio.create()` for art. Until CF_ACCOUNT_ID and CF_API_TOKEN are set,
it returns None and features carry on without the image, so adding the keys later just
switches the art on everywhere.
"""

from __future__ import annotations

import base64
import logging

import httpx

from .config import Settings

log = logging.getLogger(__name__)

API = "https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{model}"
ART_OFF_NOTE = "🎨 AI art will appear here once Cloudflare image generation is set up."


class ImageError(RuntimeError):
    pass


async def generate_image(
    settings: Settings, prompt: str, client: httpx.AsyncClient | None = None
) -> bytes:
    """Return PNG/JPEG bytes for the prompt."""
    if not settings.images_enabled:
        raise ImageError("Image generation is off: set CF_ACCOUNT_ID and CF_API_TOKEN.")

    url = API.format(account=settings.cf_account_id, model=settings.cf_image_model)
    headers = {"Authorization": f"Bearer {settings.cf_api_token}"}
    payload = {"prompt": prompt[:2048], "steps": 4}

    own_client = client is None
    client = client or httpx.AsyncClient(timeout=90)
    try:
        r = await client.post(url, headers=headers, json=payload)
    finally:
        if own_client:
            await client.aclose()

    if r.status_code != 200:
        raise ImageError(f"Cloudflare returned {r.status_code}: {r.text[:300]}")

    # Flux returns JSON {"result": {"image": "<base64>"}}; some models return raw image bytes.
    if r.headers.get("content-type", "").startswith("image/"):
        return r.content
    data = r.json()
    image_b64 = (data.get("result") or {}).get("image")
    if not data.get("success", True) or not image_b64:
        raise ImageError(f"Cloudflare error: {data.get('errors') or data}")
    return base64.b64decode(image_b64)


class ImageStudio:
    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None):
        self.s = settings
        self.client = client

    @property
    def enabled(self) -> bool:
        return self.s.images_enabled

    async def create(self, prompt: str) -> bytes | None:
        """Art bytes, or None when image generation is off or fails (never raises)."""
        if not self.enabled or not prompt:
            return None
        try:
            return await generate_image(self.s, prompt, self.client)
        except Exception:
            log.exception("image generation failed")
            return None
