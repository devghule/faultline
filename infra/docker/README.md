# infra/docker

Local development stack (docker compose).

| Service | Port | Notes |
|---|---|---|
| `faultline-db` | 5432 | Postgres 17 + pgvector + pg_trgm, data in volume `faultline-db-data` |
| `faultline-api` | 8000 | Built from `apps/api/Dockerfile` (multi-stage, non-root, healthcheck) |

```bash
task up / task down / task reset / task ps / task logs / task db:shell
```

Ports and credentials come from `.env` (see `.env.example`). The target system and the
observability stack get their own compose files in M1, so Faultline never shares
infrastructure with what it watches (ADR 0002).

CI runs this stack on every PR (`stack-smoke` job): build, start, health check, extensions, non-root user.
