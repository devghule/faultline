#!/usr/bin/env bash
# End-to-end smoke test of the target system (ADR 0006).
# Assumes the observability stack and the target system are running (task obs:up target:up).
#
# 1. every service is ready
# 2. real requests succeed (and expected client errors are returned)
# 3. every service's traces, metrics and logs reached Tempo, Prometheus and Loki
# 4. probe endpoints produced no telemetry
set -euo pipefail

# name:port of each instrumented HTTP service under test
read -r -a SERVICES <<<"${TARGET_SERVICES:-order-service:8081 inventory-service:8083 payment-service:8082 notification-worker:8084}"
# services that must be ready but send no telemetry (third-party stand-ins)
read -r -a READY_ONLY <<<"${TARGET_READY_ONLY:-payment-gateway-mock:8085}"

pass() { echo "✓ $*"; }
fail() { echo "✗ $*"; exit 1; }

retry() { # name, command...
  local name="$1"; shift
  for _ in $(seq 1 40); do
    if "$@" >/dev/null 2>&1; then pass "$name"; return 0; fi
    sleep 3
  done
  fail "$name"
}

expect_status() { # expected method url [body]
  local expected="$1" method="$2" url="$3" body="${4:-}" got
  if [ -n "$body" ]; then
    got=$(curl -s -o /dev/null -w '%{http_code}' -X "$method" -H 'content-type: application/json' -d "$body" "$url")
  else
    got=$(curl -s -o /dev/null -w '%{http_code}' -X "$method" "$url")
  fi
  [ "$got" = "$expected" ] || fail "$method $url: expected $expected, got $got"
  pass "$method $url -> $got"
}

for svc in "${SERVICES[@]}" "${READY_ONLY[@]}"; do
  retry "${svc%%:*} ready" curl -fsS "http://localhost:${svc##*:}/readyz"
done

# ---------------------------------------------------------------- traffic
run_id="smoke-$RANDOM"
for i in 1 2 3; do
  expect_status 200 GET "http://localhost:8083/items"
  expect_status 200 GET "http://localhost:8083/items/SKU-100$i"
  expect_status 201 POST "http://localhost:8083/reservations" "{\"orderId\":\"$run_id-$i\",\"items\":[{\"sku\":\"SKU-1001\",\"qty\":1}]}"
done
expect_status 200 POST "http://localhost:8083/reservations" "{\"orderId\":\"$run_id-1\",\"items\":[{\"sku\":\"SKU-1001\",\"qty\":1}]}"
expect_status 404 GET "http://localhost:8083/items/NOPE"
expect_status 204 DELETE "http://localhost:8083/reservations/$run_id-1"
# payment-service: new charge, idempotent replay, validation
expect_status 201 POST "http://localhost:8082/payments" "{\"orderId\":\"$run_id-pay\",\"amountCents\":1999}"
expect_status 200 POST "http://localhost:8082/payments" "{\"orderId\":\"$run_id-pay\",\"amountCents\":1999}"
expect_status 400 POST "http://localhost:8082/payments" '{"orderId":"","amountCents":0}'
# order-service: the full flow (inventory -> payment -> outbox -> RabbitMQ -> worker)
order_body=$(curl -fsS -X POST -H 'content-type: application/json' \
  -d '{"customerId":"smoke","items":[{"sku":"SKU-1004","qty":1}]}' "http://localhost:8081/orders")
order_id=$(jq -r .id <<<"$order_body")
[ "$(jq -r .status <<<"$order_body")" = "confirmed" ] || fail "order not confirmed: $order_body"
pass "POST /orders -> confirmed ($order_id)"
expect_status 200 GET "http://localhost:8081/orders/$order_id"
expect_status 422 POST "http://localhost:8081/orders" '{"customerId":"smoke","items":[{"sku":"NOPE","qty":1}]}'
expect_status 409 POST "http://localhost:8081/orders" '{"customerId":"smoke","items":[{"sku":"SKU-1020","qty":100}]}'
expect_status 400 POST "http://localhost:8081/orders" '{"customerId":"","items":[]}'

for svc in "${SERVICES[@]}"; do
  curl -fsS "http://localhost:${svc##*:}/healthz" >/dev/null
  curl -fsS "http://localhost:${svc##*:}/readyz" >/dev/null
