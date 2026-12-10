"""Stay inside free-tier rate limits (ADR 0012).

`PacedProvider` spaces calls to one provider and, after a 429, cools that provider
down instead of hammering it. The client then falls back to the next provider, and
waits only when every provider is cooling down (see `LLMClient.rate_limit_wait_s`).
"""

import asyncio
import time
from collections.abc import Awaitable, Callable

from faultline_investigator.llm.types import LLMRequest, LLMResponse, Provider, RateLimitedError

Clock = Callable[[], float]
Sleep = Callable[[float], Awaitable[None]]

# Minimum seconds between calls, a little under each free tier's requests per minute.
DEFAULT_INTERVALS: dict[str, float] = {
    "gemini": 7.0,  # ~10 RPM
    "groq": 2.5,  # 30 RPM
    "github": 4.5,  # 15 RPM (low-tier models)
    "openrouter": 3.5,  # 20 RPM
}
DEFAULT_COOLDOWN_S = 60.0
# After this many 429s in a row the provider is treated as out of quota for the day.
EXHAUSTED_AFTER = 4


class PacedProvider:
    def __init__(
        self,
        inner: Provider,
        min_interval_s: float,
        *,
        cooldown_s: float = DEFAULT_COOLDOWN_S,
        clock: Clock = time.monotonic,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self.inner = inner
        self.name = inner.name
        self.model = inner.model
        self.min_interval_s = min_interval_s
        self.cooldown_s = cooldown_s
        self._clock = clock
        self._sleep = sleep
        self._last = -1e9
        self._cool_until = 0.0
        self._strikes = 0
        self._lock = asyncio.Lock()

    @property
    def exhausted(self) -> bool:
        return self._strikes >= EXHAUSTED_AFTER

    def ready_in(self) -> float:
        """Seconds until this provider may be called again (inf when out of quota)."""
        if self.exhausted:
            return float("inf")
        return max(0.0, self._cool_until - self._clock())

    async def complete(self, request: LLMRequest) -> LLMResponse:
        wait = self.ready_in()
        if wait > 0:
            # Fail fast so the client can try the next provider.
            state = "out of quota" if self.exhausted else f"cooling down {wait:.0f}s"
            raise RateLimitedError(self.name, state, retry_after=wait)
        async with self._lock:
            gap = self._last + self.min_interval_s - self._clock()
            if gap > 0:
                await self._sleep(gap)
            self._last = self._clock()
            try:
                resp = await self.inner.complete(request)
            except RateLimitedError as exc:
                self._strikes += 1
                pause = exc.retry_after if exc.retry_after is not None else self.cooldown_s
                self._cool_until = self._clock() + max(pause, self.min_interval_s)
                raise
        self._strikes = 0
        return resp


def paced(providers: list[Provider], intervals: dict[str, float] | None = None) -> list[Provider]:
    table = intervals if intervals is not None else DEFAULT_INTERVALS
    return [PacedProvider(p, table.get(p.name, 3.0)) for p in providers]
