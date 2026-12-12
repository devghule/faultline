# Runbook: roll back a deploy

Deploys are GitOps (ADR 0010): merging to `main` builds images, and the `deploy` branch gets
the new `image.tag` and `image.digests`. Argo CD syncs it. Target services roll out as canaries
(Argo Rollouts); Faultline itself rolls out as plain Deployments.

## A canary of a target service looks bad
Rollouts aborts by itself when the analysis fails (error ratio above `maxErrorRatio`). To stop
it by hand: `kubectl argo rollouts abort <service> -n target`, then
`kubectl argo rollouts undo <service> -n target`.

## Faultline (or anything) regressed after a merge
Preferred: **revert the commit on `main`** (`git revert <sha>`, PR, merge). CI rebuilds, the
`deploy` branch gets the old code at a new tag, and history stays honest.

Faster, while the revert goes through CI:
```bash
git fetch origin deploy && git log --oneline origin/deploy -5      # find the last good commit
git push origin <good-sha>:deploy --force-with-lease               # point deploy back at it
```
Argo CD syncs within about 3 minutes (`kubectl -n argocd get applications`). The next merge to
`main` moves `deploy` forward again, so the revert on `main` is still needed.

## Migrations
Migrations are expand-only (CONTRIBUTING.md), so old code runs on the new schema: rolling back
the code does **not** need a schema rollback. Never run `alembic downgrade` on production data
unless the migration's downgrade has been rehearsed on a restored copy (`restore.md`, step 2).

## Check
`/readyz` is 200, `FaultlineWorkerDown` is not firing, and a new incident gets an investigation.
