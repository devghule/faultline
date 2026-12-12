#!/usr/bin/env bash
# Writes the cluster's SOPS-encrypted Secrets (ADR 0010). Plaintext never touches the repo.
#   bash scripts/cluster/make-secrets.sh [.env]
# Reads from .env: GITHUB_OAUTH_CLIENT_ID, GITHUB_OAUTH_CLIENT_SECRET, ALLOWED_GITHUB_LOGINS,
# GEMINI_API_KEY, GROQ_API_KEY, OPENROUTER_API_KEY, DUCKDNS_TOKEN, DUCKDNS_DOMAIN,
# ALERTMANAGER_TELEGRAM_BOT_TOKEN, ALERTMANAGER_TELEGRAM_CHAT_ID, ALERTMANAGER_HEALTHCHECKS_PING_URL,
# BACKUP_S3_ACCESS_KEY_ID, BACKUP_S3_SECRET_ACCESS_KEY (terraform output backup_credentials).
# Generates random DB passwords, session secret, webhook and chaos tokens, Grafana password.
# Needs: sops, age (age-keygen), openssl.
set -euo pipefail
cd "$(dirname "$0")/../.."

ENV_FILE="${1:-.env}"
KEY_FILE="${SOPS_AGE_KEY_FILE:-$HOME/.config/sops/age/keys.txt}"
OUT=infra/secrets

for tool in sops age-keygen openssl; do
  command -v "$tool" >/dev/null || { echo "missing $tool (see infra/secrets/README.md)" >&2; exit 1; }
done
if ls "$OUT"/*.enc.yaml >/dev/null 2>&1 && [ "${ROTATE:-}" != 1 ]; then
  echo "encrypted secrets already exist; edit them with sops, or ROTATE=1 to regenerate all" >&2
  exit 1
fi

# Read only the variables we need from .env (no sourcing: values may contain $ or quotes).
get() { grep -E "^$1=" "$ENV_FILE" 2>/dev/null | tail -1 | cut -d= -f2- | tr -d '\r' | sed -e 's/^"//' -e 's/"$//'; }
rand() { openssl rand -hex 24; }

if [ ! -f "$KEY_FILE" ]; then
  mkdir -p "$(dirname "$KEY_FILE")"
  age-keygen -o "$KEY_FILE" 2>/dev/null
  chmod 600 "$KEY_FILE"
  echo "created age key $KEY_FILE (back it up somewhere safe; it decrypts the cluster secrets)"
fi
recipient="$(grep -o 'age1[0-9a-z]*' "$KEY_FILE" | head -1)"
sed -i.bak "s/age: .*/age: $recipient/" .sops.yaml && rm -f .sops.yaml.bak

webhook="$(rand)"
automation="$(rand)"
grafana_user="admin"
grafana_password="$(rand)"

secret() { # file namespace name then KEY=VALUE lines on stdin
  local file="$OUT/$1.enc.yaml"
  {
    printf 'apiVersion: v1\nkind: Secret\nmetadata:\n  name: %s\n  namespace: %s\ntype: Opaque\nstringData:\n' "$3" "$2"
    while IFS='=' read -r k v; do
      # YAML single quotes: only a quote needs escaping (doubled).
      [ -n "$k" ] && printf "  %s: '%s'\n" "$k" "${v//\'/\'\'}"
    done
  } | sops --encrypt --filename-override "$file" --input-type yaml --output-type yaml /dev/stdin >"$file.tmp"
  mv "$file.tmp" "$file"
  echo "wrote $file"
}

chaos_token="$(rand)"
secret faultline faultline faultline-secrets <<EOT
DB_PASSWORD=$(rand)
SESSION_SECRET=$(rand)$(rand)
ALERT_WEBHOOK_TOKEN=$webhook
AUTOMATION_TOKEN=$automation
GITHUB_OAUTH_CLIENT_ID=$(get GITHUB_OAUTH_CLIENT_ID)
GITHUB_OAUTH_CLIENT_SECRET=$(get GITHUB_OAUTH_CLIENT_SECRET)
GRAFANA_ADMIN_USER=$grafana_user
GRAFANA_ADMIN_PASSWORD=$grafana_password
GEMINI_API_KEY=$(get GEMINI_API_KEY)
GROQ_API_KEY=$(get GROQ_API_KEY)
OPENROUTER_API_KEY=$(get OPENROUTER_API_KEY)
DEMO_CHAOS_TOKEN=$chaos_token
DEMO_IP_SALT=$(rand)
EOT
secret target target target-secrets <<EOT
DB_PASSWORD=$(rand)
CHAOS_TOKEN=$chaos_token
GRAFANA_ADMIN_USER=$grafana_user
GRAFANA_ADMIN_PASSWORD=$grafana_password
EOT
secret observability observability observability-secrets <<EOT
GF_SECURITY_ADMIN_USER=$grafana_user
GF_SECURITY_ADMIN_PASSWORD=$grafana_password
faultline-webhook-token=$webhook
telegram-bot-token=$(get ALERTMANAGER_TELEGRAM_BOT_TOKEN)
telegram-chat-id=$(get ALERTMANAGER_TELEGRAM_CHAT_ID)
healthchecks-ping-url=$(get ALERTMANAGER_HEALTHCHECKS_PING_URL)
EOT
secret faultline-backup faultline faultline-backup-s3 <<EOT
AWS_ACCESS_KEY_ID=$(get BACKUP_S3_ACCESS_KEY_ID)
AWS_SECRET_ACCESS_KEY=$(get BACKUP_S3_SECRET_ACCESS_KEY)
EOT
secret chaos-lab chaos-lab chaos-lab-secrets <<EOT
CHAOS_TOKEN=$chaos_token
FAULTLINE_TOKEN=$automation
EOT
secret duckdns duckdns duckdns <<EOT
DUCKDNS_TOKEN=$(get DUCKDNS_TOKEN)
DUCKDNS_DOMAIN=$(get DUCKDNS_DOMAIN)
EOT

cat >"$OUT/secret-generator.yaml" <<'EOT'
apiVersion: viaduct.ai/v1
kind: ksops
metadata:
  name: cluster-secrets
  annotations:
    config.kubernetes.io/function: |
      exec:
        path: ksops
files:
  - faultline.enc.yaml
  - faultline-backup.enc.yaml
  - target.enc.yaml
  - observability.enc.yaml
  - chaos-lab.enc.yaml
  - duckdns.enc.yaml
EOT
cat >"$OUT/kustomization.yaml" <<'EOT'
apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization
generators:
  - secret-generator.yaml
EOT
echo "done. Grafana login: $grafana_user / (in the encrypted files: sops -d $OUT/observability.enc.yaml)"
