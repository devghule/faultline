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
