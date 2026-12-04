"""Live updates (ADR 0007): Postgres LISTEN on `faultline_events` → Server-Sent Events.

Each SSE connection holds one Postgres connection; payloads are only IDs and kinds,
so clients refetch through the normal API (no telemetry is pushed over SSE).
"""

import asyncio
import json
from collections.abc import AsyncIterator

import psycopg
from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from faultline_api.auth import current_user
from faultline_api.notify import CHANNEL
from faultline_api.settings import get_settings

router = APIRouter(prefix="/api", tags=["events"], dependencies=[Depends(current_user)])
HEARTBEAT_S = 15.0


async def event_stream(request: Request) -> AsyncIterator[str]:
    url = get_settings().sync_database_url
    async with await psycopg.AsyncConnection.connect(url, autocommit=True) as conn:
        await conn.execute(f"LISTEN {CHANNEL}")
        yield "retry: 3000\n\n"
        gen = conn.notifies(timeout=HEARTBEAT_S)
        while not await request.is_disconnected():
            got_any = False
            async for note in gen:
                got_any = True
                try:
                    payload = json.loads(note.payload)
                except json.JSONDecodeError:
                    continue
                yield f"event: {payload.get('kind', 'message')}\ndata: {json.dumps(payload)}\n\n"
                if await request.is_disconnected():
                    return
            if not got_any:
                yield ": keep-alive\n\n"
            gen = conn.notifies(timeout=HEARTBEAT_S)
            await asyncio.sleep(0)


@router.get("/events")
async def events(request: Request) -> StreamingResponse:
    return StreamingResponse(
        event_stream(request),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
