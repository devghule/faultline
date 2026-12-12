# packages

Shared TypeScript packages.

- `service-kit`: the common bootstrap, telemetry and `/chaos/faults` hooks used by every NestJS
  target service (ADR 0006).

Faultline's API contract is its OpenAPI schema (served by the API at `/openapi.json`); there is no
separate contracts package.
