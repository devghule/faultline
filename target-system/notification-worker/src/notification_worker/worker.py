"""RabbitMQ consumer with delayed retries and a dead-letter queue.

Topology (declared idempotently on start):

    exchange `orders` (topic) --order.placed--> `notifications.order-placed`
    failed message  -> `notifications.order-placed.retry` (TTL = retry delay) -> main queue
    after max retries, or unparseable -> `notifications.order-placed.dlq`

Messages are acked only after they are handled (sent, retried or dead-lettered), so a crash
mid-processing redelivers them instead of losing them.
"""

import logging
import time
from collections import OrderedDict
from datetime import UTC, datetime

import aio_pika
from aio_pika.abc import AbstractIncomingMessage, AbstractRobustChannel, AbstractRobustConnection
from opentelemetry import metrics, trace
from pydantic import ValidationError

from notification_worker.events import OrderPlaced
from notification_worker.sender import Sender
from notification_worker.settings import Settings

log = logging.getLogger(__name__)
meter = metrics.get_meter("notification-worker")
processed = meter.create_counter(
    "notifications.processed", description="Messages handled, by outcome"
)
processing_duration = meter.create_histogram(
    "notifications.processing.duration", unit="s", description="Time to handle one message"
)
delivery_lag = meter.create_histogram(
    "notifications.delivery_lag",
    unit="s",
    description="Time from order confirmation to notification sent (SLO: 99% under 30 s)",
    explicit_bucket_boundaries_advisory=[0.5, 1, 2, 5, 10, 20, 30, 60, 120, 300],
)

RETRY_HEADER = "x-retry-count"
REMEMBERED_EVENTS = 10_000


class ProcessedEvents:
    """Bounded memory of handled event ids: redeliveries and duplicate publishes are not re-sent."""

    def __init__(self, capacity: int = REMEMBERED_EVENTS) -> None:
        self._ids: OrderedDict[str, None] = OrderedDict()
        self._capacity = capacity

    def __contains__(self, event_id: str) -> bool:
        return event_id in self._ids

    def add(self, event_id: str) -> None:
        self._ids[event_id] = None
        if len(self._ids) > self._capacity:
            self._ids.popitem(last=False)


class NotificationWorker:
    def __init__(self, settings: Settings, sender: Sender) -> None:
        self.settings = settings
        self.sender = sender
        self.processed = ProcessedEvents()
        self.connection: AbstractRobustConnection | None = None
        self.channel: AbstractRobustChannel | None = None

    @property
    def ready(self) -> bool:
        return self.connection is not None and not self.connection.is_closed

    async def start(self) -> None:
        s = self.settings
        self.connection = await aio_pika.connect_robust(s.rabbitmq_url, timeout=5)
        channel = await self.connection.channel()
        self.channel = channel
        await channel.set_qos(prefetch_count=s.prefetch)

        exchange = await channel.declare_exchange(
            s.exchange, aio_pika.ExchangeType.TOPIC, durable=True
        )
        queue = await channel.declare_queue(s.queue, durable=True)
        await queue.bind(exchange, routing_key="order.placed")
        await channel.declare_queue(
            s.retry_queue,
            durable=True,
            arguments={
                "x-message-ttl": s.retry_delay_ms,
                "x-dead-letter-exchange": "",
                "x-dead-letter-routing-key": s.queue,
            },
        )
        await channel.declare_queue(s.dead_letter_queue, durable=True)
        await queue.consume(self.handle)
        log.info("consuming %s (prefetch %d)", s.queue, s.prefetch)

    async def stop(self) -> None:
        if self.connection is not None:
            await self.connection.close()

    async def handle(self, message: AbstractIncomingMessage) -> None:
        started = time.perf_counter()
        outcome = await self._process(message)
        processed.add(1, {"outcome": outcome})
        processing_duration.record(time.perf_counter() - started, {"outcome": outcome})

    async def _process(self, message: AbstractIncomingMessage) -> str:
        span = trace.get_current_span()
        try:
            event = OrderPlaced.model_validate_json(message.body)
        except ValidationError as err:
            log.error(
                "invalid order.placed message %s, dead-lettering: %s",
                message.message_id,
                err.errors()[:3],
            )
            await self._republish(message, self.settings.dead_letter_queue, retries=0)
            await message.ack()
            return "invalid"

        span.set_attribute("order.id", event.order.id)
        if event.event_id in self.processed:
            await message.ack()
            return "duplicate"

        try:
            await self.sender.send(event)
        except Exception as err:
            retries = _retry_count(message)
            span.record_exception(err)
            if retries < self.settings.max_retries:
                log.warning(
                    "send failed for order %s (attempt %d), retrying: %s",
                    event.order.id,
                    retries + 1,
                    err,
                )
                await self._republish(message, self.settings.retry_queue, retries=retries + 1)
                await message.ack()
                return "retried"
            log.error(
                "send failed for order %s after %d attempts, dead-lettering: %s",
                event.order.id,
                retries + 1,
                err,
            )
            await self._republish(message, self.settings.dead_letter_queue, retries=retries)
            await message.ack()
            return "dead_lettered"

        self.processed.add(event.event_id)
        delivery_lag.record((datetime.now(UTC) - event.occurred_at).total_seconds())
        await message.ack()
        return "sent"

    async def _republish(self, message: AbstractIncomingMessage, queue: str, retries: int) -> None:
        """Copies the message (body, id, headers incl. trace context) to `queue`."""
        if self.channel is None:
            raise RuntimeError("worker not started")
        headers = dict(message.headers or {})
        headers[RETRY_HEADER] = retries
        await self.channel.default_exchange.publish(
            aio_pika.Message(
                body=message.body,
                headers=headers,
                message_id=message.message_id,
                content_type=message.content_type,
                timestamp=message.timestamp,
                delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
            ),
            routing_key=queue,
        )


def _retry_count(message: AbstractIncomingMessage) -> int:
    value = (message.headers or {}).get(RETRY_HEADER, 0)
    return value if isinstance(value, int) else 0
