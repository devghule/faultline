#!/usr/bin/env bash
# Creates a Grafana service account with the Viewer role and prints a token for Faultline's API
# (GRAFANA_API_TOKEN), so the API no longer needs Grafana's admin login.
#   bash scripts/cluster/grafana-viewer-token.sh
# Then: sops infra/secrets/faultline.enc.yaml -> add GRAFANA_API_TOKEN, and remove
# GRAFANA_ADMIN_USER / GRAFANA_ADMIN_PASSWORD from that file. Needs kubectl, sops, jq, curl.
set -euo pipefail
cd "$(dirname "$0")/../.."

creds="$(sops -d infra/secrets/observability.enc.yaml)"
user="$(grep -E '^\s+GF_SECURITY_ADMIN_USER:' <<<"$creds" | sed -E "s/.*: '?([^']*)'?/\1/")"
pass="$(grep -E '^\s+GF_SECURITY_ADMIN_PASSWORD:' <<<"$creds" | sed -E "s/.*: '?([^']*)'?/\1/")"

kubectl -n observability port-forward svc/grafana 13000:3000 >/dev/null 2>&1 &
pf=$!
trap 'kill $pf' EXIT
sleep 3

api() { curl -fsS -u "$user:$pass" -H 'content-type: application/json' "$@"; }
sa_id="$(api "localhost:13000/api/serviceaccounts/search?query=faultline-api" | jq -r '.serviceAccounts[0].id // empty')"
if [ -z "$sa_id" ]; then
  sa_id="$(api -X POST localhost:13000/api/serviceaccounts \
    -d '{"name":"faultline-api","role":"Viewer"}' | jq -r .id)"
fi
api -X POST "localhost:13000/api/serviceaccounts/$sa_id/tokens" \
  -d "{\"name\":\"faultline-api-$(date +%Y%m%d)\"}" | jq -r .key
