# I built an AI on-call copilot that has to prove itself against injected faults

_Draft. Fill the pending numbers before publishing (#100)._

Most "AI for incidents" demos show a chatbot summarising logs. I wanted to know something harder:
**if I break a real system on purpose, does the AI name the right cause, and can it show me why?**

That became Faultline. When alerts fire, it groups them into one incident, collects the metric
windows, error traces, logs and deploys around it, and ranks root-cause hypotheses. Each one cites
evidence you can click. If a hypothesis cites something that doesn't exist, it is dropped.

## Measuring it

A Chaos Lab injects 13 faults into a small shop (orders, payments, inventory, notifications) under
constant load: slow queries, bad deploys, cache outages, packet loss, killed pods. Because I know
the answer, I can score the AI: top-1 and top-3 accuracy, time to first hypothesis, and citation
validity. A rule-based baseline sets the bar, and CI refuses changes that fall below it.

Results: AI top-3 **pending**, baseline 100% on the first 7 goldens, citations 100% valid by construction.

## Keeping it safe

- It is read-only. There is no code path that restarts or rolls back anything.
- Telemetry is treated as untrusted input; it never enters the instruction part of a prompt.
- Token budgets per run and per day, with Gemini → Groq → OpenRouter fallback.

## Running it for ₹0

One Oracle Cloud Always Free ARM node runs everything: k3s, Prometheus, Loki, Tempo, Grafana, the
target system and Faultline. Argo CD deploys from Git, Argo Rollouts canaries each release,
and secrets are encrypted with SOPS. The `/costs` page shows live usage against the free limits.

## Try it

Open the live demo, press **Break it**, pick a fault, and watch an incident appear about two
minutes later. Faultline isn't told what you picked.

Code: https://github.com/devghule/faultline
