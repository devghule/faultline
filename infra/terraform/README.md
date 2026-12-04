# infra/terraform

Oracle Cloud Always Free (ADR 0010).

- `state-bucket/`: one-time Object Storage bucket and S3-compatible key for remote state (local state).
- `oci/`: VCN, subnet, security list (80/443 public; 22 and 6443 only from your IP), one
  `VM.Standard.A1.Flex` (4 OCPU / 24 GB, Ubuntu 24.04 arm64) with cloud-init installing k3s.

Step by step: [docs/runbooks/deploy-oci.md](../../docs/runbooks/deploy-oci.md).
