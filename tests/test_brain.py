import json

import anthropic
import httpx2 as httpx

from lifeos.brain import Brain, detect_media_type, sanitize_history
from lifeos.config import Settings

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20


def fake_client(body: dict, seen: list):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append({"headers": dict(request.headers), "json": json.loads(request.content)})
        return httpx.Response(200, json=body)

    return anthropic.AsyncAnthropic(
        api_key="test", http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )


def message(text: str, stop="end_turn"):
    return {
        "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
        "content": [{"type": "text", "text": text}], "stop_reason": stop,
        "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1},
    }


def test_sanitize_history_drops_leading_assistant():
    h = [{"role": "assistant", "content": "a"}, {"role": "user", "content": "u"}]
    assert sanitize_history(h) == [{"role": "user", "content": "u"}]


def test_detect_media_type():
    assert detect_media_type(PNG) == "image/png"
    assert detect_media_type(b"\xff\xd8\xff") == "image/jpeg"


async def test_chat_request_shape():
    seen = []
    brain = Brain(Settings(claude_effort="low"), fake_client(message("Try asking about her exam!"), seen))
    out = await brain.chat("reply", "About Priya:\n- exam Friday",
                           [{"role": "assistant", "content": "old"}], "what do I say", PNG)
    assert out == "Try asking about her exam!"
    req = seen[0]["json"]
    assert req["model"] == "claude-opus-5-5"
    assert req["fallbacks"] == "default"
    assert "server-side-fallback-2026-07-01" in seen[0]["headers"]["anthropic-beta"]
    assert req["output_config"] == {"effort": "low"}
    assert "REPLY HELPER" in req["system"][0]["text"]
    assert "exam Friday" in req["system"][1]["text"]
    assert req["messages"][0]["role"] == "user"  # leading assistant turn dropped
    assert req["messages"][-1]["content"][0]["source"]["media_type"] == "image/png"


async def test_chat_refusal_is_friendly():
    brain = Brain(Settings(), fake_client(message("", stop="refusal"), []))
    out = await brain.chat("advisor", "", [], "something bad")
    assert "honest, respectful" in out


async def test_extract_memory_parses_json():
    payload = {"about_user": ["Texts in Hinglish"], "people": [{"name": "Priya", "facts": ["Loves chai"]}]}
    seen = []
    brain = Brain(Settings(), fake_client(message(json.dumps(payload)), seen))
    upd = await brain.extract_memory("", "Priya loves chai", "nice")
    assert upd.about_user == ["Texts in Hinglish"]
    assert upd.people[0].name == "Priya"
    assert seen[0]["json"]["output_config"]["format"]["type"] == "json_schema"
