#!/usr/bin/env bash
# Smoke test for the observability stack: send one trace, metric and log through the
# OTel Collector and check that each one arrives in Tempo, Prometheus and Loki.
# Assumes `task obs:up` (or the compose file) is running on the faultline-net network.
set -euo pipefail

TELEMETRYGEN="ghcr.io/open-telemetry/opentelemetry-collector-contrib/telemetrygen:v0.128.0"
SVC="obs-smoke-$RANDOM"
GRAFANA_AUTH="${GRAFANA_ADMIN_USER:-admin}:${GRAFANA_ADMIN_PASSWORD:-admin}"

wait_for() { # name url
  for _ in $(seq 1 60); do
    if curl -fsS "$2" >/dev/null 2>&1; then echo "✓ $1 ready"; return 0; fi
    sleep 2
  done
  echo "✗ $1 not ready: $2"; return 1
}

retry() { # name, command...
  local name="$1"; shift
  for _ in $(seq 1 30); do
    if "$@"; then echo "✓ $name"; return 0; fi
    sleep 3
  done
  echo "✗ $name"; return 1
}

wait_for collector  http://localhost:13133/
wait_for prometheus http://localhost:9090/-/ready
wait_for loki       http://localhost:3100/ready
wait_for tempo      http://localhost:3200/ready
wait_for grafana    http://localhost:3000/api/health

gen() { docker run --rm --network faultline-net "$TELEMETRYGEN" "$@" \
          --otlp-endpoint otel-collector:4317 --otlp-insecure --service "$SVC"; }
gen traces  --traces 5
gen metrics --metrics 5
gen logs    --logs 5
echo "sent telemetry as service.name=$SVC"

trace_found() {
  curl -fsS -G http://localhost:3200/api/search --data-urlencode "tags=service.name=$SVC" \
    | jq -e '.traces | length > 0' >/dev/null
}
metric_found() {
  curl -fsS -G http://localhost:9090/api/v1/query --data-urlencode "query=count({job=\"$SVC\"})" \
    | jq -e '.data.result | length > 0' >/dev/null
}
log_found() {
  curl -fsS -G http://localhost:3100/loki/api/v1/query_range \
    --data-urlencode "query={service_name=\"$SVC\"}" --data-urlencode "since=10m" \
    | jq -e '.data.result | length > 0' >/dev/null
}
datasources_ok() {
  local ok=0 body
  # Prometheus and Loki implement Grafana's health API; the Tempo plugin does not, so Tempo
  # is checked by calling it through Grafana's datasource proxy.
  if curl -fsS --user "$GRAFANA_AUTH" "http://localhost:3000/api/datasources/proxy/uid/tempo/api/echo" >/dev/null; then
    echo "  datasource tempo: OK (via proxy)"
  else
    echo "  datasource tempo: proxy call failed"; ok=1
  fi
  for uid in prometheus loki; do
    body="$(curl -sS --user "$GRAFANA_AUTH" "http://localhost:3000/api/datasources/uid/$uid/health" || true)"
    if jq -e '.status == "OK"' >/dev/null 2>&1 <<<"$body"; then
      echo "  datasource $uid: OK"
    else
      echo "  datasource $uid: $body"; ok=1
    fi
  done
  return "$ok"
}

retry "trace in Tempo"         trace_found
retry "metric in Prometheus"   metric_found
retry "log in Loki"            log_found
retry "Grafana datasources OK" datasources_ok

echo "--- memory use"
docker stats --no-stream --format '{{.Name}}\t{{.MemUsage}}' | sort
