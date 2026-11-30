import asyncio
import logging
from typing import Protocol

from notification_worker.events import OrderPlaced

log = logging.getLogger(__name__)


class Sender(Protocol):
    async def send(self, event: OrderPlaced) -> None: ...


class SimulatedSender:
    """Stands in for an email/SMS provider: takes a little time, then logs the notification."""

    def __init__(self, latency_ms: int) -> None:
        self._latency_s = latency_ms / 1000

    async def send(self, event: OrderPlaced) -> None:
        await asyncio.sleep(self._latency_s)
        log.info(
            "order confirmation sent to customer %s for order %s (%d items)",
            event.order.customer_id,
            event.order.id,
            len(event.order.items),
        )
