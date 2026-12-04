_Draft for launch (#100). Replace the pending numbers and add the video._

I spent the last weeks building Faultline: an AI copilot for on-call engineers.

When alerts fire, it groups them into one incident, collects the metrics, logs, traces and deploys,
and ranks likely root causes. Every claim links to the evidence behind it, and it never touches
production.

The part I care most about: it's measured. A Chaos Lab breaks a real multi-service system on
purpose (13 fault types), so every incident has a known answer. The AI scores [pending]% top-3,
and CI blocks any change that makes it worse than a rule-based baseline.

It runs on Oracle Cloud's free tier (k3s, Argo CD, canary releases) for ₹0 a month.

You can break it yourself: [link] → "Break it" → pick a fault → watch it get diagnosed.

Python · FastAPI · LangGraph · Postgres/pgvector · OpenTelemetry · Kubernetes · React

#SRE #AI #Observability #Kubernetes #OpenSource
