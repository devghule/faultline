# payment-service (NestJS)

Charges orders through the payment gateway (a third-party API, mocked by `payment-gateway-mock`). Port 8082.

| Method | Path | Result |
|---|---|---|
| POST | `/payments` | `{ orderId, amountCents, currency?, idempotencyKey? }`. **201** approved · **200** replay of a settled payment · **402** card declined · **409** same payment still in progress (`Retry-After: 1`) · **502** gateway unavailable (safe to retry with the same key) · **400** invalid |
| GET | `/payments/:id` | Payment by id |
| GET | `/healthz`, `/readyz` | Readiness checks Postgres only (see below) |

**Idempotency:** the first call claims the key (default: `orderId`) with a `pending` row; the gateway is then called **outside** any DB transaction, so a slow vendor never holds a DB connection. Replays return the settled result; a `failed` payment is retried under the same payment id, and the gateway dedupes on it, so a customer is never charged twice (tested with concurrent requests).

**Gateway calls:** 2 s timeout per attempt, 1 retry on network errors/timeouts/502/503/504 (backoff + jitter). A plain 500 is not retried.

**Why the gateway isn't a readiness check:** a vendor outage must show up as failed payments (502s), not take the service out of the load balancer.

**Telemetry:** server spans, Postgres spans, client spans for gateway calls (`http.client.request.duration`), `payments.processed{payment.status}`, logs with `trace_id`.
