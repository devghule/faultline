"""Response cache keyed by (provider, model, prompt hash, params)."""

from collections import OrderedDict
from typing import Protocol

from faultline_investigator.llm.types import LLMResponse


class ResponseCache(Protocol):
    async def get(self, key: str) -> LLMResponse | None: ...
    async def set(self, key: str, value: LLMResponse) -> None: ...


class InMemoryCache:
    def __init__(self, max_items: int = 512) -> None:
        self._items: OrderedDict[str, LLMResponse] = OrderedDict()
        self._max = max_items

    async def get(self, key: str) -> LLMResponse | None:
        hit = self._items.get(key)
        if hit is not None:
            self._items.move_to_end(key)
        return hit

    async def set(self, key: str, value: LLMResponse) -> None:
        self._items[key] = value
        self._items.move_to_end(key)
        while len(self._items) > self._max:
            self._items.popitem(last=False)
