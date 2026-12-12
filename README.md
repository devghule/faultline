# Faultline

> An AI incident-triage copilot for on-call engineers. When alerts fire, Faultline groups them, gathers the related metrics, logs, traces and deploys, and returns **ranked root-cause hypotheses, each backed by evidence you can click**. It is read-only: a human always makes the call.

[![CI](https://github.com/devghule/faultline/actions/workflows/ci.yml/badge.svg)](https://github.com/devghule/faultline/actions/workflows/ci.yml)
![cost](https://img.shields.io/badge/running%20cost-%E2%82%B90%2Fmonth-brightgreen)
![license](https://img.shields.io/badge/license-MIT-green)

**Try it:** [live demo](https://faultline.duckdns.org) _(goes live at launch, #100)_. Press **Break it**,
pick a fault, and watch Faultline open an incident and explain it within about two minutes, without
being told what you broke. · [Demo video](docs/launch/) _(pending)_ · [Case study](docs/case-study.md)

## The problem

When a distributed system fails, everything looks broken at once. On-call engineers jump between dashboards, logs, traces and deploy history, and most of the incident goes into **finding** the cause rather than fixing it.

## What Faultline does

1. **Groups** an alert flood into one incident (10-minute window, one hop in the trace service graph).
2. **Collects** evidence snapshots: metric windows, error traces, error logs, deploys, each with a stable id.
3. **Builds a timeline** and a service dependency graph from traces.
4. **Investigates** with a read-only AI agent (LangGraph: triage → tools → hypothesize → verify) under per-run and daily token budgets, with Gemini → Groq → OpenRouter fallback.
5. **Ranks root-cause hypotheses.** Every claim must cite evidence ids that exist, or it is dropped. Telemetry never enters the instruction part of a prompt.
6. **Hands over** to the engineer. Faultline never restarts, rolls back or changes anything.

## How we know it works

A **Chaos Lab** injects 13 known faults (latency, errors, slow queries, pool exhaustion, timeouts, bad deploys, cache outage, queue backlog, memory leak, packet loss, pod kill, network delay, CPU stress) into a real multi-service system under constant load. Every incident has ground truth, and CI blocks any change that makes the AI worse than a rule-based baseline.

| Metric | Result |
|---|---|
| Rule baseline, top-1 / top-3 | 100% / 100% on 7 goldens |
| AI investigator, top-3 | _pending: nightly captures + LLM keys (#82, #70)_ |
| Citations pointing at real evidence | 100% (enforced; invalid ones are dropped) |
| Alert storm: 500 alerts, half resends | 0 failed, p95 176 ms, 250 stored exactly once (local, 2 workers) |
| Running cost | **₹0 / month** ([live](https://faultline.duckdns.org/costs)) |

Methodology: [`docs/evals/`](docs/evals/) · Load tests: [`load/`](load/)

## Architecture

```
k6 load ─▶ target system: order ─▶ payment ─▶ gateway-mock     (NestJS)
                          │      └▶ inventory ─▶ Postgres, Redis
                          └─ RabbitMQ ─▶ notification-worker  (Python)
                 │ OTLP
                 ▼
   OTel Collector ─▶ Prometheus · Loki · Tempo · Grafana
                 │ Alertmanager webhook
                 ▼
   Faultline API (FastAPI) ─▶ Procrastinate jobs (Postgres) ─▶ Investigator (own LLM layer + LangGraph)
                 │ Postgres NOTIFY → SSE
                 ▼
   Incident UI (React)          Chaos Lab / "Break it" ─▶ fault hooks, Toxiproxy, Chaos Mesh
```

Runs on one Oracle Cloud Always Free A1 node: k3s, Helm, Argo CD (app-of-apps), Argo Rollouts canaries,
SOPS secrets, Traefik + cert-manager. Details: [`docs/architecture.md`](docs/architecture.md) ·
Decisions: [`docs/adr/`](docs/adr/)

## Tech stack

| Area | Choice |
|---|---|
| Faultline backend | Python, FastAPI, Pydantic, SQLAlchemy 2.0, Alembic |
| Job queue | Procrastinate (Postgres-backed) |
| Database | PostgreSQL + pgvector |
| AI | Own provider layer (budgets, fallback, guardrails, tracing) + LangGraph orchestration |
| LLM providers | Gemini, Groq, OpenRouter (free tiers) |
| Target system | NestJS ×3 + gateway mock, Python worker, RabbitMQ, Postgres, Redis |
| Observability | OpenTelemetry, Prometheus, Loki, Tempo, Grafana |
| Frontend | React, Vite, TanStack Query |
| Chaos | Own fault endpoints, Toxiproxy, Chaos Mesh |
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
packages/        Shared TS packages (service-kit for the target services)
observability/   Prometheus rules, Grafana dashboards, collector config
infra/           docker, terraform, helm
docs/            architecture, adr, runbooks, evals, postmortems
scripts/         Dev and repo automation
```

## Roadmap

See [`ROADMAP.md`](ROADMAP.md) and the [milestones](https://github.com/devghule/faultline/milestones).

## License

[MIT](LICENSE)
