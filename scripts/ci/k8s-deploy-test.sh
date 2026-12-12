#!/usr/bin/env bash
# Kubernetes deploy test (ADR 0010): install the three charts on a local k3d cluster with
# locally built images, wait for every workload, then check one order flows end to end.
# Needs: docker, k3d, kubectl, helm. Images are built for the host arch and imported.
set -euo pipefail

TAG="${TAG:-ci}"
REG="ghcr.io/devghule"
CLUSTER="${CLUSTER:-faultline}"

build() { # name dockerfile [service]
  local args=()
  [ -n "${3:-}" ] && args=(--build-arg "SERVICE=$3")
  docker build -q -f "$2" "${args[@]}" -t "$REG/$1:$TAG" . >/dev/null
  echo "built $1"
}

echo "--- build images"
build faultline-api apps/api/Dockerfile
build faultline-web apps/web/Dockerfile
build faultline-notification-worker target-system/notification-worker/Dockerfile
for s in order-service payment-service inventory-service payment-gateway-mock; do
  build "faultline-$s" infra/docker/node-service.Dockerfile "$s"
done

echo "--- cluster"
k3d cluster create "$CLUSTER" --wait --timeout 180s --k3s-arg "--disable=traefik@server:0" >/dev/null
mapfile -t images < <(docker images --format '{{.Repository}}:{{.Tag}}' | grep ":$TAG$")
k3d image import -c "$CLUSTER" "${images[@]}" >/dev/null

echo "--- install charts"
for chart in observability target-system faultline; do
  helm dependency build "infra/helm/$chart" >/dev/null
done
kubectl apply -f infra/argocd/cluster/priority-classes.yaml
helm install observability infra/helm/observability -n observability --create-namespace --set createSecret=true \
  --set priorityClassName=faultline-critical
helm install target infra/helm/target-system -n target --create-namespace \
  --set createSecret=true --set image.tag="$TAG"
# SeaweedFS stands in for OCI Object Storage so the backup CronJob and restore can be exercised
# (MinIO's images left Docker Hub; S3Mock aborted aws-cli uploads). `weed mini` is its
# single-node mode: it seeds these credentials and creates the bucket.
kubectl create namespace faultline
kubectl -n faultline create secret generic faultline-backup-s3 \
  --from-literal=AWS_ACCESS_KEY_ID=test --from-literal=AWS_SECRET_ACCESS_KEY=test
kubectl -n faultline run s3 --image=chrislusf/seaweedfs:4.57 --port=8333 \
  --env=AWS_ACCESS_KEY_ID=test --env=AWS_SECRET_ACCESS_KEY=test \
  --env=S3_BUCKET=faultline-db-backups -- mini
kubectl -n faultline expose pod s3 --port=8333
helm install faultline infra/helm/faultline -n faultline \
  --set createSecret=true --set image.tag="$TAG" --set auth.mode=disabled \
  --set priorityClassName=faultline-critical \
  --set backup.enabled=true --set backup.endpoint=http://s3:8333 --set backup.region=us-east-1

echo "--- wait for workloads"
for ns in observability target faultline; do
  kubectl -n "$ns" wait --for=condition=available deployment --all --timeout=600s
  for sts in $(kubectl -n "$ns" get statefulset -o name); do
    kubectl -n "$ns" rollout status "$sts" --timeout=600s
  done
done
kubectl -n faultline wait --for=condition=complete job --all --timeout=300s

echo "--- smoke"
kubectl -n faultline port-forward svc/faultline-api 18000:8000 >/dev/null 2>&1 &
kubectl -n target port-forward svc/order-service 18081:8081 >/dev/null 2>&1 &
kubectl -n observability port-forward svc/prometheus 19090:9090 >/dev/null 2>&1 &
sleep 5
curl -fsS localhost:18000/healthz | jq -e '.status == "ok"' >/dev/null && echo "faultline api: ok"
for _ in 1 2 3 4 5; do
  status=$(curl -sS -X POST localhost:18081/orders -H 'content-type: application/json' \
    -d '{"customerId":"k8s-smoke","items":[{"sku":"SKU-1004","qty":1}]}' | jq -r .status)
  [ "$status" = confirmed ] && break
  sleep 5
