"""Budgets enforced before every call (ADR 0004/0008)."""

from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Protocol


class BudgetExceededError(Exception):
    def __init__(self, kind: str, used: int, limit: int) -> None:
        super().__init__(f"{kind} budget exceeded: {used}/{limit}")
        self.kind = kind


class DailyUsage(Protocol):
    """Token usage per UTC day, shared across runs (the API backs this with Postgres)."""

    async def used_today(self) -> int: ...
    async def add(self, tokens: int) -> None: ...


class InMemoryDailyUsage:
    def __init__(self) -> None:
        self._day: date = datetime.now(UTC).date()
        self._used = 0

    def _roll(self) -> None:
        today = datetime.now(UTC).date()
        if today != self._day:
            self._day, self._used = today, 0

    async def used_today(self) -> int:
        self._roll()
        return self._used

    async def add(self, tokens: int) -> None:
        self._roll()
        self._used += tokens


@dataclass
class Budget:
    """Per-run limits; `daily` caps all runs together."""

    max_llm_calls: int = 8
    max_tokens: int = 60_000
    max_tool_calls: int = 8
    max_daily_tokens: int = 500_000
    daily: DailyUsage = field(default_factory=InMemoryDailyUsage)
    llm_calls: int = 0
    tokens: int = 0
    tool_calls: int = 0

    async def check_llm(self, estimated_tokens: int) -> None:
        if self.llm_calls >= self.max_llm_calls:
            raise BudgetExceededError("llm_calls", self.llm_calls, self.max_llm_calls)
        if self.tokens + estimated_tokens > self.max_tokens:
            raise BudgetExceededError("tokens", self.tokens + estimated_tokens, self.max_tokens)
        today = await self.daily.used_today()
        if today + estimated_tokens > self.max_daily_tokens:
            raise BudgetExceededError(
                "daily_tokens", today + estimated_tokens, self.max_daily_tokens
            )

    async def record_llm(self, tokens: int) -> None:
        self.llm_calls += 1
        self.tokens += tokens
        await self.daily.add(tokens)

    def take_tool_call(self) -> None:
        if self.tool_calls >= self.max_tool_calls:
            raise BudgetExceededError("tool_calls", self.tool_calls, self.max_tool_calls)
        self.tool_calls += 1

    def usage(self) -> dict[str, int]:
        return {"llm_calls": self.llm_calls, "tokens": self.tokens, "tool_calls": self.tool_calls}
