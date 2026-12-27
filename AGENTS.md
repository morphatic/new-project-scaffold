# new-project-scaffold

Morgan's infrastructure for starting new projects: the `new-project` scaffold script, the templates it copies, the user-level Claude Code hooks and slash commands that support the workflow, and an installer that syncs the user-level pieces into `~/.claude/`.

This file holds the project instructions for every agent: Codex reads it directly and `CLAUDE.md` imports it. Edit this file, not `CLAUDE.md`. (It is this repo's own instructions; the shared ecosystem contract that scaffolded projects receive is `templates/AGENTS.md`.)

This is a meta-repo: most files here are **templates consumed by other projects**, not code that runs in this repo. When editing, always be clear which layer you are touching:

- Repo root (`.gitignore`, `cspell.json`, `.github/`, `lefthook.yml`, …) — this repo's own config.
- `templates/` — what `new-project` copies into freshly scaffolded projects.
- `user/` — versioned sources for the user-level agent environment in `~/.claude/`: hooks, commands, agents, `CLAUDE.md`, the managed `settings.json` fragment and MCP pins. Editing a file here does nothing until `install.sh` syncs it. Conversely, never hand-edit the live copies in `~/.claude/` — edit here and re-run `bash install.sh`.

## Working in this project

- **`plinth/`** holds agent-facing context: the original design checklist (`plinth/planning/new-project-checklist.md`), rationale research, and the quarterly standards-review checklist (`plinth/planning/quarterly-standards-review.md`). Load from here for background on why the scaffold works the way it does.
- `README.md` is the user-facing documentation for the whole system. Keep it in sync with any behavioral change to the script, templates, hooks, or commands.
- Template changes only affect **future** scaffolded projects. If a change should also land in existing projects (e.g. heliotrek), say so explicitly in the PR description — it's a manual port.

## Git workflow

Branching model: trunk-based (`main` only).

- **Never commit or push directly to `main`.** lefthook hooks block both. Use `feat/<slug>`, `fix/<slug>`, `chore/`, `docs/`, etc., and open a PR with `gh pr create --base main --fill`.
- **Conventional Commits**, enforced by the commit-msg hook. See `.gitmessage`.
- **Wait for CI to pass before merging.** `gh pr checks --watch <num>`. Never use `--admin` to bypass.
- `main` is protected on GitHub: PRs only, `CI (required check)` green and up to date, squash merges only, admins included. They were applied by hand. Don't run `templates/github/setup-github.sh` on this repo: from there it looks for workflows in `templates/`, finds none unpinned, and turns on SHA-pin enforcement, which stops this repo's CI.

## Testing discipline

There is no test suite here (bash script + markdown/YAML templates). The equivalent discipline:

- After changing the `new-project` script or templates, **smoke-test a real scaffold run** in a temp directory (`mkdir /tmp/scaffold-test && cd /tmp/scaffold-test && ~/dev/new-project-scaffold/new-project --desc test --without-staging`) and inspect the output before declaring done.
- After changing anything in `user/hooks/`, re-run the relevant harness: `python3 tools/check_merge_guard.py` for merge-guard, `python3 tools/check_tdd_guard.py` for tdd-guard. After changing `user/settings.json`, `user/mcp-servers.json` or `tools/install_user_env.py`, run `bash install.sh --dry-run` and test the settings merge against a copy (`CLAUDE_CONFIG_DIR=<tmp> python3 tools/install_user_env.py settings`) before installing for real.
- After changing the scaffold's git gates (`templates/lefthook.yml`, or `test-tamper.py`, `dod-evidence.py`, `no-push-to-protected.sh`, `docs-only-push.sh` or `run-tests.sh` in `templates/github/hooks/`), run `python3 tools/check_lefthook_gates.py`. Its two halves, `commit` and `push`, can run at the same time. This repo uses its own copy of `no-push-to-protected.sh` in `.github/hooks/`; the check fails if the two differ. Before tightening `test-tamper`, measure its false-positive rate on real history (run it per commit with `--range <sha>^..<sha>` over the last ~60 commits of swephrs, armilla and astrologica); a gate that cries wolf gets bypassed.
- After changing `tools/prune_cargo_targets.py`, run `python3 tools/check_prune_cargo_targets.py` (Windows, needs cargo), then the script itself with `--dry-run`.
- After changing `templates/github/setup-github.sh`, run `bash tools/check_setup_github.sh` (a stub `gh`; nothing reaches GitHub).
- After changing the guard step in `templates/github/workflows/release-please.yml`, run `bash tools/check_release_guard.sh`. After changing `dependabot-auto-merge.yml`, run `bash tools/check_dependabot_auto_merge.sh`.
- After changing `tools/pin_actions.py`, run `python3 tools/check_pin_actions.py`. After changing `tools/standards_sync.py`, the manifest or any synced template, run `bash tools/check_standards_sync.sh`; it also spell-checks the synced files with the dictionary projects receive. A word only one synced file uses goes in that file's `cspell:ignore` comment, not in the shared dictionary.
- Workflow YAML changes should be validated with `gh workflow view` after push, or at minimum a YAML parse.
