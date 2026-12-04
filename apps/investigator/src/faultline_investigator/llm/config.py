"""Build the provider chain from settings (LLM_PROVIDER_ORDER)."""

from pathlib import Path

import httpx
from pydantic import BaseModel, SecretStr

from faultline_investigator.llm.cassette import Cassette, RecordingProvider, ReplayProvider
from faultline_investigator.llm.providers import GeminiProvider, OpenAICompatProvider
from faultline_investigator.llm.types import Provider


class LLMSettings(BaseModel):
    provider_order: str = "gemini,groq,openrouter"
    gemini_api_key: SecretStr = SecretStr("")
    gemini_model: str = "gemini-2.5-flash"
    groq_api_key: SecretStr = SecretStr("")
    groq_model: str = "llama-3.3-70b-versatile"
    openrouter_api_key: SecretStr = SecretStr("")
    openrouter_model: str = "meta-llama/llama-3.3-70b-instruct:free"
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
        models = {"gemini": s.gemini_model, "groq": s.groq_model, "openrouter": s.openrouter_model}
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
    if s.mode == "record":
        if not s.cassette_path:
            raise ValueError("record mode needs a cassette path")
        cassette = Cassette(Path(s.cassette_path))
        out = [RecordingProvider(p, cassette) for p in out]
    return out
