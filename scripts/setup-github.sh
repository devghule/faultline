#!/usr/bin/env bash
# One-time GitHub setup for devghule/faultline.
# Requires: gh CLI logged in as the repo owner (gh auth login), and main already pushed.
# Safe to re-run: existing labels/milestones/issues are skipped or updated.
set -uo pipefail
skip() { echo "  ! skipped: $1 (not permitted for this token; re-run locally with your own gh login)"; }

REPO="${REPO:-devghule/faultline}"
OWNER="${REPO%%/*}"
echo "==> Configuring $REPO"

# ---------------------------------------------------------------- repo settings
gh api -X PATCH "repos/$REPO" \
  -f description="AI incident-triage copilot: ranks root causes with evidence, evaluated against injected faults." \
  -F has_wiki=false -F has_discussions=false -F has_projects=true \
  -F allow_squash_merge=true -F allow_merge_commit=false -F allow_rebase_merge=false \
  -F delete_branch_on_merge=true -F allow_auto_merge=true \
  -f squash_merge_commit_title=PR_TITLE >/dev/null 2>&1 && echo "  ✓ repo settings" || skip "repo settings"
gh api -X PUT "repos/$REPO/topics" \
  -f "names[]=sre" -f "names[]=observability" -f "names[]=llm" -f "names[]=ai-agents" \
  -f "names[]=opentelemetry" -f "names[]=incident-response" -f "names[]=chaos-engineering" \
  -f "names[]=fastapi" -f "names[]=kubernetes" >/dev/null 2>&1 && echo "  ✓ topics" || skip "topics"

gh api -X PUT "repos/$REPO/actions/permissions/workflow" \
  -f default_workflow_permissions=read -F can_approve_pull_request_reviews=true >/dev/null 2>&1 \
  && echo "  ✓ Actions may open PRs (needed by release-please)" || skip "Actions PR permission (release-please)"

# ---------------------------------------------------------------- security
gh api -X PUT "repos/$REPO/vulnerability-alerts" >/dev/null 2>&1 && echo "  ✓ Dependabot alerts" || skip "Dependabot alerts"
gh api -X PUT "repos/$REPO/automated-security-fixes" >/dev/null 2>&1 && echo "  ✓ Dependabot security updates" || skip "Dependabot security updates"
gh api -X PUT "repos/$REPO/private-vulnerability-reporting" >/dev/null 2>&1 && echo "  ✓ private vulnerability reporting" || skip "private vulnerability reporting"
gh api -X PATCH "repos/$REPO" --input - >/dev/null 2>&1 <<'JSON' && echo "  ✓ secret scanning + push protection" || skip "secret scanning + push protection"
{"security_and_analysis":{"secret_scanning":{"status":"enabled"},"secret_scanning_push_protection":{"status":"enabled"}}}
JSON

# ---------------------------------------------------------------- labels
label() { gh label create "$1" --repo "$REPO" --color "$2" --description "$3" --force >/dev/null; }
label "type:feature"  "1d76db" "New capability"
label "type:bug"      "d73a4a" "Something is broken"
label "type:chore"    "cfd3d7" "Maintenance / tooling"
label "type:docs"     "0075ca" "Documentation"
label "type:refactor" "c5def5" "Restructure without behaviour change"
label "type:test"     "bfd4f2" "Tests"
label "type:adr"      "5319e7" "Architecture decision"
for a in api investigator web target-system chaos-lab evals observability infra ci; do
  label "area:$a" "fbca04" "Area: $a"
done
label "priority:high"   "b60205" "Do first"
label "priority:medium" "d93f0b" "Normal"
label "priority:low"    "0e8a16" "When time allows"
label "status:blocked"  "000000" "Waiting on something"
# remove GitHub defaults we don't use
for d in bug documentation duplicate enhancement "good first issue" "help wanted" invalid question wontfix; do
  gh label delete "$d" --repo "$REPO" --yes >/dev/null 2>&1 || true
done
echo "  ✓ labels"

# ---------------------------------------------------------------- milestones
existing_ms="$(gh api "repos/$REPO/milestones?state=all&per_page=100" --jq '.[].title')"
milestone() {
  if grep -qxF "$1" <<<"$existing_ms"; then echo "  · milestone exists: $1"; return; fi
  gh api "repos/$REPO/milestones" -f title="$1" -f description="$2" -f due_on="$3" >/dev/null && echo "  ✓ milestone: $1" || skip "milestone: $1"
}
milestone "M0 Foundation" \
  "Repo, CI, templates, labels, board; task up starts an empty local stack; ADRs 0001-0005." "2026-12-07T23:59:59Z"
milestone "M1 Target system + telemetry" \
  "4 services over HTTP + RabbitMQ; OTel metrics/logs/traces in Grafana; baseline alert rules." "2026-12-28T23:59:59Z"
milestone "M2 Faultline core" \
  "Signed alert webhook, idempotent ingestion, grouping, timeline + dependency graph, UI (no AI)." "2027-01-18T23:59:59Z"
milestone "M3 AI investigator" \
  "Read-only tools, LangGraph workflow, own provider layer (budgets/fallback/cache/tracing), evidence guardrails, injection defense." "2027-02-15T23:59:59Z"
