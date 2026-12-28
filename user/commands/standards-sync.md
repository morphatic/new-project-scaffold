---
description: Bring this repo in line with the ecosystem standards (AGENTS.md, hooks, templates) and open a sync PR
---

# /standards-sync

Run this from a thread opened **in the repo being synced** (AGENTS.md § Cross-repo work), typically to resolve a `standards-sync` issue filed by the weekday digest. The standards live in `~/dev/new-project-scaffold/templates/`; its `tools/standards_sync.py` knows which files sync and how. Set `SYNC=~/dev/new-project-scaffold/tools/standards_sync.py` below.

## 0. Make sure the standards checkout is current

```bash
git -C ~/dev/new-project-scaffold status --porcelain   # must print nothing
git -C ~/dev/new-project-scaffold switch main && git -C ~/dev/new-project-scaffold pull --ff-only
```

Stop if the checkout is dirty or not on `main`: syncing from a feature branch would copy unreviewed standards. The tool also refuses if this repo's standards version is newer than the checkout's.

## 1. Check

```bash
python3 $SYNC check .
```

It lists synced files that are `missing`, `behind`, `not-executable` (a git hook that can't run on Linux or macOS; `apply` fixes it) or have a `review` change, plus `skipped` ones and any warnings. Exit 0 means up to date: close the issue (with Morgan's OK) and stop.

## 2. Apply

On a branch: `git switch -c chore/standards-sync`. Then `python3 $SYNC apply .`

- `exact` files are copied — **except on this repo's first sync** (no `plinth/STANDARDS_VERSION` yet): a file that differs is kept, and the standard is written beside it as `<name>.standards<ext>` (e.g. `AGENTS.standards.md`).
- `create` files are written if missing; standard spelling words are merged into `cspell.json`.
- `review` files (ci.yml, lefthook.yml, the other workflows, dependabot.yml, release-please-config.json) are never written; their changes are printed as diffs.

## 3. Merge by hand

- **Each `.standards` copy:** the shared rules come from the standard. For `AGENTS.md` (usually because it has no project-section marker yet): start from `AGENTS.standards.md`, put the project's own content below its marker, replace `AGENTS.md` with it and delete the copy. After that, sync updates only the part above the marker. For other files, a repo-specific rule goes to `plinth/deviations.md` or a project doc linked from it. `plinth/deviations.md` holds only true exceptions to the shared contract, not project facts.
- **Each `review` diff:** take what the standard changed (pins, permissions, new jobs and hooks, the release guard); keep the project's own customizations. Record deliberate differences in `plinth/deviations.md`. A file that should never sync gets `sync-skip: <path>` in `plinth/deviations.md` — with Morgan's agreement, and knowing that it also hides the standard's future changes to that file.
- **Formatters:** synced files are maintained upstream. If the repo's prettier or markdownlint would reformat them, add the synced paths (e.g. `AGENTS.md`, `plinth/coding-standards-*.md`, `.github/`) to `.prettierignore` / `.markdownlintignore` rather than reformatting — a reformatted copy reports as drift forever.
- **Test command:** the pre-push `run-tests.sh` runs the default suite for the stack (`cargo test --workspace`, `pnpm test`, `uv run pytest`). If the project's definition of done is more than that (swephrs: `--all-features`), write the full command into `.github/test-command`. The project owns that file, and sync never touches it.
- **Hooks:** if `lefthook.yml` wasn't merged, the new hooks exist but don't run. Run `lefthook install` in every clone (it also writes `assert_lefthook_installed` into the hooks) and make one test commit to confirm the hooks actually fire (no `Can't find lefthook in PATH`). A pre-push command of the repo's own needs `files: git ls-files lefthook.yml` and `{files}` in its `run`, or lefthook skips it when another branch is pushed. A repo with its own hook system (morphemeris has `.github/hooks/install.sh` and no lefthook) needs a decision from Morgan: adopt lefthook, or wire the new hooks into the existing system and record that as a deviation.
- **`CLAUDE.md`:** move everything project-specific in it (what the repo is, branching, test command, coverage floor, lasting decisions) below the `AGENTS.md` marker, so Codex sees it too. Rules that duplicate the shared contract go, and so does session state ("In flight", "Current state"). `CLAUDE.md` ends up as a title line and `@AGENTS.md`, nothing else.
- **Repo settings:** after the PR merges, re-run the whole `bash .github/setup-github.sh` (add `--trunk-only` for trunk-based repos; `--dry-run` first shows what changes). In a two-tier repo it replaces the rulesets "Protect main" and "Protect develop", including any bypass list, and removes those branches' classic protection. The synced workflows depend on settings it applies: Dependabot auto-merge fails until `allow_auto_merge` is on, and release-please can't open its release PR on the default token until Actions may create PRs. It also applies the labels. If it reports SHA-pinning enforcement skipped because of another branch, pin that branch's workflows or ask Morgan whether the branch can go.

