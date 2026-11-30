# target-system

The system Faultline watches (ADR 0006). It is a test subject, so it stays small, but it fails like a real one.

| Service | Language | Port | Role |
|---|---|---|---|
| [order-service](order-service/) | NestJS | 8081 | Entry point: reserve → charge → confirm, transactional outbox → RabbitMQ |
| [payment-service](payment-service/) | NestJS | 8082 | Idempotent charges via the gateway |
| [inventory-service](inventory-service/) | NestJS | 8083 | Stock and reservations; Postgres + Redis cache |
| [notification-worker](notification-worker/) | Python | 8084 | Consumes `order.placed`; retries and DLQ |
| [payment-gateway-mock](payment-gateway-mock/) | NestJS | 8085 | Third-party stand-in; sends no telemetry |

Infrastructure: one Postgres (a database per service), Redis, RabbitMQ (`infra/docker/compose.target.yaml`).
All NestJS services share [`@faultline/service-kit`](../packages/service-kit/).

```bash
task obs:up && task target:up   # build and start
task target:smoke               # end-to-end: requests, one trace across all services, metrics, logs
```
