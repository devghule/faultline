# Deploy to Oracle Cloud (M5, ADR 0010)

One-time setup, about 45 minutes. Everything after this is GitOps: merge to `main`, CI
builds images and updates the `deploy` branch, Argo CD rolls it out.

Tools on your laptop: `terraform`, `sops`, `age`, `ssh`, `openssl` (Windows: install with
`winget install Hashicorp.Terraform Mozilla.SOPS FiloSottile.age` and run the scripts in
Git Bash).

## 1. Accounts (issue #84)

- Oracle Cloud Always Free: choose a home region near you (e.g. `ap-mumbai-1`).
- DuckDNS: sign in with GitHub, create a subdomain (e.g. `faultline-dev`), copy the token.

## 2. Oracle API key

In the OCI console: Profile → My profile → API keys → Add API key → Generate. Save the
private key as `~/.oci/oci_api_key.pem`. The console shows a config snippet with your
tenancy OCID, user OCID, fingerprint and region: keep it for the next step.

## 3. State bucket (once)

```bash
cd infra/terraform/state-bucket
cp terraform.tfvars.example terraform.tfvars   # fill in from step 2 (never committed)
terraform init && terraform apply
terraform output -raw backend_hcl > ../oci/backend.hcl   # git-ignored
```

## 4. The node

```bash
cd ../oci
cp terraform.tfvars.example terraform.tfvars   # add your SSH public key and your IP/32
terraform init -backend-config=backend.hcl
terraform apply                                 # prints public_ip
```

If OCI says it is out of A1 capacity, retry later or pick another availability domain.

In DuckDNS, point your subdomain at `public_ip`.

## 5. Names and secrets

Set your DuckDNS name in `infra/argocd/values/faultline.yaml` and
`infra/argocd/values/observability.yaml` (`publicUrl`, `grafanaPublicUrl`, `ingress.host`).
In GitHub → Settings → Developer settings → your OAuth app, add the callback
`https://<your-name>.duckdns.org/auth/github/callback`.

Add `DUCKDNS_TOKEN` and `DUCKDNS_DOMAIN` (the subdomain only, e.g. `faultline-dev`) to `.env`, then:

```bash
bash scripts/cluster/make-secrets.sh .env       # creates your age key and the encrypted secrets
git checkout -b chore/cluster-secrets && git add infra/secrets .sops.yaml infra/argocd/values
git commit -m "chore(deploy): cluster secrets and hostnames" && git push   # open a PR, merge
```

Back up `~/.config/sops/age/keys.txt`: it is the only key that decrypts the secrets.

## 6. Bootstrap

```bash
bash scripts/cluster/bootstrap.sh <public_ip>
export KUBECONFIG=~/.kube/faultline-oci.yaml
kubectl -n argocd get applications              # all Synced / Healthy within ~10 minutes
```

Open `https://<your-name>.duckdns.org` and sign in with GitHub.

## Day 2

- **Deploy:** merge to `main`. Watch with `kubectl argo rollouts get rollout payment-service -n target -w`.
- **See a canary roll back:** in `infra/argocd/values/target-system.yaml` set
  `versions.payment-service: 1.1.0` and `defectRates.payment-service: "0.4"`, merge, and watch
  the analysis fail and the rollout abort; Faultline opens an incident citing the deploy.
- **Chaos Lab on the cluster:** set `suspend: false` in `infra/argocd/values/chaos-lab.yaml`
  for nightly captures with Chaos Mesh faults (pod kill, network delay, CPU stress). Results
  land on the `chaos-lab-out` volume: `kubectl -n chaos-lab cp <pod>:/out ./captures`.
- **Rotate a secret:** `sops infra/secrets/faultline.enc.yaml`, commit, merge.
- **Cost:** ₹0. Stay within 4 OCPU / 24 GB / 200 GB; `terraform destroy` removes everything.
