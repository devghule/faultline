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
    LLMResponse,
    Message,
)
from faultline_investigator.llm.cassette import Cassette, RecordingProvider, ReplayProvider
from faultline_investigator.llm.config import LLMSettings, build_providers
from faultline_investigator.llm.fake import FailingProvider, FakeProvider
from faultline_investigator.llm.pacing import EXHAUSTED_AFTER, PacedProvider
from faultline_investigator.llm.providers import GeminiProvider, OpenAICompatProvider
from faultline_investigator.llm.types import ProviderError, RateLimitedError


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
    chain = build_providers(
        LLMSettings(groq_api_key="k", openrouter_api_key="k", github_models_token="t"), client
    )
    assert [p.name for p in chain] == ["groq", "github", "openrouter"]
    assert all(isinstance(p, PacedProvider) for p in chain)
    replay = build_providers(
        LLMSettings(mode="replay", cassette_path=str(tmp_path / "x.json")), client
    )
    assert [p.name for p in replay] == ["gemini", "groq", "github", "openrouter"]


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


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    async def sleep(self, s: float) -> None:
        self.slept.append(s)
        self.now += s


class Flaky:
    """Rate limited for the first `limited` calls, then answers."""

    def __init__(self, limited: int, name: str = "p", retry_after: float | None = None) -> None:
        self.name = name
        self.model = "m"
        self.limited = limited
        self.calls = 0
        self.retry_after = retry_after

    async def complete(self, request: LLMRequest) -> LLMResponse:
        self.calls += 1
        if self.calls <= self.limited:
            raise RateLimitedError(self.name, "rate limited", retry_after=self.retry_after)
        return LLMResponse(text='{"value": 4}', provider=self.name, model=self.model)


async def test_paced_provider_spaces_calls_and_cools_down_after_429() -> None:
    clock = FakeClock()
    inner = Flaky(limited=1, retry_after=30)
    p = PacedProvider(inner, 5.0, clock=clock, sleep=clock.sleep)
    with pytest.raises(RateLimitedError):
        await p.complete(req())
    assert p.ready_in() == 30
    with pytest.raises(RateLimitedError, match="cooling down"):
        await p.complete(req())
    assert inner.calls == 1  # no request while cooling down
    clock.now += 30
    assert (await p.complete(req())).text
    await p.complete(req())
    assert clock.slept == [5.0]  # second call waited for the minimum interval


async def test_paced_provider_gives_up_for_the_day_after_repeated_429s() -> None:
    clock = FakeClock()
    p = PacedProvider(Flaky(limited=99), 1.0, cooldown_s=10, clock=clock, sleep=clock.sleep)
    for _ in range(EXHAUSTED_AFTER):
        with pytest.raises(RateLimitedError):
            await p.complete(req())
        clock.now += 10
    assert p.exhausted
    assert p.ready_in() == float("inf")


async def test_client_waits_when_every_provider_is_rate_limited() -> None:
    clock = FakeClock()
    a, b = Flaky(limited=1, name="a", retry_after=20), Flaky(limited=2, name="b")
    client = LLMClient([a, b], rate_limit_wait_s=120, sleep=clock.sleep)
    out, resp = await client.structured(req(), Answer)
    assert out.value == 4
    assert resp.provider == "a"
    assert clock.slept == [20]


async def test_a_broken_provider_does_not_stop_the_wait_for_a_rate_limited_one() -> None:
    clock = FakeClock()
    a = Flaky(limited=1, name="a", retry_after=20)
    client = LLMClient([FailingProvider("broken"), a], rate_limit_wait_s=120, sleep=clock.sleep)
    out, resp = await client.structured(req(), Answer)
    assert out.value == 4
    assert resp.provider == "a"
    assert clock.slept == [20]


async def test_client_does_not_wait_by_default_or_for_other_errors() -> None:
    clock = FakeClock()
    client = LLMClient([Flaky(limited=1)], sleep=clock.sleep)
    with pytest.raises(AllProvidersFailedError):
        await client.complete(req())
    client = LLMClient([FailingProvider("x")], rate_limit_wait_s=120, sleep=clock.sleep)
    with pytest.raises(AllProvidersFailedError):
        await client.complete(req())
    assert clock.slept == []


@respx.mock
async def test_retry_after_is_read_from_429s() -> None:
    respx.post("https://x/v1/chat/completions").mock(
        return_value=httpx.Response(429, headers={"retry-after": "12"})
    )
    respx.post("https://generativelanguage.googleapis.com/v1beta/models/g:generateContent").mock(
        return_value=httpx.Response(
            429,
            json={"error": {"details": [{"@type": "RetryInfo", "retryDelay": "41s"}]}},
        )
    )
    async with httpx.AsyncClient() as http:
        with pytest.raises(RateLimitedError) as compat:
            await OpenAICompatProvider("groq", "https://x/v1", "k", "m", http).complete(req())
        with pytest.raises(RateLimitedError) as gemini:
            await GeminiProvider("k", "g", http).complete(req())
    assert compat.value.retry_after == 12
    assert gemini.value.retry_after == 41


@respx.mock
async def test_a_non_json_body_is_a_retryable_provider_error() -> None:
    respx.post("https://openrouter.example/v1/chat/completions").mock(
        return_value=httpx.Response(200, text="<html>upstream error</html>")
    )
    respx.post("https://generativelanguage.googleapis.com/v1beta/models/g:generateContent").mock(
        return_value=httpx.Response(200, text="")
    )
    async with httpx.AsyncClient() as http:
        compat = OpenAICompatProvider("openrouter", "https://openrouter.example/v1", "k", "m", http)
        for provider in (compat, GeminiProvider("key", "g", http)):
            with pytest.raises(ProviderError) as err:
                await provider.complete(req())
            assert err.value.retryable
