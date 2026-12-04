"""₹0/month, shown (ADR 0011): live usage where it is measurable, plus every free-tier limit."""

from datetime import UTC, datetime
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from faultline_api.auth import current_user
from faultline_api.db import get_session
from faultline_api.models import LlmDailyUsage
from faultline_api.settings import Settings, get_settings

router = APIRouter(prefix="/api", tags=["costs"], dependencies=[Depends(current_user)])

# What the project runs on and the free limit it stays within. Cost is ₹0 for each.
FREE_TIERS: list[dict[str, str]] = [
    {
        "service": "Oracle Cloud Always Free",
        "use": "k3s node (Arm A1)",
        "limit": "4 OCPU, 24 GB RAM, 200 GB block storage, 10 TB egress/month",
    },
    {"service": "Oracle Object Storage", "use": "Terraform state", "limit": "20 GB (Always Free)"},
    {
        "service": "GitHub Actions",
        "use": "CI, nightly Chaos Lab, image builds",
        "limit": "unlimited minutes on public repositories",
    },
    {
        "service": "GitHub Container Registry",
        "use": "8 multi-arch images",
        "limit": "free for public packages",
    },
    {
        "service": "Google Gemini API",
        "use": "primary LLM + embeddings",
        "limit": "free tier (per-minute and per-day request limits)",
    },
    {"service": "Groq", "use": "fallback LLM", "limit": "free tier (per-minute token limits)"},
    {
        "service": "OpenRouter",
        "use": "second fallback LLM",
        "limit": "free models (daily request cap)",
    },
    {"service": "DuckDNS", "use": "domain", "limit": "free subdomains"},
    {"service": "Let's Encrypt", "use": "TLS certificates", "limit": "free"},
]


async def _prometheus_scalar(http: httpx.AsyncClient, url: str, query: str) -> float | None:
    try:
        resp = await http.get(f"{url}/api/v1/query", params={"query": query})
        resp.raise_for_status()
        result = resp.json()["data"]["result"]
        return float(result[0]["value"][1]) if result else None
    except (httpx.HTTPError, KeyError, ValueError, IndexError):
        return None


@router.get("/costs")
async def costs(
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    usage = await session.get(LlmDailyUsage, datetime.now(UTC).date())
    db_bytes = await session.scalar(text("SELECT pg_database_size(current_database())"))
    async with httpx.AsyncClient(timeout=5) as http:
        tsdb = await _prometheus_scalar(
            http,
            settings.prometheus_url,
            "sum(prometheus_tsdb_storage_blocks_bytes)"
            " + sum(prometheus_tsdb_head_chunks_storage_size_bytes)",
        )
    return {
        "monthly_cost_inr": 0,
        "live": {
            "llm_tokens_today": usage.tokens if usage else 0,
            "llm_daily_budget": settings.llm_max_daily_tokens,
            "faultline_db_bytes": int(db_bytes or 0),
            "prometheus_tsdb_bytes": None if tsdb is None else int(tsdb),
        },
        "free_tiers": FREE_TIERS,
    }
