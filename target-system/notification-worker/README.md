# notification-worker (Python)

Consumes `order.placed` from RabbitMQ and sends a (simulated) order confirmation. Health on port 8084.

```
exchange orders (topic) ──order.placed──▶ notifications.order-placed ──▶ worker
                                              ▲            │ send failed (attempt < max)
                                              │ TTL 5 s     ▼
                                   notifications.order-placed.retry
                     after max retries, or unparseable ──▶ notifications.order-placed.dlq
```

- **At-least-once:** messages are acked only after they are sent, retried or dead-lettered; prefetch 20.
- **Idempotent:** handled event ids are remembered (bounded LRU), so redeliveries are not re-sent.
- **Delayed retries** via a TTL queue that dead-letters back to the main queue (`x-retry-count` header); 3 retries, then the DLQ.
- **Poison messages** (invalid JSON or contract) go straight to the DLQ.
- **Tracing:** the consumer span continues the trace injected by order-service, and logs carry its `trace_id`.
- **Metrics:** `notifications.processed{outcome}`, `notifications.processing.duration`, `notifications.delivery_lag` (SLO: 99% under 30 s). Queue depths come from RabbitMQ's Prometheus plugin.

```bash
uv run pytest target-system/notification-worker   # real RabbitMQ (Testcontainers, or TEST_RABBITMQ_URL)
```
