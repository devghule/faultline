# apps/api

Faultline HTTP API (Python, FastAPI). Receives signed alert webhooks, stores incidents, serves the UI.

```bash
task api:dev      # http://localhost:8000/healthz, docs at /docs
task py:check     # ruff, mypy strict, pytest (same as CI)
```
