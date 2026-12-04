"""Change notifications: Postgres NOTIFY on one channel; the API relays them to browsers (SSE)."""

import json
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

CHANNEL = "faultline_events"


async def notify(session: AsyncSession, kind: str, **payload: Any) -> None:
    """Delivered when the surrounding transaction commits (NOTIFY is transactional)."""
    body = json.dumps({"kind": kind, **payload}, default=str)
    await session.execute(
        text("SELECT pg_notify(:channel, :body)"), {"channel": CHANNEL, "body": body}
    )
