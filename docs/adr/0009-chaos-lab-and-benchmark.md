# ADR 0009: Chaos Lab, benchmark and eval gate (M4)

- **Status:** accepted
- **Date:** 2026-12-04

## Context

M3 scores the investigator on 7 hand-written goldens. M4 needs a benchmark large and
realistic enough to trust: 10 fault types, 100+ incidents captured from real faulted
runs, a non-AI baseline to beat, and a CI gate. Budget is ₹0.

## Decision

**Ten fault types.** The five core faults (ADR 0006) plus:

| Fault | Mechanism | Expected root cause |
|---|---|---|
| `bad_deploy` | redeploy a service with `RELEASE_DEFECT_RATE` set (env only, never in telemetry); a share of requests hit a real-looking `TypeError` | deployed service / `bad_deploy` |
| `cache_outage` | Toxiproxy between inventory-service and Redis is disabled; the service falls back to Postgres | inventory-service / `cache_failure` |
| `queue_backlog` | notification-worker slows per message, the queue grows | notification-worker / `queue_backlog` |
| `memory_leak` | service-kit fault retains buffers at N MB/s up to a cap | target service / `resource_exhaustion` |
| `network_loss` | Toxiproxy between order-service and payment-service resets a share of connections | order→payment path / `network` |

Toxiproxy and the fault endpoints stay outside telemetry (ground-truth isolation).
New alerts use only symptom metrics (cache errors, memory growth, client failures).

**Chaos Lab** (`chaos-lab/`, Python). A scenario catalog defines each fault with
parameter ranges; the runner randomises service, intensity, duration and timing, adds
hard cases (~15%: two concurrent faults, a fault during an unrelated deploy, no-fault
noise runs), and for each run: waits for a quiet baseline, injects, waits for the
incident and the investigation, freezes the incident as a golden via
`GET /api/incidents/{id}/context` (context + tool results), records ground truth and
timings, stops the fault, and waits for quiet again.

**Where it runs.** A nightly GitHub Actions workflow (free for public repos) runs a
matrix of batches and pushes captures to the unprotected `benchmark-data` branch, so
`main` stays clean and needs no bot PRs. CI evals fetch that branch.

**Baseline.** A rule-based ranker with no LLM: scores services by alert count,
biggest relative metric change and recent deploys, maps signal types to a category.
The AI must beat it.

**Metrics.** Top-1/top-3 root-cause hit rate (AI and baseline), citation validity,
time to incident, time to correct #1 hypothesis, grouping accuracy (one fault → one
incident; noise runs → none), LLM calls and tokens per investigation.

**Gate.** CI fails when AI top-3 < baseline top-3, AI top-3 drops more than 5 points
against the last recorded results, or any citation is invalid. Until cassettes exist
(no API keys yet, issue #70) AI rows are reported as pending and only the baseline and
capture metrics are gated.

**Publishing.** `chaos-lab report` writes `docs/evals/benchmark.md` with per-fault
tables and SVG charts; refreshed through a normal PR.

## Consequences

- Captures depend on GitHub-hosted runners being able to run the full stack (~7 GB
  RAM); batches are sized to fit a 6-hour job limit.
- The benchmark grows nightly; numbers in reports always state the dataset size.
- Captured goldens freeze tool results, so replays stay deterministic even though the
  live stack is random.
