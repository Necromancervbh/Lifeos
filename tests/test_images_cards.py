import base64
import json

import httpx
import pytest

from lifeos import cards
from lifeos.bot import split_message
from lifeos.config import Settings
from lifeos.images import ImageError, generate_image

CF = Settings(cf_account_id="acc", cf_api_token="tok")


async def test_generate_image_decodes_base64():
    seen = []

    def handler(req):
        seen.append(req)
        return httpx.Response(200, json={"success": True, "result": {"image": base64.b64encode(b"IMG").decode()}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        assert await generate_image(CF, "a sunset", c) == b"IMG"
    assert seen[0].url.path == "/client/v4/accounts/acc/ai/run/@cf/black-forest-labs/flux-1-schnell"
    assert seen[0].headers["authorization"] == "Bearer tok"
    assert json.loads(seen[0].content)["prompt"] == "a sunset"


async def test_generate_image_errors():
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(403, text="no"))) as c:
        with pytest.raises(ImageError):
            await generate_image(CF, "x", c)
    with pytest.raises(ImageError):
        await generate_image(Settings(cf_account_id="", cf_api_token=""), "x")


def test_compatibility_card_is_png():
    png = cards.compatibility_card("Vaibhav", "Priya", 87, "Chai-powered chaos duo",
                                   ["Both love music", "Same humour", "Night owls"],
                                   "Plan a café date before her exams start.")
    assert png.startswith(b"\x89PNG") and len(png) > 10_000


def test_split_message():
    text = ("para one\n\n" * 600).strip()
    chunks = split_message(text, 1000)
    assert all(len(c) <= 1000 for c in chunks)
    assert "".join(c.replace("\n", "") for c in chunks) == text.replace("\n", "")
    assert split_message("short") == ["short"]


def test_allowlist():
    s = Settings(allowed_user_ids=frozenset({5}))
    assert s.is_allowed(5) and not s.is_allowed(6)
    assert Settings(allowed_user_ids=frozenset()).is_allowed(6)
