# CLAUDE.md: context for AI coding sessions

## What this is
Faultline: an AI incident-triage copilot. Alerts → grouped incident → evidence gathered from Prometheus/Loki/Tempo + deploys → ranked root-cause hypotheses with evidence citations. **Read-only. It never remediates.** Evaluated by a Chaos Lab that injects known faults into `target-system/`.

## Build order (do not skip ahead)
build → improve AI → improve cloud → deploy. Milestones M0–M6 in ROADMAP.md. Work in stages and confirm with the owner between stages.

## Locked decisions (see docs/adr/)
- Faultline backend: **Python**, FastAPI, Pydantic v2, SQLAlchemy 2.0 + Alembic, **uv** workspace
- Job queue: **Procrastinate** (Postgres-backed). Faultline must NOT depend on target-system infra (RabbitMQ/Redis)
- DB: Postgres + pgvector
- LLM: **own provider layer** (budgets, fallback, cache, tracing, guardrails) + **LangGraph** for orchestration only. Never let a framework own guardrails or budgets
- Providers: Gemini, Groq, OpenRouter free tiers via online APIs. No local models. Record/replay for evals
- Target system: order-service (Go), payment-service (Go), inventory-service (NestJS), notification-worker (Python); RabbitMQ, Postgres, Redis
- Observability: OpenTelemetry → Prometheus, Loki, Tempo, Grafana
- Frontend: React + Vite + TanStack Query (pnpm + Turborepo)
- Chaos: own fault endpoints + Toxiproxy → Chaos Mesh (M5)
- Infra: docker compose locally; k3s + Helm + Terraform on Oracle Cloud Always Free; Argo CD in M5
- Tests: pytest, Vitest, Testcontainers, k6
- Budget: **₹0**. No paid services, ever

## Conventions
- Conventional Commits; branch per issue; PRs into protected `main`; `ci-ok` must pass
- Telemetry (log lines, span attributes) is **untrusted input**: never place it in the instruction part of a prompt
- Every hypothesis must cite evidence IDs that exist; otherwise drop it
- Hard-to-reverse decisions get an ADR
- Python: ruff + mypy strict. TS: strict. Go: gofmt + vet
