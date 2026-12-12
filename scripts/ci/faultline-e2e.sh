#!/usr/bin/env bash
# M2 end to end: inject a fault into the target system and check that Faultline turns
# the resulting alerts into one incident with a timeline, evidence and a service graph,
# then auto-resolves it once the fault clears.
# Needs: observability stack, target system (with k6 load) and Faultline (API + worker),
# Faultline started with FAULTLINE_AUTH_MODE=disabled and a short AUTO_RESOLVE_AFTER_S.
set -euo pipefail

API="${FAULTLINE_API:-http://localhost:8000}"
FAULT_S="${FAULT_S:-180}"
OPEN_TIMEOUT="${OPEN_TIMEOUT:-420}"
RESOLVE_TIMEOUT="${RESOLVE_TIMEOUT:-600}"
SUMMARY="${GITHUB_STEP_SUMMARY:-/dev/stdout}"

api() { curl -fsS "$API$1"; }
wait_for() { # seconds, description, command...
  local timeout=$1 what=$2; shift 2
  for _ in $(seq 1 $((timeout / 5))); do
    if "$@" >/dev/null 2>&1; then return 0; fi
    sleep 5
  done
  echo "timed out after ${timeout}s waiting for: $what" >&2
  return 1
}

payment_incident() {
  api "/api/incidents?status=open&service=payment-service" | jq -er '.items[0].id'
}

echo "waiting for the Faultline API..."
wait_for 120 "API health" api /healthz

start=$(date +%s)
echo "injecting error_rate (50% 503s) into payment-service for ${FAULT_S}s"
bash scripts/chaos.sh on payment-service error_rate '{"ratio":0.5,"status":503}' "$FAULT_S"

wait_for "$OPEN_TIMEOUT" "an open payment-service incident" payment_incident
id=$(payment_incident)
opened=$(( $(date +%s) - start ))
echo "incident $id opened after ${opened}s"

has_alerts() { api "/api/incidents/$id" | jq -e '.alert_count >= 1 and (.alerts | map(.alertname) | index("HighErrorRate"))'; }
has_timeline() { api "/api/incidents/$id/timeline" | jq -e 'map(.kind) | index("alert_firing") and index("status_change")'; }
has_evidence() { api "/api/incidents/$id/evidence" | jq -e 'map(select(.kind == "metric_window" and .data.summary.changed)) | length >= 1'; }
has_graph() { api "/api/incidents/$id/graph" | jq -e '.nodes | map(.id) | index("payment-service")'; }

wait_for 60 "HighErrorRate attached" has_alerts
wait_for 60 "timeline events" has_timeline
wait_for 180 "a changed metric in the evidence" has_evidence
wait_for 60 "service graph with payment-service" has_graph

# Ground-truth isolation (CLAUDE.md): while the fault is active, no telemetry may name it,
# or the investigator could read the answer instead of finding it. /chaos routes are not
# instrumented, so neither logs nor traces may mention the fault type or the chaos API.
LOKI="${LOKI:-http://localhost:3100}"
TEMPO="${TEMPO:-http://localhost:3200}"
leaks=$(curl -fsS -G "$LOKI/loki/api/v1/query_range" \
  --data-urlencode 'query={service_name=~".+"} |~ "(?i)(error_rate|/chaos|x-chaos-token)"' \
  --data-urlencode "start=$(( start * 1000000000 ))" --data-urlencode limit=5 \
  | jq '[.data.result[].values[]] | length')
spans=$(curl -fsS -G "$TEMPO/api/search" \
  --data-urlencode 'q={ span.http.route =~ "/chaos.*" || span.url.path =~ "/chaos.*" || name =~ "(?i).*chaos.*" }' \
  --data-urlencode "start=$start" --data-urlencode "end=$(date +%s)" | jq '.traces | length')
if [ "$leaks" -gt 0 ] || [ "$spans" -gt 0 ]; then
  echo "ground-truth leak: $leaks log lines and $spans traces name the fault or the chaos API" >&2
  exit 1
fi
echo "ground truth isolated: no logs or traces name the active fault"

# M3: an investigation runs automatically and always finishes (without API keys it
# fails cleanly with "no provider configured"; it must never hang in queued/running).
investigation_done() {
  api "/api/incidents/$id/investigation" | jq -e '.status | IN("succeeded", "degraded", "failed")'
}
wait_for 180 "the automatic investigation to finish" investigation_done
investigation=$(api "/api/incidents/$id/investigation")

detail=$(api "/api/incidents/$id")
evidence=$(api "/api/incidents/$id/evidence")
timeline=$(api "/api/incidents/$id/timeline")
graph=$(api "/api/incidents/$id/graph")

# Evidence IDs are stable: a re-read after the next refresh returns the same IDs.
ids_before=$(jq -r 'map(.id) | sort | join(",")' <<<"$evidence")
sleep 70
ids_after=$(api "/api/incidents/$id/evidence" | jq -r '[.[] | .id] | sort | join(",")')
comm -23 <(tr ',' '\n' <<<"$ids_before") <(tr ',' '\n' <<<"$ids_after") | grep -q . \
  && { echo "evidence IDs changed between refreshes" >&2; exit 1; }

is_resolved() { api "/api/incidents/$id" | jq -e '.status == "resolved" and .resolved_by == "auto"'; }
echo "waiting for the fault to expire and the incident to auto-resolve..."
wait_for "$RESOLVE_TIMEOUT" "auto-resolve" is_resolved
resolved=$(( $(date +%s) - start ))

{
  echo "### Faultline end to end"
  echo
  echo "| Check | Result |"
  echo "|---|---|"
  echo "| Incident opened | ${opened}s after injection |"
  echo "| Title | $(jq -r .title <<<"$detail") |"
  echo "| Services | $(jq -r '.services | join(", ")' <<<"$detail") |"
  echo "| Alerts | $(jq -r '.alerts | map(.alertname) | unique | join(", ")' <<<"$detail") |"
  echo "| Timeline events | $(jq -r 'map(.kind) | group_by(.) | map("\(.[0]) ×\(length)") | join(", ")' <<<"$timeline") |"
  echo "| Evidence | $(jq -r 'map(.kind) | group_by(.) | map("\(.[0]) ×\(length)") | join(", ")' <<<"$evidence") |"
  echo "| Graph | $(jq -r '[.nodes[].id] | join(", ")' <<<"$graph") |"
  echo "| Investigation | $(jq -r '"\(.status): \(.hypotheses[0].title // .error)"' <<<"$investigation") |"
  echo "| Auto-resolved | ${resolved}s after injection |"
} >> "$SUMMARY"
echo "faultline e2e passed"
