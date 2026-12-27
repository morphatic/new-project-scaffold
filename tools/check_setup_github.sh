#!/usr/bin/env bash
#
# check_setup_github.sh — scenario checks for templates/github/setup-github.sh.
#
# Runs the script in throwaway repos against a stub `gh` that answers reads from
# the scenario's settings and records every other call, so nothing reaches
# GitHub. Covers the --trunk-only stop (#54) and the two-tier rulesets (#56).
#
#   bash tools/check_setup_github.sh
#   KEEP=1 bash tools/check_setup_github.sh   # keep the scenario folders, to debug
# No background file watcher (a global core.fsmonitor=true) in the test repos:
# each one outlives its repo and holds about 46 MB.
export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.fsmonitor GIT_CONFIG_VALUE_0=false
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
WORK="$(mktemp -d)"
trap '[[ -n "${KEEP:-}" ]] && echo "kept $WORK" || rm -rf "$WORK"' EXIT
mkdir "$WORK/bin"
cat > "$WORK/bin/gh" <<'STUB'
#!/usr/bin/env bash
# Settings: DEF (default branch), COMPARE (ahead count | 404 | net),
# BRANCHES, CLASSIC (branches with classic protection), RULESETS (json | fail),
# BYPASS (count), RULESET_WRITE (ok | fail), CLASSIC_READ (ok | net)
http404() { echo '{"message":"Not Found","status":"404"}'; echo "gh: Not Found (HTTP 404)" >&2; exit 1; }
net() { echo "error connecting to api.github.com" >&2; exit 1; }
has() { [[ " $1 " == *" $2 "* ]]; }
args="$*"
case "$args" in
  "repo view --json nameWithOwner"*) echo o/r ;;
  "repo view --json visibility"*) echo PRIVATE ;;
  *defaultBranchRef*) echo "$DEF" ;;
  "api repos/o/r/compare/"*) case "$COMPARE" in 404) http404 ;; net) net ;; *) echo "$COMPARE" ;; esac ;;
  "api repos/o/r/branches/"*/protection) [[ "${CLASSIC_READ:-ok}" == net ]] && net; b=${args#*branches/}; has "$CLASSIC" "${b%/protection}" || http404 ;;
  "api repos/o/r/branches/"*) [[ "$COMPARE" == net ]] && net; has "$BRANCHES" "${args#*branches/}" || http404 ;;
  "api repos/o/r/rulesets") [[ "$RULESETS" == fail ]] && http404; echo "$RULESETS" ;;
  "api repos/o/r/rulesets/"*bypass_actors*) echo "${BYPASS:-0}" ;;
  "api user"*) echo 1 ;;
  "pr list"*|"secret list"*|"label list"*|"api repos/o/r/environments "*|"api repos/o/r/actions/permissions/workflow --jq"*) ;;
  *)
    body=""; [[ "$args" == *"--input -"* ]] && body=$(jq -c .)
    echo "$args $body" >> "$LOG"
    [[ "$args" == *"rulesets"* && "$body" == *'"target":"branch"'* && "${RULESET_WRITE:-ok}" == fail ]] && { echo "gh: Upgrade to GitHub Pro (HTTP 403)" >&2; exit 1; }
    exit 0 ;;
esac
STUB
chmod +x "$WORK/bin/gh"

# scenario <name> <script args>: run it with the settings in the environment.
scenario() {
  local d="$WORK/$1"; shift
  mkdir -p "$d/.github/workflows" && git init -q "$d"
  echo "name: CI" > "$d/.github/workflows/ci.yml"
  cp "$ROOT/templates/github/setup-github.sh" "$d/.github/"
  echo '[]' > "$d/.github/labels.json"
  : > "$d/log"
  (cd "$d" && LOG="$d/log" PATH="$WORK/bin:$PATH" bash .github/setup-github.sh "$@" > out 2>&1; echo $? > rc)
}
MAIN_RULESET='[{"id":7,"name":"Protect main","target":"branch"},{"id":8,"name":"Protect develop","target":"branch"}]'
export DEF=main COMPARE=0 BRANCHES="main develop" CLASSIC="" RULESETS="[]" BYPASS=0

# Each scenario has its own repo, so they run side by side.
DEF=master COMPARE=404 BRANCHES=master   scenario no-main --trunk-only &
DEF=develop COMPARE=net                  scenario offline --trunk-only &
DEF=develop COMPARE=404                  scenario compare-404 --trunk-only &
DEF=develop COMPARE=3                    scenario behind --trunk-only &
DEF=develop COMPARE=0                    scenario merged --trunk-only &
CLASSIC="main develop"                   scenario two-tier &
CLASSIC="main develop"                   scenario two-tier-dry --dry-run &
RULESETS="$MAIN_RULESET" BYPASS=1        scenario existing &
CLASSIC="main develop" RULESET_WRITE=fail scenario refused &
CLASSIC="main develop" RULESETS=fail RULESET_WRITE=fail scenario unavailable &
CLASSIC="main develop" CLASSIC_READ=net  scenario classic-unread &
BRANCHES=main RULESETS=fail              scenario trunk-unread --trunk-only &
BRANCHES=main                            scenario trunk --trunk-only &
BRANCHES=main RULESETS="$MAIN_RULESET"   scenario was-two-tier --trunk-only &
wait

