"""Provider-neutral request/response types."""

import hashlib
import json
from typing import Literal, Protocol

from pydantic import BaseModel, Field


class Message(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


class LLMRequest(BaseModel):
    messages: list[Message]
    json_output: bool = True
    temperature: float = Field(default=0.1, ge=0, le=1)
    max_output_tokens: int = Field(default=2048, gt=0, le=8192)
    # Logical step name for tracing and budgets, e.g. "triage".
    purpose: str = "call"

    def fingerprint(self, provider: str, model: str) -> str:
        """Stable hash used for the cache and record/replay cassettes."""
        body = json.dumps(
            {
                "provider": provider,
                "model": model,
                "messages": [m.model_dump() for m in self.messages],
                "json": self.json_output,
                "temperature": self.temperature,
                "max": self.max_output_tokens,
            },
            sort_keys=True,
        )
        return hashlib.sha256(body.encode()).hexdigest()

    def estimated_input_tokens(self) -> int:
        # ~4 chars per token; only used to refuse calls that would blow the budget.
        return sum(len(m.content) for m in self.messages) // 4 + 16


class LLMResponse(BaseModel):
    text: str
    provider: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cached: bool = False
    latency_ms: float = 0.0

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


class ProviderError(Exception):
    """A provider failed; `retryable` means another provider may succeed."""

    def __init__(self, provider: str, message: str, *, retryable: bool = True) -> None:
        super().__init__(f"{provider}: {message}")
        self.provider = provider
        self.retryable = retryable


class RateLimitedError(ProviderError):
    """HTTP 429 or overload. `retry_after` is the provider's hint in seconds, if it sent one."""

    def __init__(self, provider: str, message: str, *, retry_after: float | None = None) -> None:
        super().__init__(provider, message)
        self.retry_after = retry_after


class Provider(Protocol):
    name: str
    model: str

    async def complete(self, request: LLMRequest) -> LLMResponse: ...
