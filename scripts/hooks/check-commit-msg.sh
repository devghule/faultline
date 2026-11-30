#!/usr/bin/env bash
# Enforce Conventional Commits on the first line of the commit message.
# Used by lefthook's commit-msg hook. Merge/revert/fixup commits made by git are allowed.
set -euo pipefail

msg_file="${1:?usage: check-commit-msg.sh <commit-msg-file>}"
first_line="$(head -n1 "$msg_file" | tr -d '\r')"

if [[ "$first_line" =~ ^(Merge|Revert|fixup!|squash!) ]]; then
  exit 0
fi

types="feat|fix|perf|refactor|test|docs|chore|ci|build|revert"
pattern="^(${types})(\([a-z0-9-]+\))?!?: .{1,100}$"

if [[ ! "$first_line" =~ $pattern ]]; then
  cat >&2 <<EOF
✖ Commit message must follow Conventional Commits:

    <type>(<scope>): <summary>

  types:  ${types//|/, }
  scopes: api, investigator, web, target, chaos, evals, obs, infra, ci, adr (optional)
  e.g.    feat(api): add signed alert webhook

  got:    ${first_line}
EOF
  exit 1
fi
