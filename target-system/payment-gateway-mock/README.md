# payment-gateway-mock (NestJS)

Stand-in for a third-party payment API. Port 8085.

- `POST /charge { reference, amountCents, currency? }` → `{ status: approved | declined, gatewayRef }`. Idempotent per `reference` (201 new, 200 replay).
- Behaviour: `GATEWAY_LATENCY_MS` (default 80) + up to `GATEWAY_JITTER_MS` (40) per call; `GATEWAY_DECLINE_RATE` (0.03) of charges are declined.
- **Sends no telemetry** (`OTEL_SDK_DISABLED=true`). A real vendor is a black box: Faultline must diagnose gateway problems only from payment-service's client spans and metrics, exactly as an on-call engineer would.
