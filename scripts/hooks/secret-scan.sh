#!/usr/bin/env bash
# Scan staged changes for secrets with gitleaks, if it is installed.
# CI always runs gitleaks, and GitHub push protection is on, so this is the earliest of three layers.
set -euo pipefail

if ! command -v gitleaks >/dev/null 2>&1; then
  echo "gitleaks not installed; skipping local secret scan (CI and push protection still check)."
  echo "Install: https://github.com/gitleaks/gitleaks#installing  (Windows: winget install gitleaks)"
  exit 0
fi

gitleaks git --pre-commit --staged --redact --no-banner
