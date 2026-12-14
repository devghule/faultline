"""HTTP clients for the free providers (ADR 0004). No vendor SDKs."""

import time
from typing import Any

import httpx

from faultline_investigator.llm.types import (
    LLMRequest,
    LLMResponse,
    ProviderError,
    RateLimitedError,
)

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta"


def _retry_after(resp: httpx.Response) -> float | None:
    """Seconds to wait from Retry-After (or Gemini's RetryInfo), if the provider says."""
    header = resp.headers.get("retry-after")
    if header:
        try:
            return max(0.0, float(header))
        except ValueError:
            pass
    try:
        details = resp.json().get("error", {}).get("details", [])
    except ValueError:
        return None
    for d in details if isinstance(details, list) else []:
        delay = d.get("retryDelay") if isinstance(d, dict) else None
        if isinstance(delay, str) and delay.endswith("s"):
            try:
                return max(0.0, float(delay[:-1]))
            except ValueError:
                pass
    return None


def _raise_for(provider: str, resp: httpx.Response) -> None:
    if resp.status_code == 429:
        raise RateLimitedError(provider, "rate limited", retry_after=_retry_after(resp))
    if resp.status_code in (502, 503, 504):
        raise RateLimitedError(provider, f"overloaded ({resp.status_code})")
    if resp.status_code in (401, 403):
        raise ProviderError(provider, f"auth failed ({resp.status_code})")
    if resp.status_code >= 400:
        raise ProviderError(provider, f"HTTP {resp.status_code}")


def _body(provider: str, resp: httpx.Response) -> Any:
    """A 200 whose body is not JSON (an HTML error page, an empty body) is a provider failure:
    fall back to the next provider instead of crashing the run."""
    try:
        return resp.json()
    except ValueError as exc:
        raise ProviderError(provider, "response body is not JSON") from exc


class GeminiProvider:
    name = "gemini"

    def __init__(self, api_key: str, model: str, client: httpx.AsyncClient) -> None:
        self.model = model
        self._key = api_key
        self._http = client

    async def complete(self, request: LLMRequest) -> LLMResponse:
        system = "\n\n".join(m.content for m in request.messages if m.role == "system")
        contents = [
            {"role": "model" if m.role == "assistant" else "user", "parts": [{"text": m.content}]}
            for m in request.messages
            if m.role != "system"
        ]
        body: dict[str, object] = {
            "contents": contents,
            "generationConfig": {
                "temperature": request.temperature,
                "maxOutputTokens": request.max_output_tokens,
                **({"responseMimeType": "application/json"} if request.json_output else {}),
            },
        }
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        start = time.perf_counter()
        try:
            resp = await self._http.post(
                f"{GEMINI_URL}/models/{self.model}:generateContent",
                json=body,
                headers={"x-goog-api-key": self._key},
            )
        except httpx.HTTPError as exc:
            raise ProviderError(self.name, f"transport error: {type(exc).__name__}") from exc
        _raise_for(self.name, resp)
        data = _body(self.name, resp)
        try:
            parts = data["candidates"][0]["content"]["parts"]
            text = "".join(p.get("text", "") for p in parts)
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError(self.name, "empty or blocked response") from exc
        usage = data.get("usageMetadata", {})
        return LLMResponse(
            text=text,
            provider=self.name,
            model=self.model,
            input_tokens=int(usage.get("promptTokenCount", 0)),
            output_tokens=int(usage.get("candidatesTokenCount", 0)),
            latency_ms=(time.perf_counter() - start) * 1000,
        )


class OpenAICompatProvider:
    """Groq, OpenRouter and GitHub Models speak the OpenAI chat-completions format."""

    def __init__(
        self, name: str, base_url: str, api_key: str, model: str, client: httpx.AsyncClient
    ) -> None:
        self.name = name
        self.model = model
        self._url = f"{base_url.rstrip('/')}/chat/completions"
        self._key = api_key
        self._http = client

    async def complete(self, request: LLMRequest) -> LLMResponse:
        body: dict[str, object] = {
            "model": self.model,
            "messages": [m.model_dump() for m in request.messages],
            "temperature": request.temperature,
            "max_tokens": request.max_output_tokens,
        }
        if request.json_output:
            body["response_format"] = {"type": "json_object"}
        start = time.perf_counter()
        try:
            resp = await self._http.post(
                self._url, json=body, headers={"Authorization": f"Bearer {self._key}"}
            )
        except httpx.HTTPError as exc:
            raise ProviderError(self.name, f"transport error: {type(exc).__name__}") from exc
        _raise_for(self.name, resp)
        data = _body(self.name, resp)
        try:
            text = data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError(self.name, "malformed response") from exc
        usage = data.get("usage") or {}
        return LLMResponse(
            text=text,
            provider=self.name,
            model=self.model,
            input_tokens=int(usage.get("prompt_tokens", 0)),
            output_tokens=int(usage.get("completion_tokens", 0)),
            latency_ms=(time.perf_counter() - start) * 1000,
        )


class GeminiEmbedder:
    """768-dim embeddings (matches incidents.embedding)."""

    def __init__(
        self, api_key: str, client: httpx.AsyncClient, model: str = "gemini-embedding-001"
    ) -> None:
        self.model = model
        self._key = api_key
        self._http = client

    async def embed(self, text: str, dims: int = 768) -> list[float]:
        resp = await self._http.post(
            f"{GEMINI_URL}/models/{self.model}:embedContent",
            json={"content": {"parts": [{"text": text[:8000]}]}, "outputDimensionality": dims},
            headers={"x-goog-api-key": self._key},
        )
        _raise_for("gemini", resp)
        values = resp.json()["embedding"]["values"]
        return [float(v) for v in values]
