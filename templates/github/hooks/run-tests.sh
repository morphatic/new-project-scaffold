#!/usr/bin/env bash
#
# run-tests.sh — pre-push: run the project's test suite locally first.
#
# Standards v1 (AGENTS.md § Git): run every check locally before pushing, so
# CI only confirms what is already known. Detects the stack(s) present and
# runs each suite; a project with no stack yet passes trivially.
#
# Skip once (e.g. a push that only moves a branch pointer):
#   LEFTHOOK_EXCLUDE=tests git push ...

set -euo pipefail

ran=0
if [[ -f package.json ]] && command -v pnpm >/dev/null 2>&1 \
  && jq -e '.scripts.test // empty' package.json >/dev/null 2>&1; then
  echo "run-tests: pnpm test"
  pnpm test
  ran=1
fi
if [[ -f Cargo.toml ]] && command -v cargo >/dev/null 2>&1; then
  echo "run-tests: cargo test --workspace"
  cargo test --workspace --quiet
  ran=1
fi
if [[ -f pyproject.toml && -f uv.lock ]] && command -v uv >/dev/null 2>&1; then
  echo "run-tests: uv run pytest"
  uv run pytest -q
  ran=1
fi
[[ $ran -eq 0 ]] && echo "run-tests: no test suite yet (no stack bootstrapped); nothing to run."
exit 0
