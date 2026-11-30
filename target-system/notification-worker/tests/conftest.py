import os
import uuid
from collections.abc import Iterator

import pytest

from notification_worker.settings import Settings


@pytest.fixture(scope="session")
def rabbitmq_url() -> Iterator[str]:
    """Real RabbitMQ: TEST_RABBITMQ_URL locally, Testcontainers in CI."""
    if url := os.environ.get("TEST_RABBITMQ_URL"):
        yield url
        return
    from testcontainers.rabbitmq import RabbitMqContainer

    with RabbitMqContainer("rabbitmq:4.1-alpine") as rabbit:
        params = rabbit.get_connection_params()
        yield f"amqp://guest:guest@{params.host}:{params.port}/"


@pytest.fixture
def settings(rabbitmq_url: str) -> Settings:
    """Isolated exchange and queues per test."""
    suffix = uuid.uuid4().hex[:8]
    return Settings(
        rabbitmq_url=rabbitmq_url,
        exchange=f"test-orders-{suffix}",
        queue=f"test-notifications-{suffix}",
        retry_delay_ms=100,
        max_retries=2,
        send_latency_ms=0,
        otel_sdk_disabled=True,
    )
