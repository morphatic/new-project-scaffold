---
description: Bring this repo in line with the ecosystem standards (AGENTS.md, hooks, templates) and open a sync PR
---

# /standards-sync

Run this from a thread opened **in the repo being synced** (AGENTS.md § Cross-repo work), typically to resolve a `standards-sync` issue filed by the weekday digest. The standards live in `~/dev/new-project-scaffold/templates/`; `tools/standards_sync.py` there knows which files sync and how.

## 1. Check

```bash
python3 ~/dev/new-project-scaffold/tools/standards_sync.py --check .
```

It lists each synced file that is `missing`, `differs` or `skipped (deviations.md)`, and the project's standards version against the current one. If it reports "up to date", close the issue (with Morgan's OK) and stop.

## 2. Apply

Start a branch first: `git switch -c chore/standards-sync`. Then:

```bash
python3 ~/dev/new-project-scaffold/tools/standards_sync.py --apply .
```

This copies the `exact` files (AGENTS.md, coding standards, git hooks, PR template, labels, review configs, setup script), creates `plinth/deviations.md` and `plinth/test-audit-log.md` if missing, writes `plinth/STANDARDS_VERSION`, and prints a diff for each `review` file (ci.yml, lefthook.yml, the other workflows, dependabot.yml).

## 3. Merge the review files by hand

For each `review` diff: take what the standard adds (pins, permissions, new jobs and hooks, the release guard), keep what is genuinely project-specific (the stack's CI jobs, path filters). A difference you keep on purpose goes in `plinth/deviations.md` with its reason. If a file should never sync, add `sync-skip: <path>` to `plinth/deviations.md` — with Morgan's agreement.

## 4. Adopt the contract (first sync only)

If `CLAUDE.md` doesn't yet start with `@AGENTS.md`: add the import after the title and description, and cut `CLAUDE.md` down to project specifics (what the project is, branching model and PR target, test command, coverage floor, current state). Rules that duplicate `AGENTS.md` go; project-only rules move to `plinth/deviations.md`. If the repo had its own `AGENTS.md`, merge it the same way.

## 5. Verify and open the PR

- Run the full local checks (tests, lint, spell) and `lefthook install`; make one test commit to confirm the hooks actually run (no `Can't find lefthook in PATH`).
- Commit (`chore: sync ecosystem standards to v<version>`), push, open the PR with `Closes #<sync issue>`, and list what changed, what was merged by hand, and any new deviations.
- Review level: level 1 (it changes CI and hooks). **Never merge without Morgan's approval.**
