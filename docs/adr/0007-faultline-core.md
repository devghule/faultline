# ADR 0007: Faultline core (M2): ingestion, grouping, evidence, timeline, UI

- **Status:** accepted
- **Date:** 2026-12-04

> **Note (2026-12-12):** superseded in part by [ADR 0013](0013-enqueue-after-commit.md) (jobs are
> enqueued after commit, with a sweeper) and [ADR 0012](0012-serialized-grouping.md) (grouping is
> serialized by an advisory lock). Self-monitoring and backups: ADRs 0016 and 0017.

## Context
M2 turns alerts from the target system into incidents an engineer can work, with no AI yet. The output must also be the input of M3 (the AI investigator) and M4 (evals), so incidents have to stay explainable and reproducible after the observability backends age their data out.

## Decisions

### Ingestion
- Alertmanager → `POST /webhooks/alertmanager`. **Authenticated with a bearer token** compared in constant time. (Alertmanager cannot HMAC-sign webhooks; it supports bearer/basic auth only. The token is mounted from a file, never put in the config.)
- An alert instance is identified by **(fingerprint, startsAt)**. Alertmanager re-sends active alerts every `repeat_interval`; re-sends update `last_seen_at` and never create duplicates (`INSERT … ON CONFLICT`).
- The webhook only stores and enqueues. Grouping and evidence run as **Procrastinate** jobs on Faultline's own Postgres (ADR 0002), so a slow Prometheus never slows down alert intake.

### Grouping: time + dependency graph
A firing alert joins an open incident when it fired within **10 min** of that incident's latest activity **and** its service is the same as, or one hop from, a service already in the incident. Hops come from Tempo's service graph (`traces_service_graph_request_total{client, server}`, cached 60 s). Otherwise it opens a new incident. Alerts are mapped to a service from `job` (`target/<service>`), the `service` label (SLO rules), or the queue (RabbitMQ → notification-worker).

### Lifecycle
`open → investigating → resolved`. **Auto-resolve** when every alert of the incident has been resolved for 5 min (configurable); engineers can resolve manually. `resolved_by` records `auto` or the GitHub login.

### Evidence snapshots
When an incident opens (and again when it grows), a job snapshots per affected service: RED metric windows (rate, 5xx ratio, p95) and dependency metrics (outgoing failures, DB pool waiting) from Prometheus; error and slow **trace samples** from Tempo; **error/warn log lines** from Loki; and **deploy annotations** from Grafana. Each evidence item has a stable id, its query, its time window and a Grafana link. Evidence is **untrusted data** (CLAUDE.md): it is stored verbatim and never interpreted as instructions.

### Timeline
Built from alerts (firing/resolved), deploys, detected metric changes (first point where a service's 5xx ratio or p95 rises well above its own baseline in the window) and status changes, ordered by time.

### API and live updates
FastAPI: incidents list (filters, keyset pagination), detail, timeline, evidence, service graph, manual resolve. Changes are published with Postgres `NOTIFY`, and the API streams them to browsers with **Server-Sent Events**, so worker-side changes reach the UI without a broker.

### Auth
**GitHub OAuth** (authorization code flow, `state` check) → signed, HTTP-only session cookie. Optional allow-list of GitHub logins. The webhook uses its own token; health endpoints are open. `FAULTLINE_AUTH_MODE=disabled` exists for local runs and CI only.

### Storage
Postgres: `incidents`, `alerts`, `incident_events`, `evidence`. `incidents.embedding vector(768)` is created now and filled in M3 (similar-incident search).

## Consequences
- Faultline joins the shared network to query Prometheus/Loki/Tempo and receive webhooks, but still shares no stateful infrastructure with the target system.
- Grouping is only as good as the service graph; services with no recent traffic between them won't group (documented limitation).
- Evidence snapshots cost storage; they are bounded (samples, not full traces) and are what make M4 evals reproducible.