FAILS=0 TOTAL=0
ok() { TOTAL=$((TOTAL+1)); if [[ "$2" == "$3" ]]; then echo "ok   $1"; else echo "FAIL $1 (got '$2', want '$3')"; FAILS=$((FAILS+1)); fi; }
rc() { cat "$WORK/$1/rc"; }
says() { grep -qF -- "$2" "$WORK/$1/out" && echo yes || echo no; }
calls() { grep -cE -- "$2" "$WORK/$1/log"; }
# rule <scenario> <branch> <jq filter>: read from the ruleset body sent for a branch.
rule() { grep -F "\"name\":\"Protect $2\"" "$WORK/$1/log" | sed 's/^[^{]*//' | jq -c "$3" | tr -d '\r'; }
MERGE_RULES='[(.rules[] | select(.type == "pull_request").parameters.allowed_merge_methods[]), (.rules[] | select(.type == "required_status_checks").parameters.strict_required_status_checks_policy), any(.rules[]; .type == "required_linear_history")]'

for s in no-main offline compare-404 behind; do
  ok "$s: stops" "$(rc $s)" 1
  ok "$s: changes nothing" "$(wc -l < "$WORK/$s/log" | tr -d ' ')" 0
done
ok "no main: named as the problem" "$(says no-main "has no 'main' branch")" yes
ok "no main: no merge advice" "$(says no-main "MERGE COMMIT")" no
ok "offline: gh's own error shown" "$(says offline "error connecting to api.github.com")" yes
ok "offline: no merge advice" "$(says offline "MERGE COMMIT")" no
ok "404 with a main branch: gh's own error shown" "$(says compare-404 "HTTP 404")" yes
ok "404 with a main branch: main isn't blamed" "$(says compare-404 "has no 'main' branch")" no
ok "real difference: the count and the merge advice" "$(says behind "3 commits missing") $(says behind "MERGE COMMIT")" "yes yes"
ok "fully merged: default branch set to main" "$(rc merged) $(calls merged 'default-branch main')" "0 1"

ok "two-tier: finishes" "$(rc two-tier)" 0
ok "two-tier: merge commits stay on" "$(calls two-tier '--enable-merge-commit=true')" 1
ok "two-tier: main takes merge commits only, not strict, not linear" "$(rule two-tier main "$MERGE_RULES")" '["merge",false,false]'
ok "two-tier: develop takes squashes only, strict, linear" "$(rule two-tier develop "$MERGE_RULES")" '["squash",true,true]'
for b in main develop; do
  ok "two-tier: $b needs CI, and can't be deleted or force-pushed" "$(rule two-tier $b '[any(.rules[]; .type == "deletion"), any(.rules[]; .type == "non_fast_forward"), (.rules[] | select(.type == "required_status_checks").parameters.required_status_checks[].context)]')" '[true,true,"CI (required check)"]'
  ok "two-tier: $b has no bypass and is active" "$(rule two-tier $b '[(.bypass_actors | length), .enforcement]')" '[0,"active"]'
  ok "two-tier: $b's classic protection goes after its ruleset is in" \
    "$(grep -nE "Protect $b|DELETE .*branches/$b/protection" "$WORK/two-tier/log" | sed -E 's/.*(POST|DELETE).*/\1/' | tr '\n' ' ')" "POST DELETE "
done
for s in two-tier trunk; do
  ok "$s: a squash commit takes the PR's title, and its commits' messages (#65)" \
    "$(calls $s '^api --method PATCH repos/o/r -f squash_merge_commit_title=PR_TITLE -f squash_merge_commit_message=COMMIT_MESSAGES ')" 1
done
ok "two-tier: no classic protection written" "$(calls two-tier 'PUT .*/protection')" 0
ok "dry run: nothing sent" "$(rc two-tier-dry) $(wc -l < "$WORK/two-tier-dry/log" | tr -d ' ')" "0 0"
ok "existing rulesets are replaced in place" "$(calls existing 'PUT repos/o/r/rulesets/[78] ') $(calls existing 'POST .*"target":"branch"')" "2 0"
ok "existing bypass list: its removal is reported" "$(says existing "lets 1 actor(s) bypass it")" yes
ok "no classic protection: nothing deleted" "$(calls existing DELETE)" 0
for s in refused unavailable; do
  ok "ruleset $s: classic protection kept" "$(rc $s) $(calls $s DELETE)" "0 0"
  ok "ruleset $s: reported" "$(says $s "ruleset 'Protect main' not applied")" yes
done
ok "classic protection unreadable: says so, for both branches" "$(grep -c "couldn't read its classic protection" "$WORK/classic-unread/out") $(says classic-unread "error connecting")" "2 yes"
ok "no classic protection: no such warning" "$(says existing "couldn't read its classic protection")" no

ok "trunk-only: rulesets unreadable, says what to check" "$(rc trunk-unread) $(says trunk-unread "'Protect main'")" "0 yes"
ok "trunk-only: squash only, classic protection" "$(rc trunk) $(calls trunk '--enable-merge-commit=false') $(calls trunk 'PUT .*branches/main/protection')" "0 1 1"
ok "trunk-only: no branch ruleset created" "$(calls trunk '"target":"branch"')" 0
ok "was two-tier: main's ruleset switches to squash" "$(rule was-two-tier main "$MERGE_RULES")" '["squash",true,true]'

[[ $FAILS -eq 0 ]] && echo "OK: $TOTAL checks" || { echo "FAIL: $FAILS of $TOTAL"; exit 1; }
