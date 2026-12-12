# ADR 0017: Faultline database durability and backups

- **Status:** proposed
- **Date:** 2026-12-12
- **Reversibility:** hard once data matters (moving a live database is the riskiest migration)

## Context
In the Helm chart Faultline's Postgres is a single pod with a 2 Gi PVC on k3s `local-path`
storage, i.e. a directory on the node's boot volume. There are no backups. Losing the node or the
volume loses every incident, evidence snapshot, hypothesis, feedback row and the job queue.
Incidents and feedback are the long-lived value of the product (similar-incident search, evals).

## Options considered
1. **Keep in-cluster Postgres + scheduled `pg_dump` CronJob** to OCI Object Storage (Always Free
   20 GB), with retention (e.g. 7 daily, 4 weekly) and a tested restore. ₹0, simple; RPO = 24 h.
2. **CloudNativePG operator** with WAL archiving to object storage: point-in-time recovery,
   RPO minutes; one more operator to run and learn.
3. **Managed Postgres** (OCI, Neon, Supabase, RDS): backups/HA handled; pgvector support and free
   tier limits vary; adds network latency and an external dependency; may cost money.

## Decision
Option 1 now; a restore drill is part of the deploy runbook. Move to option 2 when the data has
users who would notice losing a day.

## Trade-offs
Gain: recoverable from node loss at ₹0. Give up: up to 24 h of data loss and manual restore time.

## Consequences
- Backups are useless until a restore has been tested; CI or a monthly job should restore the
  latest dump into a scratch database and run `alembic current` + a row count check.
- Retention for Faultline's own tables is needed (evidence grows with every refresh): keep
  resolved incidents' evidence for N days, keep incidents/hypotheses/feedback longer.

## Revisit when
- Someone depends on Faultline daily (RPO must shrink), or the DB exceeds a few GB.
