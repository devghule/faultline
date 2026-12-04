# Chaos Lab

Injects known faults into the target system and captures the incidents Faultline builds,
as replayable benchmark goldens with ground truth (ADR 0009).

| Fault | How | Expected root cause |
|---|---|---|
| latency | service-kit fault | target / latency_regression |
| error_rate | service-kit fault | target / application_errors |
| slow_query | lock contention from a side connection | target / database_slow_queries |
| pool_exhaustion | connections held outside the service | target / connection_pool_exhaustion |
| upstream_timeout | payment gateway stops answering | payment-service or gateway / upstream_dependency |
| bad_deploy | redeploy with `RELEASE_DEFECT_RATE` | target / bad_deploy or application_errors |
| cache_outage | Toxiproxy `inventory-cache` disabled | inventory-service / cache_failure |
| queue_backlog | worker slows per message | notification-worker / queue_backlog |
| memory_leak | service-kit fault retains memory | target / resource_exhaustion |
| network_loss | Toxiproxy `payment-api` resets connections | order or payment / network |

About 15% of scenarios are hard cases: two concurrent faults on unrelated services, a fault
during an unrelated deploy (the deployed service must not be blamed), and no-fault noise
runs (no incident should open).

```bash
uv run chaoslab plan --count 20 --seed 7          # what would run
task all:up && uv run chaoslab run --count 5 --out chaos-lab/out   # needs the full stack
```

Each run writes `goldens/<scenario>-<n>.json` (context + frozen tool results + expected
cause) and appends a record to `runs.jsonl` (ground truth, time to incident, investigation
result, grouping). The nightly `chaos-lab` workflow pushes them to the `benchmark-data`
branch.
