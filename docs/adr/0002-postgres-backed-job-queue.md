# ADR 0002: Postgres-backed job queue (Procrastinate) and failure isolation

- **Status:** accepted
- **Date:** 2026-11-30

> **Note (2026-12-12):** superseded in part by [ADR 0013](0013-enqueue-after-commit.md). The code
> enqueues *after* the transaction commits, with a sweeper for jobs lost in between, rather than in
> the same transaction. The "transactional enqueue" consequence below describes the original intent.

## Context
Faultline runs investigations as background jobs. A monitoring tool that shares infrastructure with what it monitors goes blind exactly when it is needed.

## Options considered
1. **Reuse the target system's RabbitMQ:** zero new infra, but a shared failure domain. Rejected.
2. **BullMQ/Redis or Celery/Redis:** popular, but one more stateful component to run and monitor, and Redis is not durable by default.
3. **Temporal:** durable workflows, but heavy to operate.
4. **Procrastinate on Faultline's own Postgres:** no new component; jobs and incident state commit in one transaction.

## Decision
Use **Procrastinate** on Faultline's own Postgres. Faultline shares **no** infrastructure with the target system.

## Consequences
- Fewer moving parts; transactional enqueue removes dual-write bugs (no outbox needed).
- Throughput ceiling is far below what Postgres-backed queues can handle; acceptable for incident volumes.
- Faultline must monitor its own queue depth and job latency.
