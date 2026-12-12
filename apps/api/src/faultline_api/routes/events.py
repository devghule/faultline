"""Live updates (ADR 0007): Postgres LISTEN on `faultline_events` -> Server-Sent Events.

One LISTEN connection per API process fans out to every browser tab through in-memory queues,
so Postgres connections stay flat however many people watch. Above `SSE_MAX_CLIENTS` new
streams get 503. Payloads are only IDs and kinds, so clients refetch through the normal API
(no telemetry is pushed over SSE). After a reconnect the client refetches (it may have missed
notifications while the listener was down).
"""

import asyncio
import contextlib
import json
import logging
from collections.abc import AsyncIterator
from typing import Annotated

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from faultline_api.auth import current_user
from faultline_api.notify import CHANNEL
from faultline_api.settings import Settings, get_settings

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["events"], dependencies=[Depends(current_user)])
HEARTBEAT_S = 15.0
QUEUE_SIZE = 100
RECONNECT_S = 3.0


class Broadcaster:
    """One LISTEN connection, many subscribers. Started on first subscribe."""

    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[str]] = set()
        self._task: asyncio.Task[None] | None = None

    @property
    def clients(self) -> int:
        return len(self._subscribers)

    def subscribe(self) -> asyncio.Queue[str]:
        queue: asyncio.Queue[str] = asyncio.Queue(maxsize=QUEUE_SIZE)
        self._subscribers.add(queue)
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._listen())
        return queue

    def unsubscribe(self, queue: asyncio.Queue[str]) -> None:
        self._subscribers.discard(queue)

    def publish(self, message: str) -> None:
        for queue in list(self._subscribers):
            try:
                queue.put_nowait(message)
            except asyncio.QueueFull:
                # A tab that cannot keep up gets a "reset" and refetches instead of piling up.
                with contextlib.suppress(asyncio.QueueEmpty):
                    while True:
                        queue.get_nowait()
                queue.put_nowait("event: reset\ndata: {}\n\n")

    async def _listen(self) -> None:
        url = get_settings().sync_database_url
        while self._subscribers:
            try:
                async with await psycopg.AsyncConnection.connect(url, autocommit=True) as conn:
                    await conn.execute(f"LISTEN {CHANNEL}")
                    async for note in conn.notifies():
                        try:
                            payload = json.loads(note.payload)
                        except json.JSONDecodeError:
                            continue
                        kind = payload.get("kind", "message")
                        self.publish(f"event: {kind}\ndata: {json.dumps(payload)}\n\n")
                        if not self._subscribers:
                            return
            except (psycopg.Error, OSError) as exc:
                log.warning("SSE listener lost Postgres, retrying: %s", exc)
                self.publish("event: reset\ndata: {}\n\n")
                await asyncio.sleep(RECONNECT_S)


broadcaster = Broadcaster()


async def event_stream(request: Request, queue: asyncio.Queue[str]) -> AsyncIterator[str]:
    try:
        yield "retry: 3000\n\n"
        while not await request.is_disconnected():
            try:
                yield await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_S)
            except TimeoutError:
                yield ": keep-alive\n\n"
    finally:
        broadcaster.unsubscribe(queue)


@router.get("/events")
async def events(
    request: Request, settings: Annotated[Settings, Depends(get_settings)]
) -> StreamingResponse:
    if broadcaster.clients >= settings.sse_max_clients:
        raise HTTPException(503, "too many live viewers; the page still works without live updates")
    queue = broadcaster.subscribe()
    return StreamingResponse(
        event_stream(request, queue),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
