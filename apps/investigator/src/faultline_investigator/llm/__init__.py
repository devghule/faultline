"""Faultline's own LLM layer (ADR 0003/0004/0008).

Providers, fallback, budgets, caching, tracing, structured output and record/replay
live here. LangGraph nodes call `LLMClient`; nothing calls a provider directly.
"""

from faultline_investigator.llm.budget import (
    Budget,
    BudgetExceededError,
    DailyUsage,
    InMemoryDailyUsage,
)
from faultline_investigator.llm.cache import InMemoryCache, ResponseCache
from faultline_investigator.llm.client import AllProvidersFailedError, LLMClient
from faultline_investigator.llm.types import (
    LLMRequest,
    LLMResponse,
    Message,
    Provider,
    ProviderError,
    RateLimitedError,
)

__all__ = [
    "AllProvidersFailedError",
    "Budget",
    "BudgetExceededError",
    "DailyUsage",
    "InMemoryCache",
    "InMemoryDailyUsage",
    "LLMClient",
    "LLMRequest",
    "LLMResponse",
    "Message",
    "Provider",
    "ProviderError",
    "RateLimitedError",
    "ResponseCache",
]