done

# ---------------------------------------------------------------- telemetry
has_traces() {
  curl -fsS -G http://localhost:3200/api/search --data-urlencode "q={resource.service.name=\"$1\"}" \
    | jq -e '.traces | length > 0'
}
has_http_metrics() {
  [ "$1" = "notification-worker" ] && return 0 # a consumer: no HTTP server metrics
  curl -fsS -G http://localhost:9090/api/v1/query \
    --data-urlencode "query=sum(http_server_request_duration_seconds_count{job=\"target/$1\"})" \
    | jq -e '.data.result | length > 0'
}
has_version_label() {
  curl -fsS -G http://localhost:9090/api/v1/query \
    --data-urlencode "query=count({job=\"target/$1\", service_version!=\"\"})" \
    | jq -e '.data.result | length > 0'
}
has_logs_with_trace_id() {
  curl -fsS -G http://localhost:3100/loki/api/v1/query_range \
    --data-urlencode "query={service_name=\"$1\"} | trace_id != \"\"" --data-urlencode "since=15m" \
    | jq -e '.data.result | length > 0'
}
no_probe_metrics() {
  curl -fsS -G http://localhost:9090/api/v1/query \
    --data-urlencode "query=count(http_server_request_duration_seconds_count{http_route=~\"/healthz|/readyz|/chaos.*\"})" \
    | jq -e '.data.result | length == 0'
}

for svc in "${SERVICES[@]}"; do
  name="${svc%%:*}"
  retry "$name: traces in Tempo" has_traces "$name"
  retry "$name: HTTP metrics in Prometheus" has_http_metrics "$name"
  retry "$name: service_version label on metrics" has_version_label "$name"
  retry "$name: logs with trace_id in Loki" has_logs_with_trace_id "$name"
done
if no_probe_metrics >/dev/null; then pass "no telemetry for /healthz, /readyz, /chaos"; else fail "probe endpoints produced metrics"; fi

gateway_calls_traced_as_client_spans() {
  curl -fsS -G http://localhost:3200/api/search \
    --data-urlencode 'q={resource.service.name="payment-service" && kind=client && span.server.address="payment-gateway-mock"}' \
    | jq -e '.traces | length > 0'
}
gateway_sends_nothing() {
  curl -fsS -G http://localhost:9090/api/v1/query \
    --data-urlencode 'query=count({job="target/payment-gateway-mock"})' | jq -e '.data.result | length == 0'
}
retry "payment-service traces its gateway calls (client spans)" gateway_calls_traced_as_client_spans

one_trace_across_all_services() {
  local tid
  tid=$(curl -fsS -G http://localhost:3200/api/search \
    --data-urlencode "q={resource.service.name=\"order-service\" && span.http.route=\"/orders\" && span.http.response.status_code=201}" \
    | jq -r '.traces[0].traceID // empty')
  [ -n "$tid" ] || return 1
  curl -fsS "http://localhost:3200/api/traces/$tid" \
    | jq -e '[.batches[].resource.attributes[] | select(.key=="service.name") | .value.stringValue] | unique
             | contains(["order-service","inventory-service","payment-service","notification-worker"])'
}
notification_sent() {
  curl -fsS -G http://localhost:9090/api/v1/query \
    --data-urlencode 'query=sum(notifications_processed_total{outcome="sent"})' | jq -e '.data.result[0].value[1] | tonumber > 0'
}
queue_metrics() {
  curl -fsS -G http://localhost:9090/api/v1/query \
    --data-urlencode 'query=rabbitmq_queue_messages_ready{queue="notifications.order-placed"}' | jq -e '.data.result | length > 0'
}
retry "one order = one trace across order, inventory, payment and notification-worker" one_trace_across_all_services
retry "notification-worker sent the notification" notification_sent
retry "RabbitMQ queue depth in Prometheus" queue_metrics
if gateway_sends_nothing >/dev/null; then pass "gateway mock sends no telemetry (black box)"; else fail "gateway mock sent telemetry"; fi

echo "--- memory use"
docker stats --no-stream --format '{{.Name}}\t{{.MemUsage}}' | sort
