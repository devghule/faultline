# ADR 0012: Serialize alert grouping with one advisory lock

- **Status:** accepted (documents existing code: `apps/api/src/faultline_api/incidents.py`)
- **Date:** 2026-12-12
- **Reversibility:** easy (local to one function)

## Context
Several `group_alert` jobs can run at once (multiple workers, alert floods). Two alerts for
the same outage, grouped concurrently, could each see "no matching incident" and open two
incidents. That breaks the core promise "one outage, one incident".

## Options considered
1. **One global advisory lock** (`pg_advisory_xact_lock(GROUPING_LOCK)`) around the decision:
   trivially correct; grouping runs one alert at a time.
2. **Per-service locks:** more parallel, but an incident spans services, so two alerts on
   neighbouring services still race. Needs ordered multi-lock acquisition (deadlock risk).
3. **SERIALIZABLE isolation + retry:** correct, but retries under floods and harder to reason about.
4. **Single consumer queue** (concurrency 1 for the `ingest` queue): same effect, but it depends
   on worker configuration staying right instead of on the database.

## Decision
Option 1. Grouping is a few indexed queries (milliseconds), so serializing it costs little.

## Trade-offs
Gain: correctness with ~3 lines of code, enforced by Postgres regardless of worker count.
Give up: grouping throughput is bounded by one transaction at a time (~hundreds of alerts/s,
far above realistic incident volumes; the alert-storm test stored 250 unique alerts without failure).

## Consequences
- A slow grouping transaction delays all grouping. Keep network calls (service graph fetch)
  outside the locked transaction, as today.

## Revisit when
- p95 time from webhook to grouped alert exceeds ~5 s under real load, or
- Faultline becomes multi-tenant (then lock per tenant, which is naturally independent).
