# Runbooks

One runbook per component: how to start, check health, debug and recover. Added as each component ships (M1+).

- [deploy-oci.md](deploy-oci.md): deploy to Oracle Cloud
- [faultline-alerting.md](faultline-alerting.md): alerts about Faultline itself (Telegram, healthchecks.io)
- [restore.md](restore.md): restore the database from backup (RPO 24 h, RTO 1 h)
- [rotate-secrets.md](rotate-secrets.md): rotate every secret, and in which order
- [rollback.md](rollback.md): roll back a deploy or a canary
- [age-key.md](age-key.md): back up and recover the SOPS age key
