import asyncio
import json
import uuid
from datetime import UTC, datetime

import aio_pika
import pytest
from aiohttp.test_utils import TestClient, TestServer

from notification_worker.events import OrderPlaced
from notification_worker.health import create_app
from notification_worker.settings import Settings
from notification_worker.worker import NotificationWorker, ProcessedEvents


class RecordingSender:
    def __init__(self, failures: int = 0) -> None:
        self.failures = failures
        self.sent: list[str] = []
        self.attempts = 0

    async def send(self, event: OrderPlaced) -> None:
        self.attempts += 1
        if self.attempts <= self.failures:
            raise RuntimeError("provider unavailable")
        self.sent.append(event.order.id)


def event(order_id: str | None = None, event_id: str | None = None) -> dict[str, object]:
    return {
        "eventId": event_id or str(uuid.uuid4()),
        "type": "order.placed",
        "occurredAt": datetime.now(UTC).isoformat(),
        "order": {
            "id": order_id or str(uuid.uuid4()),
            "customerId": "c1",
            "totalCents": 1999,
            "items": [{"sku": "SKU-1001", "qty": 1}],
        },
    }


async def publish(settings: Settings, body: bytes) -> None:
    connection = await aio_pika.connect(settings.rabbitmq_url)
    async with connection:
        channel = await connection.channel()
        exchange = await channel.get_exchange(settings.exchange)
        await exchange.publish(
            aio_pika.Message(body=body, message_id=str(uuid.uuid4())), routing_key="order.placed"
        )


async def queue_depth(settings: Settings, queue: str) -> int:
    connection = await aio_pika.connect(settings.rabbitmq_url)
    async with connection:
        channel = await connection.channel()
        declared = await channel.declare_queue(queue, passive=True)
        return declared.declaration_result.message_count or 0


async def eventually(check: object, within: float = 5.0) -> None:
    deadline = asyncio.get_running_loop().time() + within
    while True:
        if callable(check) and await check():
            return
        if asyncio.get_running_loop().time() > deadline:
            pytest.fail("condition not met in time")
        await asyncio.sleep(0.05)


async def start(settings: Settings, sender: RecordingSender) -> NotificationWorker:
    worker = NotificationWorker(settings, sender)
    await worker.start()
    return worker


async def test_sends_a_notification_for_order_placed(settings: Settings) -> None:
    sender = RecordingSender()
    worker = await start(settings, sender)
    try:
        payload = event(order_id="order-1")
        await publish(settings, json.dumps(payload).encode())

        async def sent() -> bool:
            return sender.sent == ["order-1"]

        await eventually(sent)
        assert await queue_depth(settings, settings.queue) == 0
    finally:
        await worker.stop()


async def test_duplicate_events_are_sent_once(settings: Settings) -> None:
    sender = RecordingSender()
    worker = await start(settings, sender)
    try:
        body = json.dumps(event(order_id="order-dup", event_id="evt-1")).encode()
        await publish(settings, body)
        await publish(settings, body)
        await asyncio.sleep(0.5)
        assert sender.sent == ["order-dup"]
    finally:
        await worker.stop()


async def test_failed_send_is_retried_after_a_delay(settings: Settings) -> None:
    sender = RecordingSender(failures=1)
    worker = await start(settings, sender)
    try:
        await publish(settings, json.dumps(event(order_id="order-retry")).encode())

        async def sent() -> bool:
            return sender.sent == ["order-retry"]

        await eventually(sent)
        assert sender.attempts == 2
    finally:
        await worker.stop()


async def test_gives_up_after_max_retries_and_dead_letters(settings: Settings) -> None:
    sender = RecordingSender(failures=99)
    worker = await start(settings, sender)
    try:
        await publish(settings, json.dumps(event(order_id="order-dead")).encode())

        async def dead_lettered() -> bool:
            return await queue_depth(settings, settings.dead_letter_queue) == 1

        await eventually(dead_lettered)
        assert sender.attempts == settings.max_retries + 1
        assert sender.sent == []
    finally:
        await worker.stop()


async def test_unparseable_messages_go_straight_to_the_dlq(settings: Settings) -> None:
    sender = RecordingSender()
    worker = await start(settings, sender)
    try:
        await publish(settings, b'{"not": "an order"}')

        async def dead_lettered() -> bool:
            return await queue_depth(settings, settings.dead_letter_queue) == 1

        await eventually(dead_lettered)
        assert sender.attempts == 0
    finally:
        await worker.stop()


def test_processed_events_is_bounded() -> None:
    seen = ProcessedEvents(capacity=2)
    for event_id in ("a", "b", "c"):
        seen.add(event_id)
    assert "a" not in seen
    assert "b" in seen
    assert "c" in seen


async def test_readiness_reflects_the_broker_connection() -> None:
    ready = False
    async with TestClient(TestServer(create_app(lambda: ready))) as client:
        assert (await client.get("/healthz")).status == 200
        assert (await client.get("/readyz")).status == 503
        ready = True
        assert (await client.get("/readyz")).status == 200
