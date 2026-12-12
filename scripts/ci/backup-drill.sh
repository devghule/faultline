#!/usr/bin/env bash
# Backup and restore drill (ADR 0017), run by k8s-deploy-test.sh after the charts are up:
# a backup Job from the CronJob uploads a pg_dump to the S3 stand-in, then db-restore.sh restores
# it into a scratch database. Non-blocking in CI for now: the S3 stand-in is unreliable there
# (https://github.com/devghule/faultline/issues/126).
set -euo pipefail
if ! kubectl -n faultline wait --for=condition=ready pod/s3 --timeout=180s; then
  kubectl -n faultline logs pod/s3 --tail=60 || true; exit 1
fi
# Wait until the S3 stand-in answers and the bucket exists (a few seconds after the pod starts).
kubectl -n faultline run s3-check --rm -i --restart=Never --image=amazon/aws-cli:2.27.0 \
  --env=AWS_ACCESS_KEY_ID=test --env=AWS_SECRET_ACCESS_KEY=test --env=AWS_DEFAULT_REGION=us-east-1 \
  --command -- sh -c 'for i in $(seq 1 30); do
    aws --endpoint-url http://s3:8333 s3 ls s3://faultline-db-backups && exit 0; sleep 4; done; exit 1'
kubectl -n faultline create job backup-now --from=cronjob/faultline-db-backup
if ! kubectl -n faultline wait --for=condition=complete job/backup-now --timeout=300s; then
  echo "--- S3 stand-in log"; kubectl -n faultline logs pod/s3 --tail=80 || true
  exit 1
fi
bash scripts/cluster/db-restore.sh | tee /tmp/restore.txt
grep -q '^alembic|' /tmp/restore.txt && echo "restore drill: dump restored into a scratch database"
