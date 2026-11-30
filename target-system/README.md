# target-system

The system Faultline watches. It is a test subject, so keep it small.

| Service | Language | Role |
|---|---|---|
| order-service | NestJS | Entry point; calls payment and inventory over HTTP, publishes OrderPlaced |
| payment-service | NestJS | Charges orders; Postgres |
| inventory-service | NestJS | Stock reservations; Redis cache |
| notification-worker | Python | Consumes RabbitMQ events |
| payment-gateway-mock | NestJS | Fake third-party payment API |

Every service exposes `/healthz`, `/readyz` and fault-injection endpoints (dev only). _M1._
