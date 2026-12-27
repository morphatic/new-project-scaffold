#!/usr/bin/env bash
#
# check_standards_sync.sh — scenario checks for tools/standards_sync.py.
#
# Scaffolds a throwaway project with this checkout's new-project, then walks
# the sync lifecycle: first sync keeps a project's own files, mark-synced
# refuses until merged, AGENTS.md's project section survives sync, drift is
# restored, exec bits reach git (also for hooks a sync didn't rewrite),
# customized review files are not drift, sync-skip parsing, cspell word merge, refusal
# when the project is newer, and non-repo handling.
#
#   bash tools/check_standards_sync.sh
#
# Needs the standards v1 templates (AGENTS.md, plinth/STANDARDS_VERSION).
# No background file watcher (a global core.fsmonitor=true) in the test repos:
# each one outlives its repo and holds about 46 MB.
export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.fsmonitor GIT_CONFIG_VALUE_0=false
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
WORK="$(mktemp -d)"
set -- "$ROOT" "$WORK"
set -u
WT="$1"; WORK="$2"
rm -rf "$WORK"; mkdir -p "$WORK"; cd "$WORK"
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
unset PYTHONUTF8
S() { python3 "$WT/tools/standards_sync.py" "$@"; }
FAILS=0
ok() { if [[ "$2" == "$3" ]]; then echo "ok   $1"; else echo "FAIL $1 (got $2, want $3)"; FAILS=$((FAILS+1)); fi; }

mkdir p && cd p
bash "$WT/new-project" --desc s --without-staging >/dev/null 2>&1
echo "# mine: project rules" > AGENTS.md; rm -f plinth/STANDARDS_VERSION  # simulate a pre-standards repo
git add -A && git commit -qm "chore: own agents" --no-verify

S check . >/dev/null; ok "fresh project is behind (no version)" $? 1
S check --json . >/dev/null; ok "--json before path parses" $? 1
out=$(S apply . 2>&1); rc=$?
ok "first apply succeeds" $rc 0
ok "own AGENTS.md kept" "$(head -1 AGENTS.md)" "# mine: project rules"
[[ -f AGENTS.standards.md ]]; ok "AGENTS.standards.md written" $? 0
grep -q "FIRST SYNC" <<<"$out"; ok "first-sync notice printed" $? 0
S mark-synced . >/dev/null 2>&1; ok "mark-synced refuses with .standards pending" $? 2
mv AGENTS.standards.md AGENTS.md
S mark-synced . >/dev/null 2>&1; ok "mark-synced after merge" $? 0
S check . >/dev/null; ok "check is current after mark-synced" $? 0
[[ -f plinth/standards.lock ]]; ok "lock written" $? 0

# AGENTS.md is a `head` file: the shared part above the project-section
# marker syncs; the project's section below it is the project's own (#23).
echo "- project fact: uses the Foo API" >> AGENTS.md
S check . >/dev/null; ok "edit below the marker is NOT drift" $? 0
sed -i 's/^## Principles$/## Principles (edited)/' AGENTS.md
S check . >/dev/null; ok "edit above the marker -> behind" $? 1
S apply . >/dev/null 2>&1
grep -q "^## Principles$" AGENTS.md; ok "apply restores the shared part" $? 0
grep -q "project fact: uses the Foo API" AGENTS.md; ok "apply keeps the project section" $? 0
S check . >/dev/null; ok "current again after apply" $? 0
cp AGENTS.md "$WORK/agents.keep"
sed -i '/^<!-- standards:project-section/d' AGENTS.md
out=$(S apply . 2>&1)
[[ -f AGENTS.standards.md ]]; ok "no marker on a later sync -> .standards copy" $? 0
grep -q "add the project-section marker" <<<"$out"; ok "no-marker merge note printed" $? 0
S mark-synced . >/dev/null 2>&1; ok "mark-synced refuses without the marker" $? 2
mv "$WORK/agents.keep" AGENTS.md; rm -f AGENTS.standards.md
S check . >/dev/null; ok "marker restored -> current" $? 0

echo "# drift" >> .github/hooks/conventional-commits.sh
S check . >/dev/null; ok "drifted hook -> behind" $? 1
S apply . >/dev/null 2>&1
ok "hook restored on later sync" "$(tail -1 .github/hooks/conventional-commits.sh | grep -c drift)" 0
mode=$(git ls-files -s .github/hooks/conventional-commits.sh | cut -c1-6)
ok "hook recorded executable in git" "$mode" "100755"

