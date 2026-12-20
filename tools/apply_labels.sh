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

command -v jq >/dev/null 2>&1 || { echo "apply_labels.sh: jq is required" >&2; exit 1; }

failed=0
for repo in "${repos[@]}"; do
  echo "== $repo"
  # Names are case-insensitive on GitHub: rename a variant spelling
  # (e.g. Not4AI) to the standard one rather than silently keeping it.
  existing=$(gh label list --repo "$repo" --limit 200 --json name --jq '.[].name' | tr -d '\r')
  while IFS=$'\t' read -r name color desc; do
    [[ -z "$name" ]] && continue
    found=$(awk -v n="$name" 'tolower($0) == tolower(n) { print; exit }' <<<"$existing")
    if [[ $DRY_RUN -eq 1 ]]; then
      [[ -n "$found" && "$found" != "$name" ]] && echo "  [dry-run] rename $found -> $name"
      echo "  [dry-run] $name ($color)$([[ -n "$found" ]] && echo ' — updates color/description' || echo ' — new')"
      continue
    fi
    if [[ -n "$found" && "$found" != "$name" ]]; then
      if ! err=$(gh label edit "$found" --repo "$repo" --name "$name" 2>&1); then
        echo "  ⚠ could not rename $found -> $name: $err" >&2; failed=1; continue
      fi
    fi
    if err=$(gh label create "$name" --repo "$repo" --color "$color" --description "$desc" --force 2>&1); then
      echo "  ✓ $name"
    else
      echo "  ⚠ could not apply $name: $err" >&2
      failed=1
    fi
  done < <(jq -r '.[] | [.name, .color, .description] | @tsv' < "$LABELS" | tr -d '\r')
done
exit $failed
