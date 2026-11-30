# ADR 0006: Target system and telemetry design (M1)

- **Status:** accepted
- **Date:** 2026-11-30

## Context
Faultline needs a realistic system to watch: one that fails in the ways production systems fail and emits the telemetry a real team would have. The design must also keep the **ground truth of injected faults hidden** from Faultline, or the evaluation (M4) would be meaningless.

## Decisions

### Topology and communication: mixed sync + async
```
k6 load generator (always on)
  │ HTTP
  ▼
order-service (Go) ──HTTP──▶ payment-service (Go) ──HTTP──▶ payment-gateway-mock (Go)
  │ ──HTTP──▶ inventory-service (NestJS) ──▶ Postgres (stock) + Redis (cache)
  └──RabbitMQ "order.placed"──▶ notification-worker (Python)
```
- Sync HTTP for payment and inventory; async RabbitMQ for notifications. This gives both timeout-style and queue-style failures.
- A **mock payment gateway** stands in for a third-party API (external-dependency failures).
- Go services use the **standard library** `net/http` (Go 1.22+ routing). No framework.
- inventory-service: **Postgres is the source of truth, Redis caches** hot reads.
- The target system has its **own** Postgres (one database per service), Redis and RabbitMQ, separate from Faultline's infrastructure (ADR 0002).

### Telemetry: one OpenTelemetry pipeline
- All services export **metrics, logs and traces via OTLP** to one **OpenTelemetry Collector**, which routes to **Prometheus** (metrics), **Loki** (logs) and **Tempo** (traces). **Grafana** reads all three.
- Logs carry `trace_id` / `span_id` automatically through the OTel SDKs.
- Required resource attributes on every signal:
  `service.name`, `service.version`, `service.namespace=target`, `deployment.environment.name`.
- Follow OTel semantic conventions (e.g. `http.server.request.duration`). Metric labels must be low-cardinality: route templates (`/orders/{id}`), never raw paths, user IDs or order IDs.

### Alerting, SLOs and dashboards
- **Prometheus rules + Alertmanager.** Rules are YAML in `observability/`. Alertmanager will send to Faultline's signed webhook in M2.
- One **RED dashboard** per service (rate, errors, duration), provisioned from git.
- One **SLO** per service with multi-window burn-rate alerts:

| Service | SLI | Objective |
|---|---|---|
| order-service | `POST /orders` succeeds (non-5xx) | 99.5% |
| order-service | `POST /orders` latency | 95% under 500 ms |
| payment-service | `POST /payments` succeeds | 99.5% |
| inventory-service | `POST /reservations` succeeds | 99.5% |
| notification-worker | `order.placed` processed within 30 s | 99% |

### Deploy events
- Every deploy of a target service writes a **Grafana annotation tagged `deploy`** with service and version, via `task target:deploy`. That annotation stream is the single deploy log that Faultline reads in M2 and M3.
- `service.version` on all telemetry lets Faultline confirm when a new version started serving traffic.

### Load: always-on k6
A k6 container sends steady, realistic traffic around the clock: browse stock, place orders, plus a small baseline of client errors (invalid items), so dashboards are never empty and every fault has visible impact.

### Fault hooks: built in from M1, core 5 first
Every service exposes the same **fault-switch API**, enabled only when `CHAOS_ENABLED=true` (never in production) and protected by an `X-Chaos-Token` header:

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/chaos/faults` | Activate `{ "type", "params", "duration_s" }`; returns an id |
| `GET` | `/chaos/faults` | List active faults |
| `DELETE` | `/chaos/faults/{id}` | Stop a fault early |

M1 fault types (core 5):

| Type | Where | Effect |
|---|---|---|
| `latency` | any service | Adds `params.ms` (± jitter) to matching routes |
| `error_rate` | any service | Returns 5xx for `params.ratio` of requests |
| `slow_query` | payment, inventory | Wraps DB queries with `pg_sleep(params.ms)` |
| `pool_exhaustion` | payment, inventory | Holds `params.connections` DB connections idle |
| `upstream_timeout` | payment-gateway-mock | Hangs responses past the caller's timeout |

M4 adds: memory leak, cache stampede, queue backlog, poison message, bad config.

**Ground-truth isolation (critical for evals):**
- `/chaos/*` routes are **not instrumented**: no spans, no access logs, no metrics.
- Services emit **no telemetry that names an active fault**: only its *effects* are observable.
- Fault activations are recorded in a separate chaos ledger (M4) that Faultline cannot read.

### Ports (local development)
| Component | Port | | Component | Port |
|---|---|---|---|---|
| order-service | 8081 | | Grafana | 3000 |
| payment-service | 8082 | | Loki | 3100 |
| inventory-service | 8083 | | Tempo | 3200 |
| notification-worker (health/metrics) | 8084 | | Prometheus | 9090 |
| payment-gateway-mock | 8085 | | Alertmanager | 9093 |
| target Postgres | 5433 | | OTel Collector | 4317 gRPC / 4318 HTTP |
| target Redis | 6380 | | Faultline API | 8000 |
| RabbitMQ | 5672 / 15672 UI | | Faultline Postgres | 5432 |

### Compose layout
- `infra/docker/compose.yaml`: Faultline (existing)
- `infra/docker/compose.target.yaml`: target services + their Postgres, Redis, RabbitMQ, k6
- `infra/docker/compose.observability.yaml`: Collector, Prometheus, Alertmanager, Loki, Tempo, Grafana
- Tasks: `task target:up`, `task obs:up`, `task all:up`

## Consequences
- Three runtimes (Go, Node, Python) all emit OTel. This tests Faultline across languages and costs CI setup time.
- The always-on load and observability stack use memory constantly. It must fit the 24 GB Oracle VM in M5, so it is tracked from M1.
- Keeping fault state out of telemetry means faults can only be checked through their effects, which is exactly what Faultline must do too.
