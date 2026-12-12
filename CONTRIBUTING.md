# Contributing

## Workflow
1. Every change starts from an **issue** assigned to a **milestone**.
2. Branch from `main`: `feat/<issue>-short-name`, `fix/<issue>-...`, `chore/...`, `docs/...`.
3. Open a PR using the template. CI must pass. Squash-merge.
4. `main` is protected: no direct pushes.

## Commit messages: Conventional Commits
```
feat(investigator): add evidence-citation guardrail
fix(api): make alert ingestion idempotent on fingerprint
chore(ci): cache uv dependencies
docs(adr): 0006 alert grouping window
```
Types: `feat`, `fix`, `perf`, `refactor`, `test`, `docs`, `chore`, `ci`, `build`.
Scopes: `api`, `investigator`, `web`, `target`, `chaos`, `evals`, `obs`, `infra`, `ci`, `adr`.

release-please builds the changelog and versions from these messages.

## Architecture decisions
Any decision that is hard to reverse gets an ADR in `docs/adr/` (copy `0000-template.md`).

## Database migrations
Old and new code run side by side during a rollout, so every migration is backward-compatible:
**expand, migrate, contract**, in separate releases. Add a nullable or defaulted column, backfill,
switch the code, and only drop or rename the old column in a later release. Never rename in one
step. Every migration has a working `downgrade()`; `test_migrations.py` runs upgrade, downgrade to
0001 and upgrade again in CI.

## Definition of done
- Tests for the change (unit, plus integration if it touches I/O)
- Telemetry for new code paths: target services via OTel (service-kit); Faultline via a log line,
  a `/metrics` gauge or a span for each new failure mode
- Docs/runbook updated if behaviour changed
- No secrets, no new `TODO` without an issue link
