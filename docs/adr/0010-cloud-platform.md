# ADR 0010: Cloud platform (M5)

- **Status:** accepted
- **Date:** 2026-12-04

## Context

Everything runs on docker compose today. M5 moves Faultline, the target system, the
observability stack and the Chaos Lab to a real Kubernetes cluster with GitOps, at ₹0.

## Decision

**Compute.** Oracle Cloud Always Free: one `VM.Standard.A1.Flex` (4 OCPU, 24 GB, arm64,
Ubuntu) running single-node **k3s**. Namespaces: `faultline`, `target`, `observability`,
`chaos-mesh`, `argocd`. Terraform (`infra/terraform/oci`) creates the VCN, subnet,
security list (22 from the owner's IP, 80/443 public, 6443 from the owner's IP), the
instance and a cloud-init that installs k3s. State lives in an Always Free Object Storage
bucket through the S3-compatible backend.

**Images.** CI builds multi-arch (amd64 + arm64) images with Buildx and pushes them to
GHCR on every merge to `main`, tagged with the commit SHA. The web UI gets its own image
(static build behind nginx).

**Packaging.** Helm charts in `infra/helm`: `faultline` (api, worker, migrate job, web,
Postgres with pgvector) and `target-system` (the five services, their Postgres, Redis,
RabbitMQ, Toxiproxy, k6). Observability uses upstream charts (Prometheus with
Alertmanager, Loki, Tempo, Grafana, OpenTelemetry Collector) with our existing rules,
dashboards and collector config as values. CI installs the charts on a **k3d** cluster
and runs a smoke test, so charts are proven without the cloud.

**Delivery.** **Argo CD**, app of apps in `infra/argocd`. CI bumps image tags in Git;
Argo CD syncs. Target-system services use **Argo Rollouts** canaries (20% → 50% → 100%)
with a Prometheus analysis on error rate, so a bad deploy rolls back by itself and still
leaves a deploy annotation and alerts behind for Faultline to explain.

**Secrets.** **SOPS + age**: encrypted manifests in `infra/secrets`, decrypted inside the
cluster by Argo CD through KSOPS. The age private key exists only on the cluster (and the
owner's machine), never in Git or CI logs.

**Ingress.** Traefik (bundled with k3s) and cert-manager with Let's Encrypt HTTP-01 for a
free DuckDNS subdomain. Only Faultline's UI/API and Grafana are exposed; chaos endpoints
and Toxiproxy are cluster-internal.

**Chaos on Kubernetes.** **Chaos Mesh** adds pod kill, network delay/partition and CPU /
memory stress. The Chaos Lab gets a Kubernetes backend that creates Chaos Mesh resources
and talks to services through the cluster; nightly GitHub Actions captures continue.

## Consequences

- Real deployment waits on the owner's Oracle Cloud and DuckDNS accounts (issue #84);
  everything else is built and tested on k3d in CI.
- arm64 builds run under QEMU in CI and are slower.
- A single node means a node failure takes everything down; acceptable for a demo.
