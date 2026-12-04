#!/usr/bin/env bash
# Deploys a new version of a target service and records it as a Grafana annotation tagged
# `deploy` (ADR 0006). Those annotations are the deploy log Faultline reads.
#   scripts/deploy-target.sh SERVICE VERSION [DEFECT_RATE]
#   e.g. scripts/deploy-target.sh payment-service 1.1.0
# DEFECT_RATE (0-1) ships a defective release for the bad_deploy fault (ADR 0009): that share
# of requests fails with a real TypeError. It is set in the environment only, never in telemetry.
set -euo pipefail

SERVICE="${1:?usage: deploy-target.sh SERVICE VERSION}"
VERSION="${2:?usage: deploy-target.sh SERVICE VERSION [DEFECT_RATE]}"
DEFECT_RATE="${3:-0}"
COMPOSE=(docker compose -f "$(dirname "$0")/../infra/docker/compose.target.yaml")
GRAFANA_URL="${GRAFANA_URL:-http://localhost:3000}"
GRAFANA_AUTH="${GRAFANA_ADMIN_USER:-admin}:${GRAFANA_ADMIN_PASSWORD:-admin}"

case "$SERVICE" in
  order-service|payment-service|inventory-service|notification-worker) ;;
  *) echo "unknown service: $SERVICE" >&2; exit 2 ;;
esac
[[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+([-+][0-9A-Za-z.-]+)?$ ]] || { echo "version must be semver: $VERSION" >&2; exit 2; }

# order-service -> ORDER_SERVICE_VERSION (the variable compose.target.yaml reads)
var="$(tr '[:lower:]-' '[:upper:]_' <<<"$SERVICE")_VERSION"
previous=$("${COMPOSE[@]}" exec -T "$SERVICE" printenv SERVICE_VERSION 2>/dev/null | tr -d '\r' || echo "none")

[[ "$DEFECT_RATE" =~ ^(0(\.[0-9]+)?|1(\.0+)?)$ ]] || { echo "defect rate must be in [0,1]: $DEFECT_RATE" >&2; exit 2; }
defect_var="${var%_VERSION}_DEFECT_RATE"

echo "deploying $SERVICE $previous -> $VERSION"
env "$var=$VERSION" "$defect_var=$DEFECT_RATE" "${COMPOSE[@]}" up -d --build --no-deps --wait --wait-timeout 180 "$SERVICE"

now_ms=$(( $(date +%s) * 1000 ))
curl -fsS -X POST "$GRAFANA_URL/api/annotations" --user "$GRAFANA_AUTH" -H 'content-type: application/json' \
  -d "$(jq -n --arg s "$SERVICE" --arg v "$VERSION" --arg p "$previous" --argjson t "$now_ms" \
        '{time: $t, tags: ["deploy", $s, ("version:" + $v)], text: ("Deployed " + $s + " " + $p + " → " + $v)}')" \
  | jq -r '"annotation \(.id) created"'
echo "done. Note: 'task target:up' rebuilds every service with its default version unless $var is set."
