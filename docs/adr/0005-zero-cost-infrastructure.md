# ADR 0005: Zero-cost infrastructure

- **Status:** accepted
- **Date:** 2026-11-30

## Context
The project must be built, deployed and operated for ₹0.

## Decision
- Local: docker compose; kind in CI for Helm chart tests.
- Cloud: **Oracle Cloud Always Free** Arm VM (4 OCPU / 24 GB) running **k3s**, provisioned with **Terraform**.
- Delivery: GitHub Actions (free for public repos) → GHCR images → Helm; **Argo CD** in M5.
- Ingress: Cloudflare Tunnel (no open ports).
- Environments: `development` and `production`.

## Consequences
- Single-node cluster: no real HA. Documented as a known limitation.
- Memory budget must be tracked (observability stack + target system + Faultline). VictoriaMetrics is the fallback if Prometheus is too heavy.
- Arm images required: build multi-arch (amd64 + arm64) in CI.
