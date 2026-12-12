# ADR 0015: Investigation runs must always reach a terminal state

- **Status:** accepted
- **Date:** 2026-12-12
- **Reversibility:** easy

## Context
`request_investigation` refuses to queue a run while another is `queued` or `running` for the
incident. `run_investigation` catches `Exception` so the row never stays `running`. But a worker
that is OOM-killed, SIGKILLed or cancelled (`asyncio.CancelledError` is a `BaseException`, not an
`Exception`) during a run leaves the row `running` forever, and that incident can never be
investigated again. `investigate_task` has `retry=0`, so nothing picks it up.

## Options considered
1. **Lease / heartbeat:** the worker updates `heartbeat_at`; a periodic job marks runs with a stale
   heartbeat as `failed (abandoned)`. Precise, a little more code.
2. **Timeout sweep:** a periodic job fails runs `running` longer than N minutes (N > worst-case run).
   Simplest; detection is slower.
3. **Rely on Procrastinate's stalled-job retry:** recovers the job, not our own `investigations` row.

## Decision
Option 2 now (e.g. fail runs `running` > 10 min or `queued` > 30 min, every minute), and catch
`BaseException` in the `finally` path to mark the row before re-raising. Upgrade to option 1 if
runs become long or variable.

## Trade-offs
Gain: no incident is permanently blocked. Give up: a genuinely slow run past the limit is failed
(acceptable: budgets already bound runs to a few minutes).

## Revisit when
- Runs legitimately take longer than the timeout (bigger models, more tool calls).
