#!/usr/bin/env bash
# Switches on each core fault (ADR 0006) and checks that the expected alert fires.
# Needs the observability stack and target system running, with the k6 load on.
# Writes a markdown results table to $RESULTS (default: fault-verification.md).
set -euo pipefail

TOKEN="${CHAOS_TOKEN:-local-dev-chaos-token}"
RESULTS="${RESULTS:-fault-verification.md}"
FIRE_TIMEOUT="${FIRE_TIMEOUT:-360}"
CLEAR_TIMEOUT="${CLEAR_TIMEOUT:-420}"

# name | port | type | params | expected alertname regex | label selector
FAULTS=(
  "latency|8083|latency|{\"ms\":800,\"path_prefix\":\"/reservations\"}|HighLatencyP95|job=\"target/inventory-service\""
  "error_rate|8082|error_rate|{\"ratio\":0.5,\"status\":503}|HighErrorRate|job=\"target/payment-service\""
  "slow_query|8083|slow_query|{\"table\":\"items\",\"hold_ms\":1500}|HighLatencyP95|SlowDatabaseQueries|job=\"target/inventory-service\""
  "pool_exhaustion|8082|pool_exhaustion|{\"connections\":10}|DBPoolSaturated|job=\"target/payment-service\""
  "upstream_timeout|8085|upstream_timeout|{\"ms\":30000}|UpstreamCallsFailing|job=\"target/payment-service\""
)

firing() { # alert regex, selector -> prints matching firing alert names
  curl -fsS -G http://localhost:9090/api/v1/query \
    --data-urlencode "query=ALERTS{alertstate=\"firing\",alertname=~\"$1\",$2}" \
    | jq -r '[.data.result[].metric.alertname] | unique | join(",")'
}
any_firing() {
  curl -fsS -G http://localhost:9090/api/v1/query \
    --data-urlencode 'query=ALERTS{alertstate="firing",severity=~"page|warning",alertname!="OrderTrafficStopped"}' \
    | jq -r '[.data.result[].metric.alertname] | unique | join(",")'
}
wait_quiet() {
  for _ in $(seq 1 $((CLEAR_TIMEOUT / 10))); do
    [ -z "$(any_firing)" ] && return 0
    sleep 10
  done
  echo "  (alerts still firing: $(any_firing))"
}

echo "| Fault | Target | Expected alert | Result | Time to fire |" > "$RESULTS"
echo "|---|---|---|---|---|" >> "$RESULTS"

echo "waiting for a quiet baseline..."
wait_quiet
failures=0
for spec in "${FAULTS[@]}"; do
  IFS='|' read -r name port type params rest <<<"$spec"
  selector="${rest##*|}"
  expected="${rest%|*}"
  target=$(sed -E 's/job="target\/(.*)"/\1/' <<<"$selector")
  echo "== $name on port $port, expecting $expected for $target"

  id=$(curl -fsS -X POST "http://localhost:$port/chaos/faults" -H "x-chaos-token: $TOKEN" \
    -H 'content-type: application/json' -d "{\"type\":\"$type\",\"params\":$params,\"duration_s\":600}" | jq -r .id)
  start=$(date +%s)
  fired=""
  for _ in $(seq 1 $((FIRE_TIMEOUT / 10))); do
    fired=$(firing "$expected" "$selector")
    [ -n "$fired" ] && break
    sleep 10
  done
  took=$(( $(date +%s) - start ))
  curl -fsS -X DELETE "http://localhost:$port/chaos/faults/$id" -H "x-chaos-token: $TOKEN" >/dev/null

  if [ -n "$fired" ]; then
    echo "  ✓ $fired fired after ${took}s"
    echo "| \`$type\` | $target | $expected | ✓ $fired | ${took}s |" >> "$RESULTS"
  else
    echo "  ✗ nothing fired within ${FIRE_TIMEOUT}s"
    echo "| \`$type\` | $target | $expected | ✗ not fired | > ${FIRE_TIMEOUT}s |" >> "$RESULTS"
    failures=$((failures + 1))
  fi
  echo "  waiting for alerts to clear..."
  wait_quiet
done

cat "$RESULTS"
exit "$failures"