# A hook that is up to date but 100644 in git can't run on Linux/macOS (#34).
hook_mode() { git ls-files -s ".github/hooks/$1" | cut -c1-6; }
git add -A && git commit -qm "chore: synced" --no-verify
git update-index --chmod=-x .github/hooks/no-commit-on-protected.sh .github/hooks/no-push-to-protected.sh .github/hooks/dod-evidence.py
out=$(S check . 2>&1); ok "non-executable .sh hook -> behind" $? 1
grep -q "not-executable .*no-commit-on-protected.sh" <<<"$out"; ok "non-executable hook named" $? 0
grep -q "dod-evidence.py" <<<"$out"; ok ".py hook (run via python3) not reported" $? 1
S apply . >/dev/null 2>&1
ok "apply fixes a hook it didn't rewrite" "$(hook_mode no-commit-on-protected.sh) $(hook_mode no-push-to-protected.sh)" "100755 100755"
ok "apply fixes .py hooks too" "$(hook_mode dod-evidence.py)" "100755"
S check . >/dev/null; ok "current after the mode fix" $? 0
git update-index --chmod=-x .github/hooks/no-commit-on-protected.sh
S mark-synced . >/dev/null 2>&1; ok "mark-synced succeeds on a mode-only gap" $? 0
ok "mark-synced fixes it as well" "$(hook_mode no-commit-on-protected.sh)" "100755"

echo "  # local customization" >> lefthook.yml
S check . >/dev/null; ok "customized review file alone is NOT behind" $? 0

printf '\nsync-skip: `.github/PULL_REQUEST_TEMPLATE.md`,\nsync-skip: nope.txt\n' >> plinth/deviations.md
echo "x" >> .github/PULL_REQUEST_TEMPLATE.md
out=$(S check . 2>&1)
grep -q "skipped .*PULL_REQUEST_TEMPLATE" <<<"$out"; ok "sync-skip with backticks+comma honored" $? 0
grep -q "nope.txt" <<<"$out"; ok "unknown sync-skip warned" $? 0

python3 - <<'EOF'
import json; p="cspell.json"; d=json.load(open(p)); d["words"]=[w for w in d["words"] if w.lower()!="worktree"]; json.dump(d,open(p,"w"),indent=2)
EOF
out=$(S apply . 2>&1); grep -q "merged   cspell.json" <<<"$out"; ok "cspell words merged" $? 0

# Words that differ only in case keep the project's order (#72). Eight pairs, so
# an order that depends on the run can't come out right by luck.
python3 - <<'EOF'
import json; p="cspell.json"; d=json.load(open(p))
pairs=[w for i in range(8) for w in ((f"zz{i}a", f"ZZ{i}A") if i % 2 else (f"ZZ{i}A", f"zz{i}a"))]
d["words"]=[w for w in d["words"] if w.lower()!="worktree"]+pairs
json.dump(d,open(p,"w"),indent=2); json.dump(pairs,open("../pairs.json","w"))
EOF
S apply . >/dev/null 2>&1
python3 - <<'EOF'
import json; w=json.load(open("cspell.json"))["words"]
assert "worktree" in map(str.lower, w)
assert [x for x in w if x[:2].lower()=="zz"]==json.load(open("../pairs.json"))
EOF
ok "merging words keeps the order of case variants" $? 0

echo "9.0.0" > plinth/STANDARDS_VERSION
S apply . >/dev/null 2>&1; ok "apply refuses when project is newer" $? 2

# The files a project receives pass the spell check it receives (#43): words
# only one file uses sit in that file's `cspell:ignore` comment. The coding
# standards are normally copied by the /bootstrap-* commands; this repo's own
# cspell config skips them, so nothing else would notice.
if command -v cspell >/dev/null 2>&1; then
  cp "$WT/templates/config/cspell.json" cspell.json
  cp "$WT"/templates/coding-standards/*.md plinth/
  unknown=$(cspell --no-progress --no-summary --dot "**/*" 2>&1)
  ok "synced files pass the template spell check" "$?:$unknown" "0:"
else
  echo "skip spell check (cspell not on PATH)"
fi

# The pre-commit hook lints every staged *.md by name, so each Markdown file a
# project receives must pass there, .claude/ included, which CI's globs skip
# (#51). plinth/ and other ignored paths are the project's .markdownlintignore's
# business, which this also exercises.
if command -v markdownlint >/dev/null 2>&1; then
  mapfile -t docs < <(git ls-files -co --exclude-standard -- '*.md')
  printf '%s\n' "${docs[@]}" | grep -q '^\.claude/commands/'; ok "the synced spec commands are among the linted files" $? 0
  errors=$(markdownlint "${docs[@]}" 2>&1)
  ok "synced Markdown passes the pre-commit markdownlint" "$?:$errors" "0:"
else
  echo "skip markdownlint (not on PATH)"
fi

# The spec commands are installed twice: at user level by install.sh and in each
# project by a sync. The copies must be the same (#75).
for f in "$WT"/templates/claude/commands/*.md; do
  cmp -s "$f" "$WT/user/commands/$(basename "$f")"; ok "user/commands/$(basename "$f") matches its template" $? 0
done

cd .. && mkdir notrepo && S check notrepo >/dev/null 2>&1; ok "non-repo -> exit 2" $? 2

cd / && rm -rf "$WORK"
[[ $FAILS -eq 0 ]] && echo "OK: all scenarios" || { echo "FAIL: $FAILS scenario(s)"; exit 1; }
