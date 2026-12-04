#!/usr/bin/env bash
# One-time cluster bootstrap after `terraform apply` (ADR 0010):
#   bash scripts/cluster/bootstrap.sh <node-public-ip>
# Waits for k3s, installs Argo CD (with KSOPS), gives it the age key, applies the root app,
# and saves a kubeconfig to ~/.kube/faultline-oci.yaml. From then on, Git drives the cluster.
# Needs locally: ssh, and the age key from make-secrets.sh.
set -euo pipefail
cd "$(dirname "$0")/../.."

IP="${1:?usage: bootstrap.sh <node-public-ip>}"
KEY_FILE="${SOPS_AGE_KEY_FILE:-$HOME/.config/sops/age/keys.txt}"
ARGOCD_CHART_VERSION="8.0.0"
SSH=(ssh -o StrictHostKeyChecking=accept-new "ubuntu@$IP")

[ -f "$KEY_FILE" ] || { echo "no age key at $KEY_FILE: run scripts/cluster/make-secrets.sh first" >&2; exit 1; }
grep -q AGE_PUBLIC_KEY_NOT_SET .sops.yaml && { echo "secrets not generated yet (make-secrets.sh)" >&2; exit 1; }

echo "--- waiting for cloud-init and k3s"
"${SSH[@]}" 'cloud-init status --wait >/dev/null; until sudo k3s kubectl get nodes 2>/dev/null | grep -q " Ready"; do sleep 5; done'

echo "--- helm on the node"
"${SSH[@]}" 'command -v helm >/dev/null || curl -fsSL https://raw.githubusercontent.com/helm/helm/main/scripts/get-helm-3 | bash'

echo "--- age key for KSOPS (sent over ssh, never stored in Git)"
"${SSH[@]}" 'export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
  sudo -E k3s kubectl create namespace argocd --dry-run=client -o yaml | sudo -E k3s kubectl apply -f -
  sudo -E k3s kubectl -n argocd create secret generic sops-age --from-file=keys.txt=/dev/stdin \
    --dry-run=client -o yaml | sudo -E k3s kubectl apply -f -' <"$KEY_FILE"

echo "--- Argo CD $ARGOCD_CHART_VERSION"
"${SSH[@]}" "export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
  sudo -E helm repo add argo https://argoproj.github.io/argo-helm >/dev/null
  sudo -E helm upgrade --install argocd argo/argo-cd --version $ARGOCD_CHART_VERSION -n argocd -f - --wait" \
  <infra/argocd/argocd-values.yaml

echo "--- root app (everything else comes from Git)"
"${SSH[@]}" 'sudo k3s kubectl apply -f -' <infra/argocd/root.yaml

echo "--- kubeconfig"
mkdir -p "$HOME/.kube"
"${SSH[@]}" 'sudo cat /etc/rancher/k3s/k3s.yaml' | sed "s/127.0.0.1/$IP/" >"$HOME/.kube/faultline-oci.yaml"
chmod 600 "$HOME/.kube/faultline-oci.yaml"
echo "export KUBECONFIG=$HOME/.kube/faultline-oci.yaml"
echo "Argo CD admin password: ssh ubuntu@$IP 'sudo k3s kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath={.data.password} | base64 -d'"
