# Architecture

Target system and telemetry design: [ADR 0006](adr/0006-target-system-and-telemetry.md).

> Living document. Update it when a milestone changes the shape of the system.

## Components

```mermaid
flowchart LR
  subgraph Target["target-system (watched)"]
    O[order-service · Go] -->|HTTP| P[payment-service · Go]
    O -->|HTTP| I[inventory-service · NestJS]
    O -->|publish| MQ[(RabbitMQ)]
    MQ --> N[notification-worker · Python]
    P --> PG[(Postgres)]
    I --> R[(Redis)]
  end

  Target -->|OTLP| C[OTel Collector]
  C --> PROM[(Prometheus)]
  C --> LOKI[(Loki)]
  C --> TEMPO[(Tempo)]
  PROM --> AM[Alertmanager]

  subgraph Faultline
    API[api · FastAPI] --> FDB[(Postgres + pgvector<br/>+ Procrastinate jobs)]
    FDB --> INV[investigator<br/>LangGraph + own LLM layer]
    INV -->|read-only queries| PROM
    INV -->|read-only queries| LOKI
    INV -->|read-only queries| TEMPO
    WEB[web · React] --> API
  end

  AM -->|signed webhook| API
  INV --> LLM[(Gemini / Groq / OpenRouter)]
  CHAOS[chaos-lab] -->|inject faults| Target
  CHAOS -->|ground truth| EVALS[evals]
  EVALS --> API
```

## Key properties
- **Failure isolation:** Faultline shares no infrastructure with the target system ([ADR 0002](adr/0002-postgres-backed-job-queue.md)).
- **Read-only investigator:** tools can query, never mutate.
- **Evidence or nothing:** hypotheses must reference stored evidence items.
- **Deterministic first:** grouping, timeline and dependency graph are plain code. The LLM only reasons over the compressed evidence.

## Incident lifecycle
`received → grouped → investigating → hypotheses_ready → acknowledged → resolved` (with `investigation_failed` on budget/provider exhaustion).

_Detailed in M2._
