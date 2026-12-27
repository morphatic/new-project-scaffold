#!/usr/bin/env bash
#
# check_release_guard.sh — scenario checks for the guard step in
# templates/github/workflows/release-please.yml.
#
# Runs the step's own script against a stub `gh`: an untagged version fails, and
# so does a change release-please skipped (#56). Nothing reaches GitHub.
#
#   bash tools/check_release_guard.sh
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir "$WORK/bin"
# The step's script: the `run: |` block of the "Verify every manifest" step.
awk '/name: Verify every manifest version is tagged/{s=1} s && /^        run: \|/{r=1; next} r && /^ {0,9}[^ ]/{exit} r{sub(/^ {10}/, ""); print}' \
  "$ROOT/templates/github/workflows/release-please.yml" > "$WORK/guard.sh"
cat > "$WORK/bin/gh" <<'STUB'
#!/usr/bin/env bash
# Settings: MANIFEST, CONFIG, TAGS, COMMITS (json), PR_BODY, FILES, API_PR_BODY
# (adds a release PR for the api component; PR_BODY is then web's), FAIL (a call
# that errors). Tags date from 12:00, web's from 09:00. COMMITS is page 2 of the
# comparison: a caller that doesn't paginate sees none.
args="$*"; jq=""; for ((i = 1; i <= $#; i++)); do [[ "${!i}" == --jq ]] && { j=$((i + 1)); jq="${!j}"; }; done
[[ -n "${FAIL:-}" && "$args" == *$FAIL* ]] && { echo "gh: Bad Gateway (HTTP 502)" >&2; exit 1; }
case "$args" in
  *git/ref/tags/*) t=${args##*tags/}; [[ " $TAGS " == *" ${t%% *} "* ]] ;;
  *release-please-manifest.json*) echo "$MANIFEST" ;;
  *release-please-config.json*) echo "$CONFIG" ;;
  *compare/*) echo '{"commits":[]}'; [[ "$args" == *--paginate* ]] && echo "{\"commits\":$COMMITS}"; true ;;
  "api repos/o/r/commits/"*filename*) echo "$FILES" ;;
  "api repos/o/r/commits/web-"*) echo "2026-01-01T09:00:00Z" ;;
  "api repos/o/r/commits/"*) echo "2026-01-01T12:00:00Z" ;;
  "pr list"*) jq -n --arg b "$PR_BODY" --arg api "${API_PR_BODY:-}" '
      [{headRefName: "feat-x", body: "* feature B"}] + (if $api == "" then [{headRefName: "release-please--branches--main", body: $b}]
        else [{headRefName: "release-please--branches--main--components--web", body: $b}, {headRefName: "release-please--branches--main--components--api", body: $api}] end)' \
    | if [[ -n "$jq" ]]; then jq -r "$jq"; else cat; fi ;;
  *) echo "unexpected: gh $args" >&2; exit 1 ;;
esac
STUB
chmod +x "$WORK/bin/gh"
commit() { printf '{"sha":"%s","parents":%s,"commit":{"message":"%s","committer":{"date":"2026-01-01T%s:00Z"}}}' "$1" "$2" "$3" "$4"; }
P1='[{}]' P2='[{},{}]'
B=$(commit b "$P1" 'feat: feature B (#7)\n\nbody' 11:00)
C=$(commit c "$P1" 'fix: feature C (#8)' 13:00)
export REPO=o/r GITHUB_SHA=abc TAG_NAME="" PR_BODY="* feature C ([#8](x))" FILES="" TAGS="v1.0.0" COMMITS="[]"
export MANIFEST='{".":"1.0.0"}' CONFIG='{"release-type":"simple","packages":{".":{}},"include-component-in-tag":false}'

FAILS=0 TOTAL=0
# check <name> <expected exit> <text that must be in the output> [text that must not]
check() {
  local out rc
  out=$(PATH="$WORK/bin:$PATH" bash "$WORK/guard.sh" 2>&1); rc=$?
  TOTAL=$((TOTAL + 1))
  if [[ $rc -eq $2 && "$out" == *"$3"* && ( -z "${4:-}" || "$out" != *"$4"* ) ]]; then echo "ok   $1"
  else echo "FAIL $1 (exit $rc, want $2)"; sed 's/^/     /' <<<"$out"; FAILS=$((FAILS + 1)); fi
}
OVERRIDE=$'BEGIN_COMMIT_OVERRIDE\nfeat: feature B (#7)\nEND_COMMIT_OVERRIDE'
check "tagged, nothing new" 0 "Verified v1.0.0"
TAGS="" check "version without a tag" 1 "tag v1.0.0 does not exist"
COMMITS="[$C]" PR_BODY="" check "a change newer than the release" 0 "Verified v1.0.0"
COMMITS="[$B,$C]" check "a feature older than the release" 1 "$OVERRIDE"
COMMITS="[$B]" PR_BODY="* feature B" check "the release PR already lists it" 0 "Verified v1.0.0"
COMMITS="[$B]" PR_BODY="* feature B is great ([#9](x))" check "an entry that only starts the same doesn't hide it" 1 "$OVERRIDE"
COMMITS="[$B]" PR_BODY="* **ui:** feature B ([0e443b7](x))" check "listed under a scope, without the PR number" 0 "Verified v1.0.0"
COMMITS="[$(commit s "$P1" 'feat(core): split <a> for @bob (#191 PR 7) (#221)' 11:00)]" PR_BODY='* **core:** split &lt;a&gt; for [@bob](https://x/bob) ([#191](https://x/issues/191) PR 7) ([#221](https://x/issues/221)) ([abc](https://x))' \
  check "listed the way release-please rewrites it" 0 "Verified v1.0.0"
COMMITS="[$(commit s "$P1" 'feat: split <a> for @bob (#191 PR 7)' 11:00)]" PR_BODY='* split &lt;a&gt; for [@bob](https://x/bob) ([#191](https://x/issues/191) PR 7) ([abc](https://x))' \
  check "rewritten, and without a PR number of its own" 0 "Verified v1.0.0"
COMMITS="[$(commit f "$P1" 'refactor: new API\n\nBREAKING CHANGE: v1 is gone' 11:00)]" check "breaking only in the footer" 1 "refactor: new API"
FAIL="commits/v1.0.0" COMMITS="[$B]" check "the tag's date can't be read" 1 "Could not check v1.0.0"
FAIL="compare/" COMMITS="[$B]" check "the comparison fails" 1 "Could not check v1.0.0"
COMMITS="[$(commit m "$P2" 'feat: a merge' 11:00),$(commit d "$P1" 'chore: tidy' 11:00)]" check "merges and chores don't count" 0 "Verified v1.0.0"
COMMITS="[$(commit e "$P1" 'refactor(api)!: drop v1' 11:00)]" check "a breaking change of any type counts" 1 "drop v1"
export MANIFEST='{"apps/web":"1.0.0","crates/api":"2.0.0"}' CONFIG='{"release-type":"simple","packages":{"apps/web":{"component":"web"},"crates/api":{"component":"api"}}}' TAGS="web-v1.0.0 api-v2.0.0"
COMMITS="[$B]" FILES="docs/a.md" check "several packages: a change in none of them" 0 "Verified api-v2.0.0"
COMMITS="[$B]" FILES="crates/api/src/lib.rs" check "several packages: a change in one of them, listed once" 1 "$OVERRIDE"
COMMITS="[$B]" FILES=$'apps/web/a.ts\ncrates/api/src/lib.rs' check "several packages: a change in both, listed once" 1 "$OVERRIDE"
M=$(commit m "$P1" 'feat: feature M (#5)' 10:00)  # newer than web's release, older than api's
COMMITS="[$M]" FILES=$'apps/web/a.ts\ncrates/api/src/lib.rs' PR_BODY="* feature M ([#5](x))" API_PR_BODY="* something else" \
  check "several packages: one release PR doesn't hide another's skip" 1 "feat: feature M (#5)"
COMMITS="[$M]" FILES=$'apps/web/a.ts\ncrates/api/src/lib.rs' PR_BODY="* feature M ([#5](x))" API_PR_BODY="* feature M ([#5](x))" \
  check "several packages: listed in both release PRs" 0 "Verified api-v2.0.0"
FAIL="commits/b " COMMITS="[$B]" check "several packages: a commit's files can't be read" 1 "Could not check"

[[ $FAILS -eq 0 ]] && echo "OK: $TOTAL checks" || { echo "FAIL: $FAILS of $TOTAL"; exit 1; }
