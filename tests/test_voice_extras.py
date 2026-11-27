import base64
import json
import shutil
import subprocess
from datetime import date
from types import SimpleNamespace

import httpx
import pytest

from lifeos.config import Settings
from lifeos.db import Memory
from lifeos.voice import Transcriber, extract_text, to_mp3

CF = Settings(cf_account_id="acc", cf_api_token="tok")
DAY = date(2026, 11, 27)


def test_extract_text_variants():
    assert extract_text({"result": {"text": " hi there "}}) == "hi there"
    assert extract_text({"result": {"segments": [{"text": "a"}, {"text": "b"}]}}) == "a b"
    assert extract_text({}) == ""


async def test_transcriber_off_without_keys():
    t = Transcriber(Settings(cf_account_id="", cf_api_token=""))
    assert not t.enabled and await t.transcribe(b"audio") is None


async def test_transcriber_request_and_failure():
    seen = []

    def ok(req):
        seen.append(req)
        return httpx.Response(200, json={"success": True, "result": {"text": "kal milte hai"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(ok)) as c:
        assert await Transcriber(CF, c).transcribe(b"not-real-audio") == "kal milte hai"
    assert seen[0].url.path.endswith("/ai/run/@cf/openai/whisper-large-v3-turbo")
    assert base64.b64decode(json.loads(seen[0].content)["audio"])  # base64 audio field

    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(500))) as c:
        assert await Transcriber(CF, c).transcribe(b"x") is None


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
async def test_ogg_opus_converts_to_mp3(tmp_path):
    ogg = tmp_path / "v.ogg"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=d=1",
                    "-c:a", "libopus", str(ogg)], check=True)
    mp3 = await to_mp3(ogg.read_bytes())
    assert mp3[:3] == b"ID3" or mp3[0] == 0xFF  # MP3 header


def test_daily_usage_cap():
    m = Memory(":memory:")
    m.ensure_user(1)
    assert m.use(1, DAY, 2) and m.use(1, DAY, 2)
    assert not m.use(1, DAY, 2)
    assert m.use(1, date(2026, 11, 28), 2)  # resets next day
    assert all(m.use(1, DAY, 0) for _ in range(5))  # 0 = unlimited


def test_export_contains_everything():
    m = Memory(":memory:")
    m.ensure_user(1, "Vaibhav")
    m.add_facts(1, ["Loves chai"], person="Priya")
    m.set_birthday(1, "Priya", "03-14")
    m.add_journal(1, DAY, "good day", 8, ["happy"])
    m.add_message(1, "user", "hi")
    data = m.export(1)
    json.dumps(data)  # serialisable
    assert data["people"][0] == {"name": "Priya", "birthday_mm_dd": "03-14", "last_contact": None, "facts": ["Loves chai"]}
    assert data["journal"][0]["mood"] == 8 and data["recent_chat"][0]["content"] == "hi"
