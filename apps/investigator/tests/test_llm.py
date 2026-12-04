from pathlib import Path

import httpx
import pytest
import respx
from pydantic import BaseModel

from faultline_investigator.llm import (
    AllProvidersFailedError,
    Budget,
    BudgetExceededError,
    InMemoryCache,
    LLMClient,
    LLMRequest,
    Message,
)
from faultline_investigator.llm.cassette import Cassette, RecordingProvider, ReplayProvider
from faultline_investigator.llm.config import LLMSettings, build_providers
from faultline_investigator.llm.fake import FailingProvider, FakeProvider
from faultline_investigator.llm.providers import GeminiProvider, OpenAICompatProvider


class Answer(BaseModel):
    value: int


def req(text: str = "q") -> LLMRequest:
    return LLMRequest(
        messages=[Message(role="system", content="sys"), Message(role="user", content=text)]
    )


async def test_falls_back_past_failing_and_rate_limited_providers() -> None:
    down, limited = FailingProvider("a"), FailingProvider("b", rate_limited=True)
    client = LLMClient([down, limited, FakeProvider(['{"value": 1}'])])
    out, resp = await client.structured(req(), Answer)
    assert out.value == 1
    assert resp.provider == "fake"
    assert [c.ok for c in client.calls] == [False, False, True]


async def test_repairs_invalid_json_once_then_falls_back() -> None:
    first = FakeProvider(["not json", '```json\n{"value": 2}\n```'], name="p1")
    client = LLMClient([first])
    out, _ = await client.structured(req(), Answer)
    assert out.value == 2
    assert "not valid JSON" in first.requests[1].messages[-1].content

    bad = FakeProvider(["nope", '{"value": "x"}'], name="bad")
    client = LLMClient([bad, FakeProvider(['{"value": 3}'])])
    assert (await client.structured(req(), Answer))[0].value == 3


async def test_no_providers_is_a_clear_error() -> None:
    with pytest.raises(AllProvidersFailedError, match="no provider configured"):
        await LLMClient([]).complete(req())


async def test_budget_limits_calls_and_daily_tokens() -> None:
    client = LLMClient([FakeProvider(lambda r: '{"value": 1}')], budget=Budget(max_llm_calls=2))
    await client.complete(req("a"))
    await client.complete(req("b"))
    with pytest.raises(BudgetExceededError, match="llm_calls"):
        await client.complete(req("c"))
    tight = LLMClient([FakeProvider(lambda r: "{}")], budget=Budget(max_daily_tokens=10))
    with pytest.raises(BudgetExceededError, match="daily_tokens"):
        await tight.complete(req("x" * 400))
    tools = Budget(max_tool_calls=1)
    tools.take_tool_call()
    with pytest.raises(BudgetExceededError):
        tools.take_tool_call()


async def test_cache_skips_provider_and_budget() -> None:
    fake = FakeProvider(lambda r: '{"value": 1}')
    client = LLMClient([fake], cache=InMemoryCache(), budget=Budget(max_llm_calls=1))
    await client.complete(req())
    again = await client.complete(req())
    assert again.cached
    assert len(fake.requests) == 1


async def test_record_then_replay(tmp_path: Path) -> None:
    path = tmp_path / "c.json"
    rec = RecordingProvider(
        FakeProvider(['{"value": 7}'], name="gemini", model="m"), Cassette(path)
    )
    await LLMClient([rec]).complete(req())
    replay = LLMClient([ReplayProvider("gemini", "m", Cassette(path))])
    assert (await replay.structured(req(), Answer))[0].value == 7
    with pytest.raises(AllProvidersFailedError, match="no recorded response"):
        await replay.complete(req("different"))


def test_build_providers_skips_missing_keys(tmp_path: Path) -> None:
    client = httpx.AsyncClient()
    assert build_providers(LLMSettings(), client) == []
    chain = build_providers(LLMSettings(groq_api_key="k", openrouter_api_key="k"), client)
    assert [p.name for p in chain] == ["groq", "openrouter"]
    replay = build_providers(
        LLMSettings(mode="replay", cassette_path=str(tmp_path / "x.json")), client
    )
    assert [p.name for p in replay] == ["gemini", "groq", "openrouter"]


@respx.mock
async def test_gemini_wire_format() -> None:
    route = respx.post(
        "https://generativelanguage.googleapis.com/v1beta/models/g:generateContent"
    ).mock(
        return_value=httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": '{"value": 5}'}]}}],
                "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 3},
            },
        )
    )
    async with httpx.AsyncClient() as http:
        resp = await GeminiProvider("key", "g", http).complete(req())
    sent = route.calls[0].request
    assert sent.headers["x-goog-api-key"] == "key"
    assert b"systemInstruction" in sent.content
    assert resp.total_tokens == 13


@respx.mock
async def test_openai_compat_rate_limit_and_format() -> None:
    respx.post("https://x/v1/chat/completions").mock(
        side_effect=[
            httpx.Response(429),
            httpx.Response(
                200,
                json={"choices": [{"message": {"content": "{}"}}], "usage": {"prompt_tokens": 4}},
            ),
        ]
    )
    async with httpx.AsyncClient() as http:
        p = OpenAICompatProvider("groq", "https://x/v1", "k", "m", http)
        client = LLMClient([p, p])
        resp = await client.complete(req())
    assert resp.input_tokens == 4
    assert client.calls[0].error == "groq: rate limited"
