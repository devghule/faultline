# infra/helm

Helm charts for k3s (ADR 0010). Config files are symlinked from `observability/`,
`infra/docker/` and `target-system/load/`, so compose and Kubernetes share one copy.

| Chart | Namespace | Contents |
|---|---|---|
| `observability` | observability | OTel Collector, Prometheus + Alertmanager, Loki, Tempo, Grafana |
| `target-system` | target | the five services, Postgres, Redis, RabbitMQ, Toxiproxy, k6 load |
| `faultline` | faultline | API, worker, web UI, migrations Job, Postgres + pgvector, ingress |
| `lib` | - | shared template: one workload + Service from compact values |

Cross-namespace hostnames (`otel-collector`, `faultline-api`, `rabbitmq`) are ExternalName
Services, so config files keep their compose hostnames.

Secrets come from SOPS in the cluster (`createSecret: false`). For a local cluster:

```bash
bash scripts/ci/k8s-deploy-test.sh   # builds images, creates a k3d cluster, installs and smoke-tests
```
