# Runbook: rotate secrets

All cluster secrets are SOPS-encrypted files in `infra/secrets/*.enc.yaml` (ADR 0010), decrypted
in the cluster by KSOPS with the age key. Edit with `sops infra/secrets/<file>.enc.yaml`, commit
on a branch, merge; Argo CD applies it. Pods read secrets at start, so restart what uses them.

Rotate immediately if a value leaked (pushed to Git, pasted in chat or logs); otherwise yearly.

| Secret | File : key | Also update | Restart |
|---|---|---|---|
| Webhook token | `observability` : `faultline-webhook-token` **and** `faultline` : `ALERT_WEBHOOK_TOKEN` | both in the same commit, or alerts are rejected (`FaultlineWebhookFailing`) | alertmanager, faultline-api |
| Session secret | `faultline` : `SESSION_SECRET` | everyone is signed out (ADR 0014) | faultline-api |
| Automation token | `faultline` : `AUTOMATION_TOKEN` **and** `chaos-lab` : `FAULTLINE_TOKEN` | at least 32 characters | faultline-api |
| Chaos token | `target` : `CHAOS_TOKEN`, `faultline` : `DEMO_CHAOS_TOKEN`, `chaos-lab` : `CHAOS_TOKEN` | all three together | target services, faultline-api |
| LLM keys | `faultline` : `GEMINI_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY` | revoke the old key at the provider after the rollout | faultline-worker |
| GitHub OAuth | `faultline` : `GITHUB_OAUTH_CLIENT_SECRET` | generate in the GitHub OAuth app, then revoke the old one | faultline-api |
| Grafana token | `faultline` : `GRAFANA_API_TOKEN` | `scripts/cluster/grafana-viewer-token.sh`, then delete the old token in Grafana | faultline-api, worker |
| Telegram / healthchecks | `observability` : `telegram-*`, `healthchecks-ping-url` | regenerate in @BotFather / healthchecks.io | alertmanager |
| Backup key | `faultline-backup` : `AWS_*` | new OCI customer secret key (`terraform apply` in `state-bucket`), delete the old | none (CronJob) |
| DB password | `faultline` : `DB_PASSWORD` | also `ALTER USER faultline PASSWORD ...` in Postgres first | api, worker, db |

Restart: `kubectl -n <ns> rollout restart deploy/<name>`.

Check afterwards: `task`-less smoke: `/readyz` is 200, a test alert creates an incident, the
Telegram test in `faultline-alerting.md` arrives.

The age key itself: see `age-key.md`.
