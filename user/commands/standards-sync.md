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

It lists synced files that are `missing`, `behind`, or have a `review` change, plus `skipped` ones and any warnings. Exit 0 means up to date: close the issue (with Morgan's OK) and stop.

## 2. Apply

On a branch: `git switch -c chore/standards-sync`. Then `python3 $SYNC apply .`

- `exact` files are copied — **except on this repo's first sync** (no `plinth/STANDARDS_VERSION` yet): a file that differs is kept, and the standard is written beside it as `<name>.standards<ext>` (e.g. `AGENTS.standards.md`).
- `create` files are written if missing; standard spelling words are merged into `cspell.json`.
- `review` files (ci.yml, lefthook.yml, the other workflows, dependabot.yml, release-please-config.json) are never written; their changes are printed as diffs.

## 3. Merge by hand

- **Each `.standards` copy:** the shared rules come from the standard; anything project-specific (a project's own AGENTS.md sections, a repo-specific coding rule) moves to `plinth/deviations.md` or a project doc linked from it. Then replace the file with the standard and delete the `.standards` copy.
- **Each `review` diff:** take what the standard changed (pins, permissions, new jobs and hooks, the release guard); keep the project's own customizations. Record deliberate differences in `plinth/deviations.md`. A file that should never sync gets `sync-skip: <path>` in `plinth/deviations.md` — with Morgan's agreement, and knowing that it also hides the standard's future changes to that file.
- **Formatters:** synced files are maintained upstream. If the repo's prettier or markdownlint would reformat them, add the synced paths (e.g. `AGENTS.md`, `plinth/coding-standards-*.md`, `.github/`) to `.prettierignore` / `.markdownlintignore` rather than reformatting — a reformatted copy reports as drift forever.
- **Test command:** the pre-push `run-tests.sh` runs the default suite for the stack (`cargo test --workspace`, `pnpm test`, `uv run pytest`). If the project's definition of done is more than that (swephrs: `--all-features`), write the full command into `.github/test-command`. The project owns that file, and sync never touches it.
- **Hooks:** if `lefthook.yml` wasn't merged, the new hooks exist but don't run. Run `lefthook install` and make one test commit to confirm the hooks actually fire (no `Can't find lefthook in PATH`). A repo with its own hook system (morphemeris has `.github/hooks/install.sh` and no lefthook) needs a decision from Morgan: adopt lefthook, or wire the new hooks into the existing system and record that as a deviation.
- **First sync only:** make `CLAUDE.md` start with `@AGENTS.md` (after the title and description) and cut it down to project specifics; rules that duplicate `AGENTS.md` go.
- **If `.github/labels.json` changed:** after merge, run `bash .github/setup-github.sh --labels-only`.

## 4. Mark synced, verify, open the PR

```bash
python3 $SYNC mark-synced .   # refuses while anything is behind or a .standards copy remains
python3 $SYNC check .         # must exit 0
```

Run the full local checks (tests, lint, spell). Commit (`chore: sync ecosystem standards to v<version>`), push, and open the PR with `Closes #<sync issue>`, listing what changed, what was merged by hand, and any new deviations. Review level 1 (it changes CI and hooks). **Never merge without Morgan's approval.**
