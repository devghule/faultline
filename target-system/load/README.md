# load (k6)

Always-on traffic for the target system, so dashboards are never empty and every fault has visible impact.

| Scenario | Rate (LOAD_SCALE=1) | What it does |
|---|---|---|
| browse | 4/s | `GET /items` or `GET /items/:sku` |
| place_order | 2/s | `POST /orders` with 1–3 random items; half of the successful ones are looked up right after |
| bad_request | 0.5/s | Unknown SKUs and invalid bodies: the baseline of client errors a healthy system still sees |

- Runs as the `load` service in `infra/docker/compose.target.yaml`; never stops on errors (it's a traffic source, not a test).
- k6's own metrics go through the OTel Collector with a `k6_` prefix (`job="k6-load"`), so client-side latency can be compared with server-side.
- `task load:scale SCALE=2` doubles the traffic; `task load:pause` stops it.
- Try it locally: `LOAD_DURATION=30s k6 run target-system/load/traffic.js` with `ORDER_URL` / `INVENTORY_URL` pointing at the services.
