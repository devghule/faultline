# ADR 0011: Public demo and launch (M6)

- **Status:** accepted
- **Date:** 2026-12-04

## Context

M6 opens Faultline to the public: visitors should be able to break the target system and
watch Faultline explain it, at ₹0 and without letting anyone harm the demo.

## Decision

**Break it.** `POST /api/demo/faults` with one of five curated faults (payment latency,
payment errors, inventory slow queries, inventory cache outage, payment gateway timeout).
Rules enforced in the API, in Postgres:
- one demo fault active at a time across all visitors;
- every fault stops by itself after 5 minutes (chaos API duration, plus a scheduled job for
  Toxiproxy faults); a 2-minute cooldown follows;
- at most 3 injections per visitor per hour (keyed by a salted hash of the client IP;
  raw IPs are never stored);
- the CSRF header is required, and Traefik rate-limits `/api/demo` per IP in front.
The demo module talks to the target system only through its chaos endpoints and Toxiproxy,
with the chaos token from a Secret. `DEMO_ENABLED` is off by default.

**Ground truth stays hidden from the AI.** Demo runs live in their own table; the
investigator only sees telemetry, so knowing which button was pressed cannot leak into
hypotheses. The UI shows the visitor what they broke only on the demo page.

**Public read-only mode.** With `PUBLIC_READ=true`, anyone can read incidents, timelines,
evidence, hypotheses and live updates as the user `guest`; resolving, re-running and
feedback still require GitHub sign-in.

**Costs.** `GET /api/costs` reports what is measurable live (LLM tokens today against the
daily budget, Postgres and Prometheus storage) next to a static table of every free-tier
limit the project depends on; the UI renders both.

**Evidence for the launch.** A k6 capacity test, an alert-storm script (500 alerts), a
Playwright script that records the demo video, and a case study generated from measured
numbers only; pending numbers stay marked as pending.

## Consequences

- Anyone on the internet can inject the five curated faults, bounded by the rules above;
  no other fault or parameter is reachable.
- The final numbers and the recording need the deployed node (#84), LLM keys (#70) and
  the benchmark (#82).
