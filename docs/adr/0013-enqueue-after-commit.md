# ADR 0013: Enqueue grouping jobs after commit, with a sweep as safety net

- **Status:** accepted (refines ADR 0007; documents `routes/webhooks.py` and `jobs.sweep_ungrouped`)
- **Date:** 2026-12-12
- **Reversibility:** easy

## Context
ADR 0002/0007 describe the alert row and its job being written in one transaction. The code
actually commits the alert first and then calls `defer_async` (Procrastinate uses its own
connection, not the SQLAlchemy session). A crash between the two would leave an alert that is
stored but never grouped.

## Options considered
1. **Same-transaction enqueue:** share one connection between SQLAlchemy and Procrastinate.
   Exactly-once hand-off, but couples two libraries' connection handling.
2. **Transactional outbox:** classic pattern; one more table and a relay process.
3. **Enqueue after commit + periodic sweep:** `sweep_ungrouped` runs every minute and re-enqueues
   firing alerts older than 30 s with no incident.

## Decision
Option 3. Grouping is idempotent (the alert row is locked and re-checked), so a duplicate
enqueue is harmless and a missed one is repaired within about a minute.

## Trade-offs
Gain: simple code, no shared connections. Give up: in the rare crash case an alert is grouped up
to ~90 s late.

## Consequences
- Every job reachable from the sweep must stay idempotent.
- ADR 0002's "transactional enqueue" wording is aspirational for this path; this ADR is the truth.

## Revisit when
- Late grouping is observed in practice (track "alerts grouped by sweep" as a metric), or
- a job type appears that is NOT idempotent and needs exactly-once hand-off.
