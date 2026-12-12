# Runbook: alerts about Faultline itself

Faultline's own alerts (`component="faultline"`, rules in
`observability/prometheus/rules/faultline.yml`) go to **Telegram**, never to Faultline's webhook.
The always-firing **Watchdog** alert pings **healthchecks.io** every minute; if the pings stop,
healthchecks.io emails you. Both are free.

## One-time setup

1. **Telegram bot:** message `@BotFather`, run `/newbot`, and keep the token. Send your new bot
   any message, then open `https://api.telegram.org/bot<TOKEN>/getUpdates` and read
   `message.chat.id`.
2. **healthchecks.io:** create a free account and a check with period 1 minute and grace
   5 minutes. Copy its ping URL.
3. **Local (compose):** set `ALERTMANAGER_TELEGRAM_BOT_TOKEN`, `ALERTMANAGER_TELEGRAM_CHAT_ID` and
   `ALERTMANAGER_HEALTHCHECKS_PING_URL` in `.env`, then run `task obs:up`.
4. **Cluster:** add `telegram-bot-token`, `telegram-chat-id` and `healthchecks-ping-url` to
   `observability-secrets` (SOPS, `infra/secrets/`). Alertmanager mounts every key as a file.

## Check it works

- Telegram: `docker compose -f infra/docker/compose.yaml stop faultline-worker`. Within about
  3 minutes `FaultlineWorkerDown` should reach Telegram. Then start the worker again.
- healthchecks.io: the check turns green a minute after Alertmanager starts. Stopping
  Alertmanager makes it go late, then down, and an email follows.

## Alerts and first moves

| Alert | First move |
|---|---|
| FaultlineWorkerDown | Worker logs; `kubectl -n faultline rollout restart deploy/faultline-worker` |
| FaultlineMetricsMissing | Is the API up? `/healthz`; Prometheus target page |
| FaultlineQueueBacklog | Worker alive? Long investigations hogging slots? (`/metrics` per queue) |
| FaultlineInvestigationStuck | The sweeper fails it after 15 min; check the worker logs for the run id |
| FaultlineWebhookFailing | Token mismatch between Alertmanager and the API (`ALERT_WEBHOOK_TOKEN`)? |
| FaultlineDatabaseFilling | Retention ran? (worker logs `retention:`). Grow `storage.db` |
| FaultlineLLMBudgetNearlySpent | Expected on busy days; investigations degrade at 100% |
