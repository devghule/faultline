# Runbook: restore Faultline's database

Targets (ADR 0017): **RPO 24 h** (nightly dump at 02:00 IST), **RTO 1 h** (from deciding to
restore to Faultline serving again). Dumps live in OCI Object Storage, bucket
`faultline-db-backups`, prefix `faultline/`, kept 14 days.

## 0. Is a restore the right fix?
Restore only when data is lost or corrupted (volume gone, bad migration, accidental delete). A
crashing pod or an unreachable database is not data loss: check `kubectl -n faultline get pods`
and the `FaultlineWorkerDown` / `FaultlineMetricsMissing` alerts first.

## 1. Check the backups exist
```bash
kubectl -n faultline get cronjob faultline-db-backup          # LAST SCHEDULE within 24 h
kubectl -n faultline get jobs -l job-name                      # recent backups Complete
```

## 2. Rehearse into a scratch database (safe, any time)
```bash
bash scripts/cluster/db-restore.sh                             # newest dump -> faultline_restore_check
bash scripts/cluster/db-restore.sh faultline-20261212T203000Z.dump   # a specific one
```
The script ends with row counts and the Alembic version. Compare them with what you expect.
Do this monthly: a backup that has never been restored is not a backup. CI runs the same drill
on k3d with MinIO.

## 3. Restore over the live database
1. Stop writers so nothing changes underneath:
   `kubectl -n faultline scale deploy/faultline-api deploy/faultline-worker --replicas=0`.
   If Argo CD self-heals the replicas back, pause it first:
   `kubectl -n argocd patch application faultline --type merge -p '{"spec":{"syncPolicy":null}}'`.
2. Restore: `CONFIRM=yes bash scripts/cluster/db-restore.sh "" faultline`.
3. Re-enable Argo CD auto-sync (re-apply `infra/argocd/apps/faultline.yaml`).
4. If the dump came from an older release, bring its schema forward: delete the finished
   migrate Job (`kubectl -n faultline delete job -l job-name --field-selector status.successful=1`
   or by name, `faultline-migrate-<tag>`); Argo CD recreates it and it runs `alembic upgrade head`.
   The API and worker wait for migrations before starting.
5. Check the replicas return, `/readyz` answers, and incidents show in the UI.

## 4. After
- Everything after the dump's timestamp is gone. Open alerts re-arrive from Alertmanager on its
  next repeat (within 1 h) and are re-grouped.
- Write a short postmortem in `docs/postmortems/`.
