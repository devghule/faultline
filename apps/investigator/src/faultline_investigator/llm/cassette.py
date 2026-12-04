"""Record/replay (ADR 0004): live runs record provider exchanges; evals replay them.

A cassette is a JSON file mapping request fingerprints to responses. Replay never
touches the network, so CI needs no keys and spends no quota.
"""

import json
from pathlib import Path

from faultline_investigator.llm.types import LLMRequest, LLMResponse, Provider, ProviderError


class Cassette:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.entries: dict[str, dict[str, object]] = {}
        if path.exists():
            self.entries = json.loads(path.read_text())["entries"]

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps({"version": 1, "entries": self.entries}, indent=1, sort_keys=True) + "\n"
        )


class RecordingProvider:
    def __init__(self, inner: Provider, cassette: Cassette) -> None:
        self.inner = inner
        self.name = inner.name
        self.model = inner.model
        self.cassette = cassette

    async def complete(self, request: LLMRequest) -> LLMResponse:
        resp = await self.inner.complete(request)
        key = request.fingerprint(self.name, self.model)
        self.cassette.entries[key] = {"purpose": request.purpose, "response": resp.model_dump()}
        self.cassette.save()
        return resp


class ReplayProvider:
    """Answers only from the cassette; a missing entry is a non-retryable error."""

    def __init__(self, name: str, model: str, cassette: Cassette) -> None:
        self.name = name
        self.model = model
        self.cassette = cassette

    async def complete(self, request: LLMRequest) -> LLMResponse:
        entry = self.cassette.entries.get(request.fingerprint(self.name, self.model))
        if entry is None:
            raise ProviderError(
                self.name, f"no recorded response for {request.purpose}", retryable=False
            )
        return LLMResponse.model_validate(entry["response"])
