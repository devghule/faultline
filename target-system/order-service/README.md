# order-service (NestJS)

Entry point of the target system. Port 8081.

```
POST /orders ─▶ reserve stock (inventory) ─▶ charge (payment) ─▶ confirm + outbox ─▶ RabbitMQ order.placed
                     │ 404/409: reject            │ 402/502: release reservation (compensation)
```

| Method | Path | Result |
|---|---|---|
| POST | `/orders` | `{ customerId, items: [{ sku, qty }] }` → **201** confirmed · **422** unknown item · **409** out of stock · **402** card declined · **503** a dependency was unavailable · **400** invalid |
| GET | `/orders/:id` | Order with status, total, payment id and failure reason |
| GET | `/healthz`, `/readyz` | Readiness checks Postgres only |

**Saga with compensation:** a failure after the reservation (decline, payment unavailable) releases the reserved stock.

**Transactional outbox:** confirming an order and writing its `order.placed` event happen in **one transaction**. A relay polls the outbox (`FOR UPDATE SKIP LOCKED`, safe with several replicas) and publishes with publisher confirms. If RabbitMQ is down, orders still succeed, events wait in the outbox (`outbox.backlog` gauge), and they are published automatically when the broker returns. Each publish continues the trace of the original request, so one order is **one trace** from HTTP request to notification.

**Calls:** inventory 1.5 s timeout, 2 retries; payment 5 s timeout, 1 retry. Both are idempotent on the order id, so retries are safe.

**Known trade-off:** if payment times out from order-service's point of view but the charge actually succeeded, the order is marked `failed` and the stock released, while the customer was charged. Production systems fix this with a reconciliation job against payment-service; out of scope for M1.

**Telemetry:** server, client, Postgres and producer spans; `orders.placed{order.status}`, `outbox.backlog`, `outbox.published`, `outbox.publish_failures`, `outbox.publish_lag`.
