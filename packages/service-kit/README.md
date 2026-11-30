# @faultline/service-kit

Shared building blocks for the NestJS target services, so cross-cutting behaviour is identical everywhere (ADR 0006).

| Module | What it gives a service |
|---|---|
| `@faultline/service-kit/otel` | Preload (`node --import @faultline/service-kit/otel dist/main.js`): ESM loader hook + OTel SDK. Traces, metrics and logs over OTLP gRPC; resource attributes `service.name/version/namespace/instance.id`, `deployment.environment.name`; stable semconv names |
| `logger`, `PinoNestLogger` | JSON logs via pino; trace_id/span_id added and forwarded to the collector |
| `bootstrapService`, `configureApp` | Request logging (route templates only), JSON error filter that records exceptions on spans, shutdown hooks |
| `HealthModule` | `/healthz` (liveness) and `/readyz` (dependency checks with a 1 s timeout) |
| `requestJson` | fetch with per-attempt timeout, retries with exponential backoff + full jitter on network errors and 429/502/503/504 |
| `createPool`, `runMigrations`, `withTransaction` | `pg` pool with bounded size and acquire timeout; ordered SQL migrations under an advisory lock |
| `parseEnv`, `baseEnvSchema`, `ZodValidationPipe` | Fail-fast config and request validation with Zod |
| `isIgnoredPath` | `/healthz`, `/readyz`, `/chaos/*` never produce spans, metrics or logs (ground-truth isolation) |

## Fault switches (`ChaosModule`)

`ChaosModule.register({ useFactory: () => ({ supported, db? }) })` adds `POST/GET/DELETE /chaos/faults` (only when `CHAOS_ENABLED=true`, `X-Chaos-Token` required). Faults expire automatically.

| Type | Effect | How it stays realistic |
|---|---|---|
| `latency` | `{ ms, jitter_ms?, path_prefix? }` added to matching requests | Applied after routing, inside the route's server span |
| `error_rate` | `{ ratio, status?, path_prefix? }` requests answer 500/502/503 | Generic body and error log; metrics keep the route template |
| `slow_query` | `{ table, hold_ms }` | An untraced side connection holds `ACCESS EXCLUSIVE` locks, so real queries block with normal SQL |
| `pool_exhaustion` | `{ connections }` | Holds connections from the service's own pool; pool metrics show the real saturation |
| `upstream_timeout` | `{ ms }` (gateway) | The vendor stops answering in time |

`/chaos` is never traced or logged, and Nest's startup lines naming it are dropped (tested), so faults are visible only through their effects.
