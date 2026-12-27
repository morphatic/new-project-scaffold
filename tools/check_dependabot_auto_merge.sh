#!/usr/bin/env bash
#
# check_dependabot_auto_merge.sh — checks the "Enable auto-merge" step in
# templates/github/workflows/dependabot-auto-merge.yml.
#
# Runs the step's own command against a stub `gh` that, like GitHub, refuses a
# --match-head-commit other than the PR's current head (#63). Nothing reaches
# GitHub.
#
#   bash tools/check_dependabot_auto_merge.sh
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FILE="$ROOT/templates/github/workflows/dependabot-auto-merge.yml"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
STEP=$(awk '/- name: Enable auto-merge/{s=1; next} s && (/^      - / || /^  [^ ]/){exit} s{print}' "$FILE")
sed -n 's/^        run: //p' <<<"$STEP" > "$WORK/step.sh"
cat > "$WORK/gh" <<'STUB'
#!/usr/bin/env bash
want=""
for ((i = 1; i <= $#; i++)); do [[ "${!i}" == --match-head-commit ]] && { j=$((i + 1)); want="${!j}"; }; done
[[ "$*" == "pr merge"*--auto* ]] || { echo "unexpected: gh $*" >&2; exit 2; }
[[ -n "$want" && "$want" != "$CURRENT_HEAD" ]] && { echo "head commit doesn't match" >&2; exit 1; }
echo "auto-merge on"
STUB
chmod +x "$WORK/gh"

FAILS=0
check() { # <name> <got> <want>
  if [[ "$2" == "$3" ]]; then echo "ok   $1"; else echo "FAIL $1: got '$2', want '$3'"; FAILS=$((FAILS + 1)); fi
}
enable() { PATH="$WORK:$PATH" PR_URL=https://example.invalid/pr/1 HEAD_SHA="$1" CURRENT_HEAD="$2" bash "$WORK/step.sh" 2>/dev/null; }
check "enables on the commit the run checked" "$(enable aaa aaa)" "auto-merge on"
check "refuses after someone else's push" "$(enable aaa bbb)" ""
check "HEAD_SHA is the event's head commit" \
  "$(sed -n 's/^ *HEAD_SHA: //p' <<<"$STEP")" '${{ github.event.pull_request.head.sha }}'
if [[ $FAILS -eq 0 ]]; then echo "OK: 3 checks"; else echo "FAIL: $FAILS of 3"; exit 1; fi
