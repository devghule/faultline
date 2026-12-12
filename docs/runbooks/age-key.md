# Runbook: the SOPS age key

The age private key (`~/.config/sops/age/keys.txt`, created by `make-secrets.sh`) is the only
thing that decrypts `infra/secrets/*.enc.yaml`. The cluster holds a copy in the `sops-age`
Secret in the `argocd` namespace (bootstrap.sh) so KSOPS can decrypt.

## Keep two offline copies
1. A password manager entry (e.g. Bitwarden free) holding the whole `keys.txt` content.
2. A printed or USB copy kept somewhere physically separate.
Never commit it, never put it in `.env`, never paste it into chat or an AI tool.

## If the laptop copy is lost
Restore `keys.txt` from the password manager, then `sops -d infra/secrets/faultline.enc.yaml`
must work. If both offline copies are lost but the cluster still runs:
`kubectl -n argocd get secret sops-age -o jsonpath='{.data.keys\.txt}' | base64 -d`.

## If the key leaked (or everything is lost)
The encrypted files in Git are readable by whoever has the key, so every secret must change:
1. `ROTATE=1 bash scripts/cluster/make-secrets.sh .env`: new age key, all secrets regenerated
   and re-encrypted (it rewrites `.sops.yaml` with the new public key).
2. Replace the cluster copy: re-run the age step of `scripts/cluster/bootstrap.sh`.
3. Rotate the external credentials too (`rotate-secrets.md`: LLM keys, GitHub OAuth, Telegram,
   backup key), because the old values sit in Git history.
4. Commit, merge, and restart the workloads.
