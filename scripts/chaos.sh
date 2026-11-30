#!/usr/bin/env bash
# Fault switches for the target system (ADR 0006).
#   scripts/chaos.sh on  SERVICE TYPE ['{"param":1}'] [DURATION_S]
#   scripts/chaos.sh off SERVICE ID
#   scripts/chaos.sh list [SERVICE]
# Examples:
#   scripts/chaos.sh on payment-service error_rate '{"ratio":0.5}' 120
#   scripts/chaos.sh on inventory-service slow_query '{"table":"items","hold_ms":1500}'
#   scripts/chaos.sh on payment-gateway-mock upstream_timeout
set -euo pipefail

TOKEN="${CHAOS_TOKEN:-local-dev-chaos-token}"
declare -A PORTS=(
  [order-service]=8081 [payment-service]=8082 [inventory-service]=8083
  [notification-worker]=8084 [payment-gateway-mock]=8085
)

url() {
  local port="${PORTS[$1]:-}"
  [ -n "$port" ] || { echo "unknown service: $1 (one of: ${!PORTS[*]})" >&2; exit 2; }
  echo "http://localhost:$port/chaos/faults"
}

case "${1:-}" in
  on)
    service="${2:?service}" type="${3:?type}" params="${4:-{\}}" duration="${5:-300}"
    curl -fsS -X POST "$(url "$service")" -H "x-chaos-token: $TOKEN" -H 'content-type: application/json' \
      -d "{\"type\":\"$type\",\"params\":$params,\"duration_s\":$duration}"
    echo ;;
  off)
    curl -fsS -X DELETE "$(url "${2:?service}")/${3:?fault id}" -H "x-chaos-token: $TOKEN" && echo "stopped" ;;
  list)
    for service in ${2:-${!PORTS[*]}}; do
      printf '%s: ' "$service"
      curl -fsS "$(url "$service")" -H "x-chaos-token: $TOKEN" || echo "unreachable"
      echo
    done ;;
  *)
    sed -n '2,10p' "$0"; exit 2 ;;
esac
