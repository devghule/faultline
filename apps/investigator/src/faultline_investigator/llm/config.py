"""Build the provider chain from settings (LLM_PROVIDER_ORDER)."""

from pathlib import Path

import httpx
from pydantic import BaseModel, SecretStr

from faultline_investigator.llm.cassette import Cassette, RecordingProvider, ReplayProvider
from faultline_investigator.llm.pacing import paced
from faultline_investigator.llm.providers import GeminiProvider, OpenAICompatProvider
from faultline_investigator.llm.types import Provider


class LLMSettings(BaseModel):
    provider_order: str = "gemini,groq,github,openrouter"
    gemini_api_key: SecretStr = SecretStr("")
    gemini_model: str = "gemini-2.5-flash"
    groq_api_key: SecretStr = SecretStr("")
    groq_model: str = "llama-3.3-70b-versatile"
    openrouter_api_key: SecretStr = SecretStr("")
    openrouter_model: str = "meta-llama/llama-3.3-70b-instruct:free"
    # GitHub Models (ADR 0012): a GitHub token with models:read; in Actions, GITHUB_TOKEN.
    github_models_token: SecretStr = SecretStr("")
    github_model: str = "openai/gpt-4.1-mini"
    # Space calls and cool down rate-limited providers (free-tier limits).
    pace: bool = True
    # "live" | "record" | "replay"
    mode: str = "live"
    cassette_path: str | None = None


def build_providers(s: LLMSettings, client: httpx.AsyncClient) -> list[Provider]:
    """Providers in order; ones without a key are skipped (replay needs no keys)."""
    names = [n.strip() for n in s.provider_order.split(",") if n.strip()]
    if s.mode == "replay":
        if not s.cassette_path:
            raise ValueError("replay mode needs a cassette path")
        cassette = Cassette(Path(s.cassette_path))
        models = _models(s)
        return [ReplayProvider(n, models[n], cassette) for n in names if n in models]
    out: list[Provider] = []
    for name in names:
        if name == "gemini" and s.gemini_api_key.get_secret_value():
            out.append(GeminiProvider(s.gemini_api_key.get_secret_value(), s.gemini_model, client))
        elif name == "groq" and s.groq_api_key.get_secret_value():
            out.append(
                OpenAICompatProvider(
                    "groq",
                    "https://api.groq.com/openai/v1",
                    s.groq_api_key.get_secret_value(),
                    s.groq_model,
                    client,
                )
            )
        elif name == "openrouter" and s.openrouter_api_key.get_secret_value():
            out.append(
                OpenAICompatProvider(
                    "openrouter",
                    "https://openrouter.ai/api/v1",
                    s.openrouter_api_key.get_secret_value(),
                    s.openrouter_model,
                    client,
                )
            )
        elif name == "github" and s.github_models_token.get_secret_value():
            out.append(
                OpenAICompatProvider(
                    "github",
                    "https://models.github.ai/inference",
                    s.github_models_token.get_secret_value(),
                    s.github_model,
                    client,
                )
            )
    if s.pace:
        out = paced(out)
    if s.mode == "record":
        if not s.cassette_path:
            raise ValueError("record mode needs a cassette path")
        out = recording(out, Cassette(Path(s.cassette_path)))
    return out


def recording(providers: list[Provider], cassette: Cassette) -> list[Provider]:
    """Record successful exchanges; wraps outside pacing so 429s are never recorded."""
    return [RecordingProvider(p, cassette) for p in providers]


def _models(s: LLMSettings) -> dict[str, str]:
    return {
        "gemini": s.gemini_model,
        "groq": s.groq_model,
        "github": s.github_model,
        "openrouter": s.openrouter_model,
    }
