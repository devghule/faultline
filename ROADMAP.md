# Roadmap

Build order: **build → improve AI → improve cloud → deploy.** Each milestone has explicit exit criteria. A milestone is done only when all of them hold.

| # | Milestone | Exit criteria |
|---|---|---|
| **M0** | Foundation | Repo, CI, templates, labels, milestones and board set up; `task up` starts an empty local stack; ADRs 0001–0005 merged |
| **M1** | Target system + telemetry | order, payment and inventory (NestJS, ADR 0006) and notification-worker (Python) communicate over HTTP and RabbitMQ; OTel metrics, logs and traces visible in Grafana; baseline alert rules fire |
| **M2** | Faultline core | Signed alert webhook → idempotent ingestion → alert grouping into incidents → timeline + dependency graph → UI (no AI) |
| **M3** | AI investigator | Read-only tools; LangGraph workflow; own provider layer with budgets, fallback, caching and tracing; evidence guardrails; prompt-injection defense; ranked hypotheses in UI |
| **M4** | Chaos Lab + evals | 10 fault types; 100+ benchmark incidents; statistical baseline; record/replay; evals gate CI; results published in `docs/evals/` |
| **M5** | Cloud | Terraform on Oracle Cloud Always Free; k3s + Helm; Argo CD; SLOs + burn-rate alerts; canary deploys; automated chaos runs |
| **M6** | Public launch | Live demo with "break something"; demo video; case study; load-test results; ₹0/month cost breakdown |

## Out of scope (for now)
- Automatic remediation (Faultline only investigates)
- Multi-tenant SaaS
- Kafka (possible M6+ extension)
