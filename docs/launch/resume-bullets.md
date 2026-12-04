_Pick 3–4. Replace [pending] at launch._

- Built **Faultline**, an AI incident-triage copilot (Python, FastAPI, LangGraph, Postgres/pgvector) that groups alerts, gathers OpenTelemetry evidence and ranks root causes with **100% verifiable citations**.
- Designed a **Chaos Lab** injecting 13 fault types into a 4-service system under load; AI reaches **[pending]% top-3 accuracy**, gated in CI against a rule-based baseline.
- Wrote a provider layer over Gemini, Groq and OpenRouter with per-run and daily token budgets, fallback, caching, tracing and record/replay evals; telemetry kept out of prompt instructions.
- Deployed on **Oracle Cloud Always Free** with Terraform, k3s, Helm, Argo CD app-of-apps, Argo Rollouts canaries and SOPS secrets at **₹0/month**.
- Load-tested the alert pipeline: **500-alert storm** with half resends, 0 failures, p95 176 ms, exact dedupe.
- Shipped a public, rate-limited **"Break it"** demo (one fault at a time, salted-hash IP limits, guest read-only).
