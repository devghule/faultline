#!/usr/bin/env bash
# CI: deploy a new inventory-service version, then check the deploy annotation and that
# telemetry carries the new service_version.
set -euo pipefail

GRAFANA_AUTH="${GRAFANA_ADMIN_USER:-admin}:${GRAFANA_ADMIN_PASSWORD:-admin}"
bash "$(dirname "$0")/../deploy-target.sh" inventory-service 1.0.1

curl -fsS --user "$GRAFANA_AUTH" "http://localhost:3000/api/annotations?tags=deploy&tags=inventory-service" \
  | jq -e '.[0].text | test("1.0.0 → 1.0.1")' >/dev/null && echo "✓ deploy annotation recorded"

for _ in $(seq 1 30); do
  if curl -fsS -G http://localhost:9090/api/v1/query \
       --data-urlencode 'query=count(http_server_request_duration_seconds_count{job="target/inventory-service",service_version="1.0.1"})' \
       | jq -e '.data.result | length > 0' >/dev/null; then
    echo "✓ telemetry carries service_version=1.0.1"; exit 0
  fi
  sleep 5
done
echo "✗ no telemetry with the new version"; exit 1
