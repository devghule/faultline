# inventory-service (NestJS)

Stock levels and reservations. **Postgres is the source of truth; Redis caches reads** (cache-aside, 30 s TTL). Port 8083.

| Method | Path | Notes |
|---|---|---|
| GET | `/items` | All items (cached) |
| GET | `/items/:sku` | One item (cached); 404 if unknown |
| POST | `/reservations` | `{ orderId, items: [{ sku, qty }] }`. 201 created, 200 replay (idempotent on `orderId`), 404 unknown SKU, 409 insufficient stock |
| GET | `/reservations/:orderId` | Reservation with line prices and total |
| DELETE | `/reservations/:orderId` | Release and restore stock (idempotent, 204) |
| GET | `/healthz`, `/readyz` | Liveness; readiness checks Postgres and Redis |

**Correctness:** each decrement is a conditional `UPDATE ... WHERE stock >= qty` inside one transaction, with rows locked in SKU order, so concurrent orders can never oversell (tested: 40 racing orders for 50 units, exactly 25 succeed).

**Degraded mode:** if Redis is down, reads fall back to Postgres and log a warning; `/readyz` reports not ready.

**Background job:** `inventory.restock` tops up low stock every 60 s so continuous load never drains the catalogue. `SKU-1020` is a limited item and is never restocked.

**Telemetry:** HTTP, Postgres and Redis spans; `http.server.request.duration`, `db.client.*` pool metrics, `inventory.cache.lookups`, `inventory.reservations`, Node event-loop metrics; JSON logs with `trace_id`.

```bash
pnpm --filter @faultline/inventory-service test   # integration tests (Testcontainers, or TEST_DATABASE_URL + TEST_REDIS_URL)
```
