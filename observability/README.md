# observability

Config as code for the observability stack (ADR 0006). Compose file: `infra/docker/compose.observability.yaml`.

| Component | Port | Config |
|---|---|---|
| OTel Collector | 4317 gRPC, 4318 HTTP, 13133 health | `otel-collector/config.yaml` |
| Prometheus | 9090 | `prometheus/prometheus.yml`, rules in `prometheus/rules/` |
| Alertmanager | 9093 | `alertmanager/alertmanager.yml` |
| Loki | 3100 | `loki/config.yaml` |
| Tempo | 3200 | `tempo/config.yaml` (service graphs → Prometheus) |
| Grafana | 3000 (admin/admin, anonymous viewer) | `grafana/provisioning/`, dashboards in `grafana/dashboards/` |

**Flow:** services → OTLP → Collector → metrics to Prometheus (native OTLP receiver), logs to Loki (native OTLP), traces to Tempo. Tempo's metrics-generator writes service-graph edges to Prometheus. Grafana links traces ↔ logs via `trace_id`.

```bash
task obs:up      # start
task obs:smoke   # send a test trace, metric and log, check each backend
task obs:down
```

CI runs `obs:smoke` on every PR and prints each container's memory use.

**Querying tips:** with `service.namespace=target`, Prometheus sets `job="target/<service>"`. Promoted labels on every series: `service_namespace`, `service_version`, `deployment_environment_name`. In Loki, `service_name` is an index label; `service_version`, `trace_id` and `span_id` are structured metadata.
