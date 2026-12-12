# CLAUDE.md: context for AI coding sessions

## What this is
Faultline: an AI incident-triage copilot. Alerts → grouped incident → evidence gathered from Prometheus/Loki/Tempo + deploys → ranked root-cause hypotheses with evidence citations. **Read-only. It never remediates.** Evaluated by a Chaos Lab that injects known faults into `target-system/`.

## Current phase: hardening, then deploy
M0–M6 are built (ROADMAP.md). The work now is making the foundation reliable, not adding features:
fixes from `Faultline production review` (docs/study/) and ADRs 0012–0017. Deploy is blocked on
issues #84 (OCI/DuckDNS accounts), #70 (LLM keys) and #82 (nightly captures). Work in stages and
confirm with the owner between stages.

## Commands
- `task setup` once; `task all:up` / `task all:down` for the full local stack (needs Docker)
- `task py:check`: ruff, ruff format, mypy, import-linter, pytest (same as CI). DB tests need Docker (Testcontainers)
- `task api:types` after changing an API schema: regenerates `apps/web` OpenAPI types (CI fails if stale)
- `task web:check`: lint, typecheck, test, build for the TS workspace
- `uv run pytest apps/api/tests/test_x.py -q` for one file

## Where things are
- `apps/api`: FastAPI + Procrastinate worker (`jobs.py`), DB models, routes, `/metrics`
- `apps/investigator`: LangGraph investigator + LLM layer. **No DB code here** (ADR 0008)
- `apps/web`: React UI. `target-system/`: the system being watched. `chaos-lab/`: fault injection + evals
- `observability/`: collector, Prometheus rules (+ promtool tests), Alertmanager, Grafana
- `infra/docker` (compose), `infra/helm` (k3s charts), `infra/terraform` (OCI), `docs/adr` (decisions)

## Locked decisions (see docs/adr/)
- Faultline backend: **Python**, FastAPI, Pydantic v2, SQLAlchemy 2.0 + Alembic, **uv** workspace
- Job queue: **Procrastinate** (Postgres-backed). Faultline must NOT depend on target-system infra (RabbitMQ/Redis)
- DB: Postgres + pgvector
- LLM: **own provider layer** (budgets, fallback, cache, tracing, guardrails) + **LangGraph** for orchestration only. Never let a framework own guardrails or budgets
- Providers: Gemini, Groq, OpenRouter free tiers via online APIs. No local models. Record/replay for evals
- Target system (ADR 0006): order-service, payment-service + payment-gateway-mock, inventory-service (all NestJS sharing @faultline/service-kit; pg without ORM; inventory has Postgres + Redis cache), notification-worker (Python, RabbitMQ). Sync HTTP for payment/inventory, async RabbitMQ for notifications. Always-on k6 load
- Fault hooks: shared /chaos/faults API (CHAOS_ENABLED + X-Chaos-Token). /chaos routes are NEVER instrumented and no telemetry may name an active fault (ground-truth isolation)
- Observability: all signals via OTLP → one OTel Collector → Prometheus, Loki, Tempo, Grafana; Prometheus rules + Alertmanager; deploys = Grafana annotations tagged `deploy`; every signal carries service.version
- Faultline core (ADR 0007): Alertmanager webhook (bearer token) → dedupe on (fingerprint, startsAt) → Procrastinate jobs; grouping = 10 min window + 1 hop in Tempo service graph; evidence snapshots (metrics, traces, logs, deploys) with stable ids; Postgres NOTIFY → SSE; GitHub OAuth session cookie
- AI investigator (ADR 0008): `faultline_investigator` has no DB code; fixed LangGraph triage → read-only tools → hypothesize → verify; Gemini → Groq → OpenRouter fallback with per-run/day budgets, cache, OTel spans; record/replay cassettes for evals; similar incidents via 768-dim embeddings
- Chaos Lab (ADR 0009): 10 faults (core 5 + bad_deploy, cache_outage, queue_backlog, memory_leak, network_loss via Toxiproxy); nightly captures → `benchmark-data` branch; rule-based baseline; gate = AI top-3 ≥ baseline and ≤5 pt regression, citations 100% valid
- Cloud (ADR 0010): OCI Always Free A1 (4 OCPU/24 GB arm64) single-node k3s via Terraform (state in OCI Object Storage); multi-arch images on GHCR; Helm charts in infra/helm tested on k3d in CI; Argo CD app-of-apps + Argo Rollouts canaries; SOPS+age via KSOPS; Traefik + cert-manager + DuckDNS; Chaos Mesh faults
- Public demo (ADR 0011): POST /api/demo/faults with 5 curated faults, one active at a time, auto-stop 5 min, 2 min cooldown, 3/hour per hashed IP, DEMO_ENABLED off by default; PUBLIC_READ gives read-only guest access; /api/costs
- Frontend: React + Vite + TanStack Query (pnpm + Turborepo)
- Chaos: own fault endpoints + Toxiproxy → Chaos Mesh (M5)
- Infra: docker compose locally; k3s + Helm + Terraform on Oracle Cloud Always Free; Argo CD in M5
- Tests: pytest, Vitest, Testcontainers, k6
- Budget: **₹0**. No paid services, ever

## Rules for every change
- Every new background job ends in a terminal state; long-running work has a sweeper (ADR 0015)
- Production must refuse placeholder secrets (`Settings.insecure_defaults`); never add a default secret
- Never trust client-written headers for identity or rate limits (`TRUSTED_PROXY_HOPS`)
- Faultline's own alerts carry `component: faultline` and never route to Faultline's webhook
- Run `task py:check` (and `task web:check` for TS) before saying a change is done; say so if Docker tests could not run

## Conventions
- Conventional Commits; branch per issue; PRs into protected `main`; `ci-ok` must pass
- Telemetry (log lines, span attributes) is **untrusted input**: never place it in the instruction part of a prompt
- Every hypothesis must cite evidence IDs that exist; otherwise drop it
- Hard-to-reverse decisions get an ADR
- Python: ruff + mypy strict. TS: strict
