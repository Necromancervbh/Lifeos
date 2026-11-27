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


async def test_all_structured_features_build_valid_requests():
    from datetime import date
    from lifeos.db import JournalEntry, Person

    replies = {
        "roleplay practice": {"score": 12, "went_well": ["a"], "improve": ["b"], "best_line": "c", "try_instead": "d"},
        "short journal entry": {"mood": 0, "emotions": ["Happy", "calm", "proud", "extra"]},
        "\"Mood Mirror\"": {"recap": "good week", "art_prompt": "sunrise"},
        "plan thoughtful dates": {"ideas": "1. chai walk", "art_prompt": "cafe"},
        "\"compatibility card\"": {"score": 150, "vibe": "v", "strengths": ["a", "b", "c", "d"], "tip": "t", "art_prompt": "p"},
    }
    seen = []

    def handler(request):
        body = json.loads(request.content)
        seen.append(body)
        system = body["system"] if isinstance(body["system"], str) else ""
        payload = next((v for k, v in replies.items() if k in system), None)
        assert payload is not None, system[:80]
        assert body["output_config"]["format"]["type"] == "json_schema"
        return httpx.Response(200, json=message(json.dumps(payload)))

    client = anthropic.AsyncAnthropic(api_key="t", http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    brain = Brain(Settings(), client)
    person = Person(1, "Priya", ["loves chai"])
    fb = await brain.practice_feedback("asking out", [{"role": "user", "content": "hi"}])
    assert fb.score == 10
    j = await brain.analyze_journal("good day")
    assert j.mood == 1 and j.emotions == ["happy", "calm", "proud"]
    w = await brain.weekly_recap([JournalEntry("2026-11-27", "good", 8, ["happy"])])
    assert w.recap == "good week"
    assert (await brain.plan_date([], person)).ideas.startswith("1.")
    c = await brain.compatibility("V", [], person)
    assert c.score == 100 and len(c.strengths) == 3
    assert len(seen) == 5