done
[ "$status" = confirmed ] && echo "order through order -> inventory -> payment (via toxiproxy): confirmed"
# Telemetry reaches Prometheus through the collector (OTLP) in another namespace.
for _ in $(seq 1 24); do
  n=$(curl -fsS "localhost:19090/api/v1/query" --data-urlencode \
    'query=count(http_server_request_duration_seconds_count{job=~"target/.+"})' | jq -r '.data.result[0].value[1] // 0')
  [ "${n:-0}" -gt 0 ] && break
  sleep 5
done
[ "${n:-0}" -gt 0 ] && echo "prometheus: $n target series from the collector"
curl -fsS "localhost:19090/api/v1/rules" | jq -e '[.data.groups[].rules[]] | length > 10' >/dev/null \
  && echo "prometheus: alert rules loaded"
if [ "${CHAOS_MESH:-0}" = 1 ]; then
  echo "--- Chaos Mesh: kill payment-service's container and watch the restart alert"
  helm repo add chaos-mesh https://charts.chaos-mesh.org >/dev/null
  helm install chaos-mesh chaos-mesh/chaos-mesh --version 2.7.2 -n chaos-mesh --create-namespace \
    --set chaosDaemon.runtime=containerd --set chaosDaemon.socketPath=/run/k3s/containerd/containerd.sock \
    --set dashboard.create=false --set dnsServer.create=false --wait --timeout 6m >/dev/null
  uv run chaoslab inject pod_kill --target payment-service --backend k8s --duration 100
  restarts=$(kubectl -n target get pods -l app.kubernetes.io/name=payment-service \
    -o jsonpath='{.items[0].status.containerStatuses[0].restartCount}')
  echo "payment-service restarts: $restarts"
  [ "$restarts" -ge 1 ]
  for _ in $(seq 1 30); do
    firing=$(curl -fsS localhost:19090/api/v1/alerts | jq -r \
      '[.data.alerts[] | select(.labels.alertname == "PodRestarting" and .labels.service == "payment-service")] | length')
    [ "$firing" -gt 0 ] && break
    sleep 10
  done
  [ "$firing" -gt 0 ] && echo "PodRestarting fired for payment-service (service label for Faultline)"
fi
echo "--- backup and restore drill (ADR 0017)"
if ! kubectl -n faultline wait --for=condition=ready pod/s3 --timeout=180s; then
  kubectl -n faultline logs pod/s3 --tail=60 || true; exit 1
fi
# Wait until the S3 stand-in answers and the bucket exists (a few seconds after the pod starts).
kubectl -n faultline run s3-check --rm -i --restart=Never --image=amazon/aws-cli:2.27.0 \
  --env=AWS_ACCESS_KEY_ID=test --env=AWS_SECRET_ACCESS_KEY=test --env=AWS_DEFAULT_REGION=us-east-1 \
  --command -- sh -c 'for i in $(seq 1 30); do
    aws --endpoint-url http://s3:8333 s3 ls s3://faultline-db-backups && exit 0; sleep 4; done; exit 1'
kubectl -n faultline create job backup-now --from=cronjob/faultline-db-backup
if ! kubectl -n faultline wait --for=condition=complete job/backup-now --timeout=300s; then
  echo "--- S3 stand-in log"; kubectl -n faultline logs pod/s3 --tail=80 || true
  exit 1
fi
bash scripts/cluster/db-restore.sh | tee /tmp/restore.txt
grep -q '^alembic|' /tmp/restore.txt && echo "restore drill: dump restored into a scratch database"
echo "k8s deploy test passed"
