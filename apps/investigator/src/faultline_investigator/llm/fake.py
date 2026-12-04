"""Scripted provider for tests and keyless local runs."""

from collections.abc import Callable

from faultline_investigator.llm.types import LLMRequest, LLMResponse, ProviderError

Responder = Callable[[LLMRequest], str]


class FakeProvider:
    def __init__(
        self, responder: Responder | list[str], name: str = "fake", model: str = "fake-1"
    ) -> None:
        self.name = name
        self.model = model
        self._responder = responder
        self.requests: list[LLMRequest] = []

    async def complete(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        if isinstance(self._responder, list):
            if not self._responder:
                raise ProviderError(self.name, "script exhausted", retryable=False)
            text = self._responder.pop(0)
        else:
            text = self._responder(request)
        return LLMResponse(
            text=text,
            provider=self.name,
            model=self.model,
            input_tokens=request.estimated_input_tokens(),
            output_tokens=len(text) // 4,
        )


class FailingProvider:
    def __init__(self, name: str = "down", *, rate_limited: bool = False) -> None:
        self.name = name
        self.model = "none"
        self.calls = 0
        self._rate_limited = rate_limited

    async def complete(self, request: LLMRequest) -> LLMResponse:
        from faultline_investigator.llm.types import RateLimitedError

        self.calls += 1
        if self._rate_limited:
            raise RateLimitedError(self.name, "rate limited")
        raise ProviderError(self.name, "unavailable")
