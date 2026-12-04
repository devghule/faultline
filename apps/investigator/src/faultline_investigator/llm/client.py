"""LLMClient: fallback across providers, budgets, cache, tracing, structured output."""

import json
import logging
from dataclasses import dataclass, field
from typing import TypeVar

from opentelemetry import trace
from pydantic import BaseModel, ValidationError

from faultline_investigator.llm.budget import Budget
from faultline_investigator.llm.cache import ResponseCache
from faultline_investigator.llm.types import (
    LLMRequest,
    LLMResponse,
    Message,
    Provider,
    ProviderError,
)

log = logging.getLogger(__name__)
tracer = trace.get_tracer("faultline.llm")
T = TypeVar("T", bound=BaseModel)


class AllProvidersFailedError(Exception):
    def __init__(self, errors: list[str]) -> None:
        super().__init__(
            "all providers failed: " + "; ".join(errors) if errors else "no provider configured"
        )
        self.errors = errors


@dataclass
class CallRecord:
    purpose: str
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    cached: bool
    latency_ms: float
    ok: bool
    error: str | None = None


@dataclass
class LLMClient:
    providers: list[Provider]
    budget: Budget = field(default_factory=Budget)
    cache: ResponseCache | None = None
    calls: list[CallRecord] = field(default_factory=list)

    async def complete(self, request: LLMRequest) -> LLMResponse:
        errors: list[str] = []
        for provider in self.providers:
            try:
                return await self._call(provider, request)
            except ProviderError as exc:
                errors.append(str(exc))
                self.calls.append(
                    CallRecord(
                        request.purpose,
                        provider.name,
                        provider.model,
                        0,
                        0,
                        False,
                        0.0,
                        False,
                        str(exc),
                    )
                )
                if not exc.retryable:
                    continue
        raise AllProvidersFailedError(errors)

    async def _call(self, provider: Provider, request: LLMRequest) -> LLMResponse:
        key = request.fingerprint(provider.name, provider.model)
        if self.cache is not None and (hit := await self.cache.get(key)) is not None:
            resp = hit.model_copy(update={"cached": True})
            self.calls.append(self._record(request, resp))
            return resp
        await self.budget.check_llm(
            request.estimated_input_tokens() + request.max_output_tokens // 4
        )
        with tracer.start_as_current_span(f"llm.{request.purpose}") as span:
            # Attributes only: prompts and outputs carry telemetry and are never exported.
            span.set_attribute("gen_ai.system", provider.name)
            span.set_attribute("gen_ai.request.model", provider.model)
            resp = await provider.complete(request)
            span.set_attribute("gen_ai.usage.input_tokens", resp.input_tokens)
            span.set_attribute("gen_ai.usage.output_tokens", resp.output_tokens)
        await self.budget.record_llm(resp.total_tokens)
        if self.cache is not None:
            await self.cache.set(key, resp)
        self.calls.append(self._record(request, resp))
        return resp

    @staticmethod
    def _record(request: LLMRequest, resp: LLMResponse) -> CallRecord:
        return CallRecord(
            request.purpose,
            resp.provider,
            resp.model,
            resp.input_tokens,
            resp.output_tokens,
            resp.cached,
            resp.latency_ms,
            True,
        )

    async def structured(self, request: LLMRequest, schema: type[T]) -> tuple[T, LLMResponse]:
        """JSON output validated against `schema`; one repair attempt per provider."""
        errors: list[str] = []
        for provider in self.providers:
            attempt = request
            for _ in range(2):
                try:
                    resp = await self._call(provider, attempt)
                except ProviderError as exc:
                    errors.append(str(exc))
                    self.calls.append(
                        CallRecord(
                            request.purpose,
                            provider.name,
                            provider.model,
                            0,
                            0,
                            False,
                            0.0,
                            False,
                            str(exc),
                        )
                    )
                    break
                try:
                    return schema.model_validate(json.loads(_strip_fences(resp.text))), resp
                except (json.JSONDecodeError, ValidationError) as exc:
                    problem = str(exc).splitlines()[0][:300]
                    errors.append(f"{provider.name}: invalid output ({problem})")
                    attempt = request.model_copy(
                        update={
                            "messages": [
                                *request.messages,
                                Message(role="assistant", content=resp.text[:4000]),
                                Message(
                                    role="user",
                                    content="That was not valid JSON for the required schema "
                                    f"({problem}). Reply with corrected JSON only.",
                                ),
                            ]
                        }
                    )
        raise AllProvidersFailedError(errors)


def _strip_fences(text: str) -> str:
    t = text.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1] if "\n" in t else ""
        t = t.rsplit("```", 1)[0]
    return t.strip()
