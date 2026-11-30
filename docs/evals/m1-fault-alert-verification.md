# M1: every core fault fires its alert

Run: GitHub Actions *Verify faults fire alerts* (run 46401812470), 2026-11-30, on a fresh stack with always-on k6 load.
Each fault is switched on via the fault-switch API (ADR 0006), the expected alert must reach `firing`, then the fault is stopped and the stack must go quiet before the next one.

| Fault | Target | Expected alert | Result | Time to fire |
|---|---|---|---|---|
| `latency` 800 ms on `/reservations` | inventory-service | HighLatencyP95 | ✓ HighLatencyP95 | 150 s |
| `error_rate` 50% (503) | payment-service | HighErrorRate | ✓ HighErrorRate | 90 s |
| `slow_query` lock contention on `items` | inventory-service | HighLatencyP95 or SlowDatabaseQueries | ✓ HighLatencyP95 | 150 s |
| `pool_exhaustion` 10 connections | payment-service | DBPoolSaturated | ✓ DBPoolSaturated | 80 s |
| `upstream_timeout` on the gateway | payment-service | UpstreamCallsFailing | ✓ UpstreamCallsFailing | 91 s |

Times include each alert's `for:` duration (1–2 min), so detection itself is about 30 s.

## What the first run found

The first run (46394536655) passed 4 of 5: **upstream_timeout fired nothing**. The OTel undici
instrumentation records a call aborted by the client's own timeout as an ordinary call with no
`error.type`, so a gateway that never answered looked healthy in `http.client.request.duration`.
Fix (PR #40): the service-kit HTTP client counts timeouts, network errors and 5xx in
`http.client.request.failures`, and `UpstreamCallsFailing` uses that counter.

This is exactly the kind of telemetry blind spot Faultline has to cope with: the effect of a fault
was visible in traces (payment-service 502s) but invisible in the metric an engineer would check first.

Reproduce: `task obs:up target:up`, wait ~3 min, then `bash scripts/ci/verify-faults.sh`.
