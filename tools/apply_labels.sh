#!/usr/bin/env bash
#
# apply_labels.sh — apply the standard label set to existing repos.
#
# The label set lives in templates/github/labels.json (new scaffolds get it
# via .github/setup-github.sh). This rolls it out to repos that already
# exist. Labels are only created or updated, never deleted, so a repo's own
# extra labels (component labels, autorelease:*) are untouched.
#
# Usage:
#   bash tools/apply_labels.sh --dry-run morphatic/swephrs morphatic/armilla
#   bash tools/apply_labels.sh morphatic/swephrs morphatic/armilla
#
# Cross-repo note (AGENTS.md § Cross-repo work): an agent runs this only for
# the repo its session is in, or when Morgan asks for a specific list.

set -euo pipefail
export MSYS_NO_PATHCONV=1

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
LABELS="$SCRIPT_DIR/../templates/github/labels.json"
DRY_RUN=0
repos=()
for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=1 ;;
    -h|--help) sed -n '2,/^$/p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    */*) repos+=("$arg") ;;
    *) echo "apply_labels.sh: expected owner/repo, got: $arg" >&2; exit 2 ;;
  esac
done
[[ ${#repos[@]} -eq 0 ]] && { echo "usage: bash tools/apply_labels.sh [--dry-run] owner/repo..." >&2; exit 2; }

for repo in "${repos[@]}"; do
  echo "== $repo"
  while IFS=$'\t' read -r name color desc; do
    [[ -z "$name" ]] && continue
    if [[ $DRY_RUN -eq 1 ]]; then
      echo "  [dry-run] $name ($color)"
    elif gh label create "$name" --repo "$repo" --color "$color" --description "$desc" --force >/dev/null 2>&1; then
      echo "  ✓ $name"
    else
      echo "  ⚠ could not apply: $name" >&2
    fi
  done < <(jq -r '.[] | [.name, .color, .description] | @tsv' < "$LABELS" | tr -d '\r')
done
