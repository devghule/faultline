#!/usr/bin/env bash
# Restores a Faultline database dump from backup storage (ADR 0017; runbook: docs/runbooks/restore.md).
#   bash scripts/cluster/db-restore.sh [dump-name] [target-db]
# dump-name: an object under s3://<bucket>/faultline/ (default: the newest).
# target-db: database to restore into (default: faultline_restore_check, a scratch copy that is
# dropped and recreated). Restoring into "faultline" itself needs CONFIRM=yes and stopped
# API/worker pods. Ends by printing table row counts. Reads the bucket settings from the
# faultline-db-backup CronJob, so it uses exactly what the backups use.
set -euo pipefail
NS="${NS:-faultline}"
DUMP="${1:-}"
TARGET_DB="${2:-faultline_restore_check}"

if [ "$TARGET_DB" = faultline ] && [ "${CONFIRM:-}" != yes ]; then
  echo "restoring over the live database: scale faultline-api and faultline-worker to 0, then rerun with CONFIRM=yes" >&2
  exit 1
fi

cj() { kubectl -n "$NS" get cronjob faultline-db-backup -o jsonpath="$1"; }
upload='{.spec.jobTemplate.spec.template.spec.containers[0]}'
endpoint="$(cj "$upload.env[?(@.name=='S3_ENDPOINT')].value")"
bucket="$(cj "$upload.env[?(@.name=='BUCKET')].value")"
region="$(cj "$upload.env[?(@.name=='AWS_DEFAULT_REGION')].value")"
s3secret="$(cj "$upload.envFrom[0].secretRef.name")"
aws_image="$(cj "$upload.image")"
pg_image="$(cj '{.spec.jobTemplate.spec.template.spec.initContainers[0].image}')"
name="faultline-restore-$(date +%s)"

kubectl -n "$NS" apply -f - <<YAML
apiVersion: batch/v1
kind: Job
metadata:
  name: $name
spec:
  backoffLimit: 0
  ttlSecondsAfterFinished: 3600
  template:
    spec:
      restartPolicy: Never
      volumes: [{ name: dump, emptyDir: {} }]
      initContainers:
        - name: download
          image: $aws_image
          command:
            - sh
            - -c
            - |
              set -eu
              s3="aws s3 --endpoint-url $endpoint"
              name="$DUMP"
              [ -n "\$name" ] || name=\$(\$s3 ls "s3://$bucket/faultline/" | awk '{print \$4}' | sort | tail -1)
              [ -n "\$name" ] || { echo "no backups found" >&2; exit 1; }
              echo "restoring \$name"
              \$s3 cp "s3://$bucket/faultline/\$name" /dump/restore.dump
          env:
            - { name: AWS_DEFAULT_REGION, value: "$region" }
            - { name: AWS_REQUEST_CHECKSUM_CALCULATION, value: when_required }
            - { name: AWS_RESPONSE_CHECKSUM_VALIDATION, value: when_required }
          envFrom: [{ secretRef: { name: $s3secret } }]
          volumeMounts: [{ name: dump, mountPath: /dump }]
      containers:
        - name: restore
          image: $pg_image
          command:
            - sh
            - -c
            - |
              set -eu
              export PGHOST=faultline-db PGUSER=faultline PGPASSWORD="\$DB_PASSWORD"
              if [ "$TARGET_DB" != faultline ]; then
                psql -d faultline -c 'DROP DATABASE IF EXISTS "$TARGET_DB"' -c 'CREATE DATABASE "$TARGET_DB"'
              fi
              pg_restore -d "$TARGET_DB" --clean --if-exists --no-owner /dump/restore.dump
              psql -d "$TARGET_DB" -At -c "SELECT 'incidents', count(*)::text FROM incidents UNION ALL SELECT 'evidence', count(*)::text FROM evidence UNION ALL SELECT 'investigations', count(*)::text FROM investigations UNION ALL SELECT 'alembic', version_num FROM alembic_version"
          env:
            - name: DB_PASSWORD
              valueFrom: { secretKeyRef: { name: faultline-secrets, key: DB_PASSWORD } }
          volumeMounts: [{ name: dump, mountPath: /dump }]
YAML
kubectl -n "$NS" wait --for=condition=complete "job/$name" --timeout=600s || {
  kubectl -n "$NS" logs "job/$name" --all-containers >&2; exit 1; }
kubectl -n "$NS" logs "job/$name" -c restore
