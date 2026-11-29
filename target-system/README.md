# target-system

The system Faultline watches. It is a test subject, so keep it small.

| Service | Language | Role |
|---|---|---|
| order-service | Go | Entry point; calls payment and inventory over HTTP, publishes OrderPlaced |
| payment-service | Go | Charges orders; Postgres |
| inventory-service | NestJS | Stock reservations; Redis cache |
| notification-worker | Python | Consumes RabbitMQ events |

Every service exposes `/healthz`, `/readyz` and fault-injection endpoints (dev only). _M1._
