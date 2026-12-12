# ADR 0016: Faultline monitors itself, outside its own alert path

- **Status:** accepted (first slice built; see Consequences)
- **Date:** 2026-12-12
- **Reversibility:** easy

## Context
Faultline is an observability consumer but emits almost nothing about itself: no request
metrics, no job metrics, plain-text logs, and `opentelemetry-api` without an SDK (LLM spans are
no-ops). There are no alert rules for Faultline. If the worker dies, incidents silently stop
being grouped, which is exactly when users trust it most. (ADR 0002 already said "Faultline must
monitor its own queue depth and job latency"; that was never built.)

## Options considered
1. **Same OTel pipeline as the target system:** reuse Collector/Prometheus/Loki/Tempo, with
   `service.namespace=faultline` and separate rules. Cheap; shares the observability failure domain.
2. **Separate minimal stack** for Faultline: true isolation, double the operational cost.
3. **External heartbeat** (dead-man's switch): Alertmanager's always-firing `Watchdog` alert
   to an external free check (e.g. healthchecks.io); catches "the whole node is down".

## Decision
Option 1 for detail + option 3 for total failure. Concretely: OTel SDK in API and worker
(FastAPI + SQLAlchemy + httpx auto-instrumentation), JSON logs with trace ids, metrics for
webhook latency, queue depth per queue, job failures, oldest unprocessed job age, investigation
outcomes and LLM tokens; rules: worker down, queue age > 2 min, investigations failing,
daily LLM budget > 80%.

## Trade-offs
Gain: you find out Faultline is broken before a user does. Give up: Faultline's telemetry shares
the observability stack it reads; the external heartbeat covers the case where that stack dies.

## Consequences
- Faultline's own alerts must NOT route to Faultline's webhook (it would investigate itself);
  route them to a separate receiver.

- Built first (December 2026): `/metrics` gauges read from Postgres (worker heartbeat, ready
  jobs and oldest wait per queue, oldest open investigation, outcomes in the last hour), rules in
  `observability/prometheus/rules/faultline.yml` with promtool tests, an Alertmanager route that
  sends `component="faultline"` to a receiver with no notifier yet, the OTel SDK exporting traces
  when `OTEL_EXPORTER_OTLP_ENDPOINT` is set, a worker liveness probe on its heartbeat, and worker
  concurrency 4.
- Added next: Telegram receiver for `component="faultline"`, Watchdog to healthchecks.io as
  the dead-man's switch, and alerts for webhook delivery failures, database size and LLM budget
  (runbook: `docs/runbooks/faultline-alerting.md`). Alertmanager moved to v0.34 for
  `chat_id_file`.
- Still open: JSON logs with trace ids, auto-instrumentation.

## Revisit when
- Faultline monitors more than one system/team; then its own monitoring deserves its own stack.
