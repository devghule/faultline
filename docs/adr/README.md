# Architecture Decision Records

One file per significant, hard-to-reverse decision. Template: [0000](0000-template.md).
Status `proposed` = agreed direction, not built yet.

| ADR | Decision | Reversibility | Revisit when |
|---|---|---|---|
| [0001](0001-python-for-faultline.md) | Python for Faultline | hard | never likely; AI/eval ecosystem stays Python |
| [0002](0002-postgres-backed-job-queue.md) | Procrastinate on Faultline's own Postgres | moderate | sustained >~1k jobs/s, or jobs need cross-service fan-out |
| [0003](0003-hybrid-llm-layer.md) | Own LLM control layer + LangGraph for ordering only | easy (LangGraph) / moderate (layer) | LangGraph adds value we'd rebuild, or graph needs dynamic loops |
| [0004](0004-free-online-llm-providers.md) | Free online providers, fallback, record/replay | easy | real users or private telemetry (needs no-training paid tier) |
| [0005](0005-zero-cost-infrastructure.md) | ₹0 infrastructure | moderate | uptime requirements beyond one node |
| [0006](0006-target-system-and-telemetry.md) | Target system, OTel pipeline, ground-truth isolation | moderate | adding new fault classes or runtimes |
| [0007](0007-faultline-core.md) | Webhook, dedupe, grouping, snapshots, NOTIFY→SSE, GitHub OAuth | moderate | grouping accuracy < target in benchmark; >~200 concurrent UI users (SSE holds a DB connection each) |
| [0008](0008-ai-investigator.md) | Fixed 4-node graph, cite-or-drop | easy | benchmark shows a loop/agentic variant beats it within budget |
| [0009](0009-chaos-lab-and-benchmark.md) | Chaos Lab, baseline, CI gate | easy | dataset large enough to report confidence intervals |
| [0010](0010-cloud-platform.md) | OCI A1 single-node k3s, Argo CD, SOPS | hard (platform) | need for HA, or OCI capacity unavailable |
| [0011](0011-public-demo.md) | Public "Break it" demo with hard limits | easy | abuse observed, or demo costs exceed free limits |
| [0012](0012-serialized-grouping.md) | One advisory lock serializes grouping | easy | grouping p95 > 5 s; multi-tenancy |
| [0013](0013-enqueue-after-commit.md) | Enqueue after commit + sweep | easy | a non-idempotent job type appears |
| [0014](0014-stateless-sessions.md) | Stateless signed-cookie sessions | moderate | multiple teams/roles; per-session revocation |
| [0015](0015-investigation-run-lifecycle.md) | Runs always reach a terminal state | easy | runs exceed the timeout legitimately |
| [0016](0016-faultline-self-observability.md) | Faultline monitors itself (proposed) | easy | multiple monitored systems |
| [0017](0017-database-durability.md) | Backups for Faultline's Postgres (proposed) | hard | daily users depend on history |
