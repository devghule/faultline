# Case study: Faultline

_Numbers marked **pending** are filled in at launch (#100) from the Oracle node and nightly captures._

## The problem

In an incident, most time goes into finding the cause, not fixing it. Alerts arrive in a flood,
and the evidence is spread across metrics, logs, traces and deploy history. I wanted a tool that
does the first ten minutes of an on-call engineer's work and shows its working, without ever
touching production.

## Constraints I set

- **Read-only.** Faultline suggests; people decide. No remediation code exists.
- **Evidence or it didn't happen.** Every hypothesis cites evidence ids that exist; others are dropped.
- **Telemetry is untrusted.** Log lines and span attributes never go in the instruction part of a prompt.
- **Measured, not demoed.** Every claim about accuracy comes from injected faults with known answers.
- **₹0.** Free tiers only: Oracle Always Free, Gemini/Groq/OpenRouter free APIs, GitHub, DuckDNS.

## What I built

| Part | What it does |
|---|---|
| Target system | 4 NestJS/Python services, Postgres, Redis, RabbitMQ, under always-on k6 load, all on OpenTelemetry |
| Ingest | Alertmanager webhook → dedupe on (fingerprint, startsAt) → Procrastinate jobs in Postgres |
| Grouping | 10-minute window + one hop in the Tempo service graph |
| Evidence | Snapshots of metric windows, error traces, error logs and deploys, each with a stable id |
| Investigator | LangGraph triage → read-only tools → hypothesize → verify; own provider layer with budgets, fallback, cache, tracing, record/replay |
| UI | Timeline, service graph, evidence, ranked hypotheses with clickable citations, live over SSE |
| Chaos Lab | 13 faults across hooks, Toxiproxy and Chaos Mesh; nightly captures; eval gate in CI |
| Platform | k3s on one A1 node, Helm, Argo CD app-of-apps, Argo Rollouts canaries, SOPS + age, Terraform |
| Public demo | "Break it": 5 curated faults, one at a time, 5 min each, 3/hour per hashed IP, guest read-only |

## Decisions worth explaining

- **Postgres for everything** (data, queue, vectors, NOTIFY). One stateful dependency on a 24 GB node.
- **Own LLM layer, LangGraph only for flow.** Budgets and guardrails are mine, so a library upgrade cannot remove them.
- **Rule baseline first.** The AI has to beat a deterministic baseline before it ships; the CI gate is top-3 ≥ baseline, ≤5 pt regression, 100% valid citations.
- **No fault leaks into telemetry.** `/chaos` routes are never instrumented, so Faultline cannot cheat by reading the answer.

## Results

| Metric | Result |
|---|---|
| Rule baseline top-1 / top-3 | 100% / 100% (7 goldens) |
| AI top-3 accuracy | **pending** (#82, #70) |
| Time to first hypothesis, p50 | **pending** |
| Alert storm (500 alerts, half resends) | 0 failed, p95 176 ms, exactly 250 stored (local) |
| Capacity (orders/s at p95 < 800 ms) | **pending** (A1 node) |
| Running cost | ₹0 / month |

## What went wrong, and what I changed

- **Flapping faults opened many incidents.** The lab now waits for 60 s of quiet, counting pending alerts too, and lets concurrent faults share one incident when they are one hop apart.
- **Memory alerts fired on steady high usage.** The rule now fires on growth only.
- **A failed Toxiproxy undo was marked as stopped.** The demo now leaves the run open and the sweep retries it.

## What I'd do next

Feed engineer feedback (👍/👎) into ranking, add more fault types per service, and run the eval on
captured production-like incidents from other teams.