milestone "M4 Chaos Lab + evals" \
  "10 fault types, 100+ benchmark incidents, statistical baseline, record/replay, evals gate CI." "2027-03-15T23:59:59Z"
milestone "M5 Cloud" \
  "Terraform on OCI Always Free, k3s + Helm, Argo CD, SLOs + burn-rate alerts, canary deploys, automated chaos." "2027-04-12T23:59:59Z"
milestone "M6 Public launch" \
  "Live demo, demo video, case study, load-test results, cost breakdown." "2027-04-30T23:59:59Z"

# ---------------------------------------------------------------- environments
ME_ID="$(gh api user --jq .id)"
gh api -X PUT "repos/$REPO/environments/development" >/dev/null 2>&1 && echo "  ✓ environment: development" || skip "environment: development"
gh api -X PUT "repos/$REPO/environments/production" --input - >/dev/null 2>&1 <<JSON && echo "  ✓ environment: production (requires your approval, main only)" || skip "environment: production"
{
  "reviewers": [{"type": "User", "id": $ME_ID}],
  "deployment_branch_policy": {"protected_branches": true, "custom_branch_policies": false}
}
JSON

# ---------------------------------------------------------------- branch ruleset on main
if gh api "repos/$REPO/rulesets" --jq '.[].name' 2>/dev/null | grep -qx "protect-main"; then
  echo "  · ruleset protect-main exists"
else
  gh api -X POST "repos/$REPO/rulesets" --input - >/dev/null 2>&1 <<'JSON'
{
  "name": "protect-main",
  "target": "branch",
  "enforcement": "active",
  "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
  "rules": [
    {"type": "deletion"},
    {"type": "non_fast_forward"},
    {"type": "required_linear_history"},
    {"type": "pull_request", "parameters": {
      "required_approving_review_count": 0,
      "dismiss_stale_reviews_on_push": true,
      "require_code_owner_review": false,
      "require_last_push_approval": false,
      "required_review_thread_resolution": true
    }},
    {"type": "required_status_checks", "parameters": {
      "strict_required_status_checks_policy": true,
      "required_status_checks": [{"context": "ci-ok"}]
    }}
  ]
}
JSON
  if [ $? -eq 0 ]; then echo "  ✓ ruleset protect-main (PR required, ci-ok must pass, linear history)"; else skip "ruleset protect-main"; fi
fi

# ---------------------------------------------------------------- M0 issues
existing_issues="$(gh api "repos/$REPO/issues?state=all&per_page=100" --jq '.[].title')"
M0_NUM="$(gh api "repos/$REPO/milestones?state=all&per_page=100" --jq '.[] | select(.title=="M0 Foundation") | .number')"
issue() { # title, comma-separated labels, body  (REST API; no GraphQL needed)
  if grep -qxF "$1" <<<"$existing_issues"; then echo "  · issue exists: $1"; return; fi
  local args=(-f title="$1" -f body="$3" -F milestone="$M0_NUM")
  local IFS=','; for l in $2; do args+=(-f "labels[]=$l"); done; unset IFS
  gh api "repos/$REPO/issues" "${args[@]}" >/dev/null && echo "  ✓ issue: $1" || skip "issue: $1"
}
issue "Set up uv workspace for Faultline (api, investigator)" "type:chore,area:api,priority:high" \
"Done when:
- [ ] Root pyproject.toml with uv workspace; apps/api and apps/investigator packages
- [ ] ruff, mypy (strict), pytest configured
- [ ] CI python job runs green"
issue "Set up pnpm + Turborepo for web and inventory-service" "type:chore,area:web,priority:high" \
"Done when:
- [ ] pnpm-workspace.yaml, turbo.json
- [ ] apps/web scaffolded (React + Vite + TanStack Query)
- [ ] CI node job runs green"
issue "Local stack: docker compose skeleton + Taskfile" "type:chore,area:infra,priority:high" \
"Done when:
- [ ] infra/docker/compose.yaml with postgres (pgvector) for Faultline
- [ ] task up / task down / task logs work
- [ ] README quickstart verified on a clean clone"
issue "Pre-commit hooks (lefthook): ruff, prettier, gofmt, secret scan" "type:chore,area:ci,priority:medium" \
"Done when:
- [ ] lefthook.yml installed via task setup
- [ ] Hooks run on staged files only"
issue "Create GitHub Projects board" "type:chore,area:ci,priority:medium" \
"Board columns: Backlog, Ready, In progress, Review, Done. Views: board by status, roadmap by milestone.
Run: gh auth refresh -s project && gh project create --owner $OWNER --title Faultline"
issue "Enable CodeQL languages and Dependabot ecosystems as code lands" "type:chore,area:ci,priority:low" \
"- [ ] codeql.yml: add python, javascript-typescript, go
- [ ] dependabot.yml: uncomment uv, npm, gomod, docker"

# ---------------------------------------------------------------- project board (needs 'project' scope)
if gh project list --owner "$OWNER" --format json --jq '.projects[].title' 2>/dev/null | grep -qx "Faultline"; then
  echo "  · project board exists"
elif gh project create --owner "$OWNER" --title "Faultline" >/dev/null 2>&1; then
  echo "  ✓ project board created (link it to the repo in the board settings)"
else
  echo "  ! project board skipped: run 'gh auth refresh -s project' then re-run this script"
fi

echo "==> Done. Review: https://github.com/$REPO/settings"