- **Python repos:** the synced hooks don't follow the ruff rules in `plinth/coding-standards-python.md`. Copy that file's `extend-exclude` and `force-exclude` lines into `[tool.ruff]` in `pyproject.toml`, in the same commit as the hooks.

## Moving to trunk-only

Only when Morgan has decided to move the repo from `main` + `develop` to `main` alone. The order matters: release-please, Dependabot and scheduled workflows follow the default branch, and `setup-github.sh --trunk-only` turns merge commits off.

1. **Promote `develop` to `main` with a merge commit**, not a squash, so the release tags stay reachable from `main`. If `main` has commits `develop` lacks (old promotion merges), and the repo still has the settings from before standards 3.0.0, do it from a branch off `develop` that merges `main` in first, because those settings want the PR up to date with `main`. If GitHub refuses the merge commit, those old settings are why (merge commits off, linear history on `main`): from the `chore/standards-sync` branch, which has the new script, run `bash .github/setup-github.sh` without `--trunk-only`. It allows merge commits into `main`.
2. **Make `main` the default branch:** `gh repo edit --default-branch main`.
3. **Merge the standards PR** into `main`, with every workflow targeting `main`.
4. **Run** `bash .github/setup-github.sh --trunk-only`. It stops, changing nothing, if step 1 was missed.
5. **Point open PRs at `main`** (`gh pr edit <n> --base main`), then delete `develop` with `gh api -X DELETE 'repos/{owner}/{repo}/git/refs/heads/develop'` (the pre-push hook refuses `git push --delete`). Delete the local `develop` in every clone too: the hook allows creating a protected branch the remote lacks, so a stale clone could push it back. Its "Protect develop" ruleset (or classic protection) blocks that, so remove it first. Deleting a PR's base branch closes the PR.
6. **Run the script again.** It skips SHA-pinning enforcement while `develop`'s old workflows are unpinned.

## 4. Mark synced, verify, open the PR

```bash
python3 $SYNC mark-synced .   # refuses while anything is behind or a .standards copy remains
python3 $SYNC check .         # must exit 0
```

Run the full local checks (tests, lint, spell). Commit (`chore: sync ecosystem standards to v<version>`), then push.

**Branches that change `.github/workflows/` are pushed by Morgan.** The agent's GitHub token deliberately has no `workflow` scope, so GitHub refuses that push ("refusing to allow an OAuth App to create or update workflow ... without `workflow` scope"). Almost every sync touches a workflow. Check with `git diff --name-only origin/HEAD... -- .github/workflows/`. If it lists anything, don't push and don't ask for the scope: ask Morgan to run `git push -u origin <branch>` from the repo, and wait for him to confirm. If it lists nothing, push yourself.

Then open the PR with `Closes #<sync issue>`, listing what changed, what was merged by hand, any new deviations, and the `setup-github.sh` re-run still due after merge. Review level 1 (it changes CI and hooks): run it yourself with a `reviewer` subagent once the PR is open, and fix the important findings. **Never merge without Morgan's approval.**
