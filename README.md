# Faultline

> An AI incident-triage copilot for on-call engineers. When alerts fire, Faultline groups them, gathers the related metrics, logs, traces and deploys, and returns **ranked root-cause hypotheses — each backed by evidence**. A human always makes the call.

![status](https://img.shields.io/badge/status-M0%20foundation-blue)
![license](https://img.shields.io/badge/license-MIT-green)
<!-- CI badge: ![CI](https://github.com/devghule/faultline/actions/workflows/ci.yml/badge.svg) -->

---

## The problem

When a distributed system fails, everything looks broken at once. On-call engineers jump between dashboards, logs, traces and deploy history, and most of the incident goes into **finding** the cause rather than fixing it.

## What Faultline does

1. **Groups** an alert flood into one incident.
2. **Collects** the metrics, logs, traces and deploys from that time window.
3. **Builds a timeline** and a service dependency graph from traces.
4. **Investigates** with a read-only AI agent under strict query and token budgets.
5. **Ranks root-cause hypotheses**, and every claim must cite real evidence. Unsupported claims are dropped.
6. **Hands over** to the engineer. Faultline never restarts, rolls back or changes anything by itself.

## How we know it works

Faultline is evaluated against a **Chaos Lab** that injects known faults into a real multi-service target system, so every incident has ground truth.

| Metric | Result |
|---|---|
| Top-1 root-cause accuracy | _TBD (M4)_ |
| Top-3 root-cause accuracy | _TBD (M4)_ |
| Statistical baseline (top-1) | _TBD (M4)_ |
| Unsupported-claim rate | _TBD (M4)_ |
| Median time to first hypothesis | _TBD (M4)_ |

See [`docs/evals/`](docs/evals/) for the methodology.

## Architecture

```
target-system (Go, NestJS, Python + RabbitMQ, Postgres, Redis)
        │  OpenTelemetry
        ▼
observability (Prometheus, Loki, Tempo, Grafana) ──alert webhook──▶ Faultline API
                                                                     │
                                          Procrastinate jobs (Postgres)
                                                                     ▼
                                     Investigator (own LLM layer + LangGraph)
                                                                     ▼
                                                 Incident UI (React + Vite)
Chaos Lab ──injects faults──▶ target-system
```

Details: [`docs/architecture.md`](docs/architecture.md) · Decisions: [`docs/adr/`](docs/adr/)

## Tech stack

| Area | Choice |
|---|---|
| Faultline backend | Python, FastAPI, Pydantic, SQLAlchemy 2.0, Alembic |
| Job queue | Procrastinate (Postgres-backed) |
| Database | PostgreSQL + pgvector |
| AI | Own provider layer (budgets, fallback, guardrails, tracing) + LangGraph orchestration |
| LLM providers | Gemini, Groq, OpenRouter (free tiers) |
| Target system | Go ×2, NestJS ×1, Python ×1, RabbitMQ, Postgres, Redis |
| Observability | OpenTelemetry, Prometheus, Loki, Tempo, Grafana |
| Frontend | React, Vite, TanStack Query |
| Chaos | Own fault endpoints + Toxiproxy → Chaos Mesh |
| Infra | Docker Compose, k3s, Helm, Terraform (Oracle Cloud Always Free), Argo CD |
| Tooling | uv, pnpm + Turborepo, Taskfile, pytest, Vitest, Testcontainers, k6 |

## Quickstart

Requires Docker, [uv](https://docs.astral.sh/uv/), [Task](https://taskfile.dev) and, for the UI, Node 22 + pnpm.

```bash
cp .env.example .env
task up          # builds and starts Postgres (pgvector) + Faultline API, waits until healthy
curl localhost:8000/healthz
task py:check    # ruff, mypy strict, pytest (same as CI)
task down        # stop (task reset also deletes data)
```

### Watch Faultline triage a fault (M2)

```bash
task all:up                      # observability + Faultline (API, worker) + target system with k6 load
task web:dev                     # UI on http://localhost:5173 (sign in with GitHub, see below)
scripts/chaos.sh on payment-service error_rate '{"ratio":0.5}' 180
```

Within about two minutes Alertmanager calls Faultline's webhook, the alerts are grouped
into one incident (same service or one hop apart in the Tempo service graph, within 10
minutes), and its page fills with a timeline, a service graph and evidence (metric
windows, error traces, error logs, deploys) linking back to Grafana. Five minutes after
the alerts clear, it auto-resolves.

Sign-in: create a GitHub OAuth app with callback `http://localhost:8000/auth/github/callback`,
put `GITHUB_OAUTH_CLIENT_ID`, `GITHUB_OAUTH_CLIENT_SECRET`, `SESSION_SECRET` and
`ALLOWED_GITHUB_LOGINS` in `.env`. Or set `FAULTLINE_AUTH_MODE=disabled` for local use.

### AI investigation (M3)

Put at least one free key in `.env` (`GEMINI_API_KEY` from aistudio.google.com,
`GROQ_API_KEY` from console.groq.com, `OPENROUTER_API_KEY` from openrouter.ai). When an
incident opens or grows, Faultline collects fresh evidence, runs a few read-only follow-up
queries and ranks up to three root-cause hypotheses, each citing evidence you can click.
Budgets cap calls and tokens per run and per day; providers fall back in order.
Without keys, incidents still work and the panel says no provider is configured.

```bash
uv run faultline-eval run --mode replay   # score the investigator offline on golden incidents
```

## Repository layout

```
apps/            Faultline: api, investigator, web
target-system/   The system Faultline watches
chaos-lab/       Fault injection scenarios
evals/           Benchmark harness, golden incidents, reports
packages/        Shared schemas and contracts
observability/   Prometheus rules, Grafana dashboards, collector config
infra/           docker, terraform, helm
docs/            architecture, adr, runbooks, evals, postmortems
scripts/         Dev and repo automation
```

## Roadmap

See [`ROADMAP.md`](ROADMAP.md) and the [milestones](https://github.com/devghule/faultline/milestones).

## License

[MIT](LICENSE)
