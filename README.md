# new-project-scaffold — scaffold, hooks, and workflow commands

Morgan's infrastructure for starting new projects with sensible defaults and keeping agents on rails while they work.

Three layers:

1. **Scaffold** (`new-project` script + `templates/`) — run once per new project. Creates directory structure, configs, spec templates, and an initial git commit.
2. **User-level agent environment** (`user/`) — the global Claude Code hooks, slash commands, agents, `CLAUDE.md`, managed settings and MCP pins, versioned here and installed into `~/.claude/` by `install.sh`. Edit the sources here, never the live copies.
3. **This repo's own docs** (`plinth/`) — the design checklist and rationale behind the system.

After cloning or editing anything under `user/`, run:

```bash
bash install.sh --dry-run   # show what would change
bash install.sh             # install user/ into ~/.claude/
```

Then start a new Claude Code thread: settings, hooks and agents are read at session start. What `install.sh` does:

| Source | Installed to | How |
| --- | --- | --- |
| `user/hooks/`, `user/commands/`, `user/agents/` | `~/.claude/{hooks,commands,agents}/` | copied |
| `user/CLAUDE.md` | `~/.claude/CLAUDE.md` | copied; the old copy is backed up |
| `user/settings.json` | `~/.claude/settings.json` | **merged**: each top-level key in the fragment is owned here and replaced (`env` is merged key by key); keys Claude Code writes itself (plugins, status line, UI) are kept. Backed up first. `{{CLAUDE_DIR}}` and `{{LEFTHOOK_BIN}}` are filled in for this machine. |
| `user/mcp-servers.json` | `~/.claude.json` (user-scope MCP servers) | `command`/`args` pinned via `claude mcp add-json` on stdin; each server's stored `env`/headers are kept and never printed. `.claude.json` is backed up first, and a failed add is rolled back. Claude Code refuses this step inside its own sessions, so when an agent runs `install.sh` it is skipped with the command to run from your terminal. |
| `user/retired.txt` | — | listed files are deleted from `~/.claude/` |
| `tools/prune_cargo_targets.py` | Windows Task Scheduler, `Prune Cargo targets` | registered as a weekly task that runs the script from this checkout (see [Weekly Cargo cleanup](#weekly-cargo-cleanup)). Skipped on other systems. |

The JSON half lives in `tools/install_user_env.py`.

---

## Prerequisites

Installed globally on the machine:

| Tool | Why | How |
| ---- | --- | --- |
| Python 3 | All hooks are Python scripts | Already present |
| Git | Scaffold does `git init`; hooks look for `.git` to locate repo root | Already present |
| `pnpm` | Node package manager Morgan uses globally | `winget install pnpm.pnpm` (or equivalent) |
| `cspell` | Lint hook invokes it when a project has `cspell.json` | `pnpm add -g cspell` |
| `markdownlint-cli` | Lint hook invokes `markdownlint` when a project has `.markdownlint.json` | `pnpm add -g markdownlint-cli` |
| `lefthook` | Scaffolded repos use it for pre-commit / commit-msg / pre-push hooks | `pnpm add -g lefthook` |
| `gh` CLI | `setup-github.sh` applies branch protection, merge strategy, labels, Actions and security settings via `gh api` | `winget install GitHub.cli`, then `gh auth login` |
| `jq` | `setup-github.sh` and `tools/apply_labels.sh` read `labels.json`; CI guard steps use it too | `winget install jqlang.jq` |
| `uv` (Python stacks only) | `/bootstrap-python` uses it for environments, dependencies, and interpreter installs | `winget install astral-sh.uv` (or `curl -LsSf https://astral.sh/uv/install.sh \| sh`) |
| `prodkit` (optional) | `/spec-interview` slash command reads its framework | `git clone https://github.com/ramybarsoum/prodkit ~/dev/prodkit` |

Verify with: `pnpm list -g` and `gh auth status`.

### Windows-only: `LEFTHOOK_BIN` shim

pnpm installs `lefthook` as a shell shim (`lefthook`, plus `lefthook.CMD`), and lefthook's generated git-hook scripts can't locate it on their own: they fall through to `Can't find lefthook in PATH`. By default they then **exit 0, so every hook is silently skipped**. `lefthook.yml` sets `assert_lefthook_installed: true`, which makes the commit or push fail instead. A repo from before standards 3.0.2, or one where `lefthook install` hasn't run since, still skips silently.

- **Claude Code:** `install.sh` sets `LEFTHOOK_BIN` in `~/.claude/settings.json` `env`, so agent shells get it.
- **Your terminal:** add this to `~/.bash_profile`:

  ```bash
  export LEFTHOOK_BIN="$(cygpath -u "$LOCALAPPDATA")/pnpm/lefthook"
  ```

- **Every other process** (Codex, IDEs, GUI git clients): set it once as a Windows user environment variable, from PowerShell:

  ```powershell
  [Environment]::SetEnvironmentVariable('LEFTHOOK_BIN', '/c/Users/<you>/AppData/Local/pnpm/lefthook', 'User')
  ```

Check: a commit with a bad message must be rejected. If it goes through, or the message is `Can't find lefthook in PATH`, the hooks are not running.

---

## Creating a new project

```bash
mkdir my-thing && cd my-thing
new-project                         # uses folder name as slug, prompts for description + branching
new-project --desc "one-liner"      # skip the description prompt
new-project --with-staging          # two-tier (main + develop). Default for apps/sites/services.
new-project --without-staging       # trunk-based (main only). Good for libraries and utilities.
new-project --force                 # allow scaffolding into a non-empty folder or existing repo
```

The new repo always starts on `main`, whatever your global `init.defaultBranch` says. With `--force` into an **existing** repo, the scaffold adds its commit on top of the current branch (it never rewrites your history), creates `main` and `develop` only if they are missing (`develop` always forks from `main`), and never renames or moves a branch you already have. If an existing target branch doesn't contain the scaffold commit, it stays on the current branch and tells you to bring the commit across with a PR.

What you get:

- `plinth/` — agent-facing context (specs, research, planning). See `plinth/README.md`.
- `plinth/specs/<slug>.nlspec.{index,md,rationale.md}` — empty tiered NLSpec templates.
- `plinth/planning/bootstrap-language.md` — stub checklist to run once a stack is chosen.
- `features/README.md` + `features/example.feature` — Gherkin/BDD scaffold. The `/bootstrap-<lang>` commands wire up the matching runner based on whether the project has a UI: `cucumber-rs` (Rust), `pytest-bdd` (Python), `@cucumber/cucumber` (plain TS CLI/lib), `playwright-bdd` (Next.js, Tauri — real browser against the frontend; Tauri mocks IPC). Unit tests run via `pnpm test` / `cargo test` / `uv run pytest`; E2E suites run via `pnpm test:e2e`.
- `.claude/settings.json` — minimal allow-list.
- `.claude/commands/spec-{quick,interview,audit}.md` — project-level slash commands.
- `.editorconfig`, `.gitignore`, `cspell.json`, `.markdownlint.json`, `.markdownlintignore` — baseline configs. `cspell.json` is seeded with the project slug at scaffold time (coined names like `heliotrek` aren't dictionary words). Lint exclusions live in `cspell.json`'s `ignorePaths` and `.markdownlintignore` — not in `ci.yml` — so CI, local runs and the lint-on-write hook all agree. Both exclude generated output (`CHANGELOG.md`, `docs/api/`, `coverage/`); linting a release-please changelog is what blocks a project's first release.
- `.gitmessage` — Conventional Commits reference (wired up via `commit.template`).
- `lefthook.yml` — the local gates from `AGENTS.md`. They bind every agent and human, not just Claude Code:
  - **pre-commit:** `no-commit-on-protected.sh` (blocks commits on `main`/`master`/`develop`); `cspell`, `markdownlint`, `rustfmt`, `prettier` and `ruff` on staged files (each a no-op until its stack exists); `dod-evidence.py` (a ticked Definition-of-Done box must name its evidence — only the items the commit touches are checked).
  - **commit-msg:** `conventional-commits.sh`; **`test-tamper.py`**, which refuses an added skip/focus marker, a deleted test, a loosened tolerance, band or ceiling (for a number of decimal places, such as `toBeCloseTo`'s, fewer is looser), a lowered floor (a test's `FLOOR_*`/`MIN_*`, an assertion threshold, or the coverage floor in any of its forms, removal included), runner configuration that stops tests running (an `exclude`, a shorter vitest `include`, a cucumber `tags` filter), or an edited fixture/snapshot (binary data included) unless the commit message explains it with a `Test-Change: <why>` trailer. Environment-gated tests (`runIf`, env-reading `skipIf`) are allowed. Rust `#[cfg(test)]` modules inside `src/` get the same checks as `tests/`; the domain code around them doesn't. The hook's header lists what it can't see, such as a tolerance passed to a helper. In `pyproject.toml`, a linter's or type checker's `exclude` isn't treated as test selection. It replaces the Claude-only `tdd-guard` with a check Codex can't miss either.
  - **pre-push:** `no-push-to-protected.sh` (refuses a push that changes `main`/`master`/`develop` on the remote, whatever branch it comes from, and pushing commits while one of them is checked out; tags, deleting other branches and the first push that creates the branch are allowed); `docs-only-push.sh` (holds back a push whose commits touch only Markdown; override with `DOCS_ONLY_PUSH=1`); `run-tests.sh` (the project's suite, detected from `package.json` / `Cargo.toml` / `uv.lock`). The suite runs on the files on disk, so pushing a branch other than the one checked out is refused: switch to it first. A push with no new commits runs no tests. A pre-push command you add needs the same `files:` line and `{files}` in `run` as these, or lefthook skips it whenever the checked-out branch is already pushed.
  - A project whose definition of done needs more than the detected suite (swephrs: `--all-features`) puts its full test command in `.github/test-command`. `run-tests.sh` runs that instead, and sync never touches the file.
  - Skip one command for one run with `LEFTHOOK_EXCLUDE=<name>` and say why in the PR. CI's `test-tamper` job re-runs that check over the whole PR, so `--no-verify` doesn't get round it.
- `.github/workflows/ci.yml` — compute-budget CI (pattern ported from heliotrek): a `changes` path-filter job gates `test` and `audit` so pushes only run jobs whose inputs could have changed; `lint` always runs; a weekly full-matrix schedule + `workflow_dispatch` keep the filters honest; every job carries `timeout-minutes`; the `CI (required check)` aggregate accepts success-or-skipped via `jq`. Test job has commented per-language templates to uncomment.
- `.github/workflows/audit.yml` — reusable dependency-advisory workflow, called from ci.yml when the dependency graph changes, so PRs that change dependencies stay gated by it. Ecosystem steps activate automatically when a lockfile appears.
- `.github/workflows/audit-nightly.yml` — runs `audit.yml` daily against the default branch. A failure **opens or updates one `security` issue** (and a later clean run closes it) instead of failing anyone's PR: a new advisory must not block unrelated PRs, including the Dependabot PRs that would fix it (standards v1).
- `.github/PULL_REQUEST_TEMPLATE.md` — What / Why / Testing (with "protects X; would fail if Y" per new test, local checks, mutation result, manual-test steps) / Spec impact / Review (level + rubric line, external-review findings log) / Checklist.
- `.github/ISSUE_TEMPLATE/` — structured bug / enhancement / docs forms (intent, acceptance criteria, spec anchor, visible-UI flag).
- `.github/dependabot.yml` — monthly, two grouped PRs per ecosystem: one for minor and patch updates, one for majors. A breaking `0.x` update is grouped with the majors for cargo and with the minors for npm, uv and Actions; auto-merge treats it as a minor everywhere. Every ecosystem has a **3-day `cooldown`** (security updates are exempt); npm/cargo/uv blocks commented; the matching `/bootstrap-*` command turns each one on. A repo with a **private git dependency** also needs the commented `registries` entry, a token in the Dependabot secret store and an `ignore` for the private crate; without them every cargo run fails and nothing but the Actions tab says so.
- `.github/workflows/dependabot-auto-merge.yml` — auto-enables squash-merge on Dependabot **patch and minor** PRs; GitHub merges only once required checks pass. The one standing exception to "never merge without Morgan's approval". Majors stay manual, and so does a grouped PR that contains one. When anyone but Dependabot pushes onto a Dependabot branch (a fix for a failing update), a second job turns auto-merge off, so the fixed PR needs approval. Auto-merge is only ever turned on for the exact commit the run checked, so re-running an old run can't turn it back on.
- `.github/workflows/release-please.yml` + `release-please-config.json` + `.release-please-manifest.json` — release-please reads the Conventional Commits on `main` and opens/maintains a release PR with version bump + `CHANGELOG.md`. Merging that PR tags the release. Default release-type is `simple` (manages `version.txt` + changelog); switch to `node`/`rust`/`python` in the config when the stack is chosen.
  - **Create a `RELEASE_PLEASE_TOKEN` secret** (a fine-grained PAT for this repo: Contents + Pull requests, read/write). Release PRs opened with the default token never trigger CI, so branch protection blocks their merge until someone closes and reopens them.
  - **A guard step fails the run if a version the manifest records has no tag.** release-please can merge a release PR, report success and tag nothing (morphatic/swephrs#65); the guard turns that silence red. It reads the manifest and tags through the API (the job has no checkout), skips `0.0.0`, and handles multi-package manifests and component tags (`<component>-vX.Y.Z`, with the component taken from the config or the package's own name).
  - **The same step fails if release-please skipped a change.** It reads `main` by date and stops at the last release, so in a two-tier repo a feature merged to `develop` before a release PR merges, but promoted after it, silently misses the changelog and the version bump (#56). Merge the release PR before anything else goes into `develop`; if one slips through, the step lists it with the text that adds it back.
  - A commented `publish` job shows the standards v1 shape for publishing: an approval environment, OIDC trusted publishing, no caches and a pinned npm.
  - **`separate-pull-requests` must stay `true`, and do not add a `pull-request-title-pattern`.** Either one makes a merged release PR silently do nothing — no tag, no release, no publish — on a green workflow run, and then wedge every later release until a tag is created by hand. `separate-pull-requests: false` enables release-please's Merge plugin, which rebuilds the release PR on a branch with no component segment; on merge the component mismatches and `buildRelease()` bare-returns. With one package, `true` still produces exactly one PR. The `lint` job enforces both rules, so the mistake fails on the PR that introduces it rather than at release time.
- `.github/setup-github.sh` — GitHub config, safe to re-run (`--dry-run` shows what would change; `--labels-only` just applies labels):
  - squash-merge only (two-tier repos also allow merge commits, for `main` only), auto-delete branches, auto-merge allowed (for Dependabot's green patch/minor PRs);
  - a squash commit takes the PR's title and its commits' messages, so a `feat!:` title always reaches release-please, one-commit PRs included;
  - the standard labels from `.github/labels.json`: type, `priority:*`, `blocked`, `cross-repo`, `NOT4AI`, `review:external`, `maintenance`, `standards-sync`, `standards-v1`;
  - the default branch: `develop` when two-tier, `main` with `--trunk-only`. If the current default has commits `main` lacks, `--trunk-only` stops before changing anything; `/standards-sync` has the order for moving a repo to trunk-only;
  - protection on `main` (+ `develop` when two-tier): required status check = `CI (required check)`, no bypass for admins. Trunk-only repos get classic branch protection. Two-tier repos get the rulesets "Protect main" (merge commits only, no up-to-date rule) and "Protect develop" (squash only, up to date, linear history), because only rulesets can set the merge method per branch. The script replaces existing rulesets of those names, bypass list included, and removes the classic protection they replace;
  - **supply chain (standards v1):** actions must be pinned to full SHAs (enforced only once every workflow is pinned, on this checkout and on every remote branch without an open PR, since the setting is repo-wide), read-only default `GITHUB_TOKEN` (with "Actions may create pull requests" switched on when release-please runs on the default token, i.e. there is no `RELEASE_PLEASE_TOKEN` secret), a ruleset stopping release tags (`v*`, `*-v*`) being deleted or moved, `release` (and, two-tier, `production`) environments requiring your approval (public repos only: on a private repo GitHub refuses the rule below Enterprise, so merging the release PR is the only gate), and the free security features (Dependabot alerts and security updates; secret scanning and push protection on public repos only). Each of these is best-effort: one your plan doesn't include is reported and skipped.
- `.coderabbit.yaml` and `.greptile/config.json` — external (level 2) review, **on request only**, automatic review off. CodeRabbit: the `review:external` label starts a review, or comment `@coderabbitai review`. Greptile: add the label **and** comment `@greptileai` (its docs describe the label as a filter, not a trigger). CodeRabbit doesn't review later pushes again, and Greptile is pinned to its cheapest tier (`effort: base`; a higher tier set in its dashboard wins, so keep that on Base too). Only Morgan's PRs are reviewed by Greptile; bot PRs are ignored by CodeRabbit.
- `AGENTS.md` — what every agent loads in every session, read natively by Codex. Two parts:
  - **the shared working contract** (standards v1, #9), identical in every repo: planning and check-ins, merge/release/deploy approval, cross-repo rules, git and CI-cost rules, supply chain, secrets, the eight-point "meaningful test" bar and test-audit process, code-review levels, model routing and `/handoff`. Synced from `templates/AGENTS.md` and never edited in a project;
  - below the `<!-- standards:project-section ... -->` marker, **This project**: what the repo is, its branching model and PR target, test command and coverage floor, lasting decisions and dependencies. Seeded by `new-project`, owned by the project; sync never touches it (#23).
- `CLAUDE.md` — a title line and `@AGENTS.md`, nothing else, so Claude Code and Codex see the same project facts. (The title keeps markdownlint's first-line-heading rule happy.)
- `plinth/deviations.md` — where a project records a deliberate exception to (or project-specific addition to) the standards. A listed deviation is a decision, not drift; the sync tool itself acts only on its `sync-skip: <path>` lines.
- `plinth/STANDARDS_VERSION` — the standards version this project was synced to (`templates/plinth/STANDARDS_VERSION`).
- `plinth/test-audit-log.md` — the test-audit process and the log of removal decisions, accepted and rejected.
- Initial git commit on `main`, then a switch to `develop` (if two-tier). Lefthook installed.

Next:

1. `claude` in the folder, then `/spec-quick` (freeform) or `/spec-interview` (structured) to draft the spec.
2. Once ready to push: `gh repo create`, `git push -u origin main` (and `develop` if two-tier), then `bash .github/setup-github.sh` (add `--trunk-only` if you used `--without-staging`).

### Git workflow baked into the scaffold

- **Branching:** two-tier (`main` + `develop`) by default. Feature branches merge into `develop`; `develop` → `main` for release. `--without-staging` switches to trunk-based (`main` only) for libraries.
- **Never commit on `main`/`develop`.** Pre-commit hook blocks this. Use `feat/<slug>`, `fix/<slug>`, `chore/`, `docs/`, `refactor/`, `test/`, `perf/`.
- **Conventional Commits.** Commit-msg hook enforces `<type>[(<scope>)][!]: <description>`. Types: feat, fix, chore, docs, refactor, test, perf, build, ci, style, revert.
- **Never push from a protected branch.** Pre-push hook blocks this locally; GitHub branch protection catches the server-side case.
- **Squash-merge, auto-delete on merge.** In two-tier repos, `develop` → `main` promotions and release PRs are merge commits instead: a squashed promotion never becomes part of `develop`'s history, so the next one conflicts (#56). Set by `setup-github.sh`.
- **Supply chain (standards v1).** Every action is pinned to a commit SHA with a `# vX.Y.Z` comment, which Dependabot keeps current. `new-project` moves the pins at scaffold time to the newest release that is at least 3 days old **within each action's current major** (`tools/pin_actions.py --same-major`), so a fresh repo doesn't open to a wall of bump PRs and never takes an unreviewed major. A Rust version pin (`dtolnay/rust-toolchain@<sha> # 1.98.0`) stays on that Rust version. Major bumps happen in the quarterly review, which reads their release notes. The default `GITHUB_TOKEN` is read-only; jobs ask for more on the job. No `${{ }}` inside `run:` scripts; values go through `env:`. pnpm is never given `version:` in CI (it reads `packageManager`), and TypeScript bootstraps put `minimumReleaseAge: 4320` in `pnpm-workspace.yaml` (not `.npmrc`, which pnpm 11+ ignores for this setting), so pnpm never installs a release younger than 3 days.
- **Wait for CI.** `gh pr checks --watch <num>`. Don't use `--admin` — `enforce_admins: true` on protected branches would reject it anyway.

---

## Global hooks (installed — no per-project action required)

Versioned sources live in `user/hooks/` in this repo; `install.sh` copies them to `~/.claude/hooks/` and registers them through the managed `user/settings.json`. They apply to every project you open. To change a hook: edit `user/hooks/`, run its check, then `bash install.sh`.

These hooks bind Claude Code only. For every agent and human, each scaffolded project's lefthook hooks enforce Conventional Commits and refuse commits on a checked-out `main`/`develop`, and pushes from or to one (`git push origin feat:main` included). GitHub branch protection is the backstop.

Retired in standards v1 (#11): **compound-approver** (its "safe" list approved `cd x && gh pr merge N`; auto mode does the job it was built for) and **gitignore-autoupdate** (never fired in a real repo; every scaffolded repo ships a complete `.gitignore`).

### 1. merge-guard (PreToolUse / Bash and MCP merge tools)

Makes Claude **ask** before it merges, releases, tags, publishes or deploys: the standing rule that each of those needs Morgan's explicit approval for that specific action, in every mode, unattended runs included. It never blocks; it returns `permissionDecision: "ask"`, which prompts even in full access. T3 Code runs every thread in full access, so a prompt there comes from this hook.

- **Merges:** `gh pr merge`, `gh api` calls and GraphQL mutations that merge, and MCP merge tools (T3 Code's `pull_request_merge`, a GitHub MCP server's `merge_pull_request`; registered with a second `mcp__.*(merge|Merge).*` matcher).
- **Releases and workflow runs:** `gh release create|edit|delete|upload`, `gh api` changes to releases, tags, `main` or `develop`, `gh workflow run`, `gh run rerun`. A workflow may release or deploy, and the hook can't tell which.
- **Publishes:** `npm|pnpm|yarn|bun|cargo|uv|poetry publish`, `twine upload`.
- **Deploys:** `wrangler deploy`, `vercel --prod` / `--target production` / `promote`, `convex deploy`, and any package script whose name contains deploy, release or publish (e.g. `pnpm deploy:worker`).
- **Pushes:** of tags or a name shaped like a version (`v1.2.3`, `core-v0.5.0`), `--mirror`/`--all`, and any push to `main`/`develop`: an explicit refspec, `HEAD`/`@`, or a bare push while one is checked out. The branch is resolved where the push runs: the payload's directory, the last `cd`, or `git -C`. A push to a repo on this disk doesn't count.
- **Only what the command runs counts.** The hook parses the command as shell. A commit message, a comment, a quoted string or a heredoc that mentions a merge is text; `bash -c`, `eval`, `$(...)`, `xargs` and a script written and run in the same command are seen through. Dry runs, `--help` and deleting an ordinary branch pass. So are variables the command sets itself (`b=main; git push origin "$b"`). It can't see inside a script written earlier, or what a Python program starts.
- **An approval already given counts, for merges.** The hook then returns `allow` instead of prompting again.
  - "merge #48 and #49 when green" covers those two PRs and no others. "merge both", "merge all three", "yes to all", "merge it" and a plain "yes" cover the PRs Claude asked to merge ("Can I merge #48?"). If Claude's message named none, "merge it" covers one merge.
  - A condition ("when CI is green", "once the findings are fixed") is Claude's to check. A question, "later" or "after I test it" is not an approval. A stop or an exception wins, in the same message or a later one: "wait", "not yet", "merge both, but leave #48".
  - Only Morgan's latest message counts, plus what he types while Claude works on it. Tool output, `<system-reminder>` text, `<pasted_content>`, other agents' messages and T3 Code's PR updates aren't his, and don't cancel his approval either.
  - Releases, tags, publishes, deploys, workflow runs, `--admin` merges and stacked merges always prompt. So do a merge whose command doesn't name its PR (`gh pr merge --squash`, `xargs gh pr merge`), a PR in another repo that nobody mentioned, and a transcript the hook can't read.
- Checks: `python3 tools/check_merge_guard.py`.

### 2. open-brain-sweep (UserPromptSubmit)

Reminds Claude to sweep the conversation into Open Brain when context is about to be lost: on `/compact`, and as a fallback once a thread passes `OPENBRAIN_SWEEP_THRESHOLD` tokens (default 300,000, then every `OPENBRAIN_SWEEP_STEP`), when it also suggests `/handoff`. The primary sweep point is the task boundary: `/handoff`. Log: `openbrain-sweep.log`.

### 3. lint-on-write (PostToolUse / Write | Edit)

After Claude writes or edits a file, runs the relevant linters. Surfaces findings back as hook context so the agent sees them. **Never blocks.**

- `markdownlint` runs on `*.md` files — only if the repo has `.markdownlint.json`.
- `cspell` runs on every text file — only if the repo has `cspell.json`.
- To enable in a project: drop the relevant config file at the repo root. (The scaffold already includes both.)
- To disable in a project: delete the config file, or add an ignore pattern inside it.
- Debug: `LINT_ON_WRITE_LOG=1` → `lint-on-write.log`.

### 4. tdd-guard (PreToolUse / Write | Edit)

> Superseded by the scaffold's `test-tamper` git hook (commit-msg + CI), which binds every agent and also catches deleted tests, changed tolerances and edited fixtures. Retire this hook once every repo has synced the standards v1 lefthook config (#11).

Blocks edits that introduce test-skip/disable patterns or empty out a test file. Addresses the "agent skips the failing test instead of fixing the source" failure mode.

**Scope (only these paths are checked):**

- `tests/`, `spec/`, `__tests__/`, `features/`
- `test_*.py`, `*_test.py`, `*_test.go`, `*_test.rs`, `*_spec.rb`
- `*.test.{ts,tsx,js,jsx,mjs,cjs}`, `*.spec.{ts,tsx,js,jsx,mjs,cjs}`
- `*.feature`
- Any `.rs` file whose content contains `#[cfg(test)]` or `mod tests` (Rust inline-tests convention)

**Blocks these patterns when *added* by the edit** (each scoped to the languages where it's actually a test-skip idiom):

- JS/TS: `.skip(`, `.only(`, `xit`, `xdescribe`, `fit`, `fdescribe`
- Python: `@pytest.mark.{skip,skipif,xfail}`, `@unittest.skip`, `pytest.skip()`, bare `@skip`/`@skipIf`/`@skipUnless`
- Rust: `#[ignore]` — and ONLY that; `Iterator::skip(...)`/`skip_while(...)` are legitimate std methods and are allowed (false positive found in heliotrek, fixed 2026-07-11)
- Go: `t.Skip`/`t.SkipNow` · JVM: `@Ignore`, `@Disabled` · Ruby: `skip:`/`skip(` · Gherkin: `@skip`/`@ignore`/`@wip` tags

Count-based — preserving a pre-existing skip during an unrelated edit is fine. Regression checks: `python3 tools/check_tdd_guard.py`.

**Escape hatch:** include the literal marker `tdd-guard: allow-skip` as a comment in the added content. The hook allows the edit; the marker stays in the file and is auditable in `git blame`.

```python
# tdd-guard: allow-skip (flaky integration test, tracked in issue #42)
@pytest.mark.skip
def test_foo(): ...
```

To bypass for a whole project (not recommended): remove the `Write|Edit` matcher block from `~/.claude/settings.json`, or edit `tdd-guard.py` to early-exit on certain paths.

Debug: `TDD_GUARD_LOG=1` → `tdd-guard.log`.

---

## Slash commands

Versioned sources live in `user/commands/`; installed at user level (`~/.claude/commands/`) via `install.sh`, so they work in every project:

- **`/handoff`** — the task-boundary ritual. It routes what's lasting (open questions to GitHub issues, facts and decisions to the `AGENTS.md` project section) and writes no session state into the repo. Then it sweeps Open Brain and hands over: in T3 Code it launches the next thread itself, with the session state in its opening prompt, and settles this one; elsewhere it prints the prompt to paste. Replaces "compact at 50–70%".

- **`/spec-quick`** — freeform description → draft NLSpec.
- **`/spec-interview`** — structured NLSpec interview. Requires prodkit at `~/dev/prodkit/`. Three depth tiers (Quick / Standard / Deep). Produces `<name>.nlspec.{md,rationale.md,index.md,audit.md}`.
- **`/spec-audit`** — standalone completeness audit against any existing NLSpec. Writes `<name>.nlspec.audit.md`. Read-only; doesn't modify the spec.
- **`/bootstrap-rust`** / **`/bootstrap-python`** / **`/bootstrap-typescript`** / **`/bootstrap-nextjs`** / **`/bootstrap-tauri`** — language/framework bootstraps. Run after the NLSpec has picked a stack. Framework commands automatically run their language prereqs (e.g. `/bootstrap-nextjs` runs the TypeScript setup first; `/bootstrap-tauri` runs both Rust and TypeScript first). Each command copies the matching `coding-standards-<lang>.md` into `plinth/`, checks current stable versions at runtime, writes config files, uncomments the right CI block, installs blessed tooling, scaffolds a minimal failing test, and wires up the matching BDD runner: `cucumber-rs` (Rust), `pytest-bdd` (Python), `@cucumber/cucumber` (plain TS CLI/library), `playwright-bdd` (Next.js, Tauri — browser-level BDD with Tauri IPC mocked). Sources: Microsoft Pragmatic Rust Guidelines + Rust API Guidelines; Google Python Style Guide + PEP 8 + the typing spec + Polars/pandera docs; Google TypeScript Style Guide + `@tsconfig/strictest`; Next.js official docs + Vercel security blog; Tauri v2 docs.

  `/bootstrap-python` additionally detects a **data profile** — if the NLSpec mentions dataframes, pipelines, analytics, data quality, or ML, it also copies `coding-standards-python-data.md` into `plinth/`, creates the `ingest / contracts / transform / serve` layout, installs the Polars + pandera stack, and wires `nbstripout` into the pre-commit hook. Non-data Python projects skip all of that and stay lean.

Scaffolded projects also get the three `/spec-*` commands in `.claude/commands/`, from `templates/claude/commands/`. Edit both copies together; `tools/check_standards_sync.sh` fails if they differ.

---

## Weekly Cargo cleanup

Cargo never deletes old build output, so `target/debug` grows until the disk is full (armilla's reached 138.6 GB in four months, #50). Two things keep it down: the Rust standard trims debug info in dev builds, and a scheduled task on this machine clears what still piles up.

`install.sh` registers `tools/prune_cargo_targets.py` to run on Sundays at 04:00, or at the next chance if the PC was off. For each Cargo project under `~/dev`, worktrees and nested crates included, it removes `target/debug` when that is over 20 GB, and `target/llvm-cov-target/debug` likewise. Nothing else in `target/` is touched. The cost is one full rebuild.

- A repo with a build or test run in progress is skipped, along with its other worktrees, until the next run. A build that starts while its folder is being cleared can fail; run it again.
- Preview: `python3 tools/prune_cargo_targets.py --dry-run`. Run it now: the same without `--dry-run`. `--limit-gb` and `--root` change the defaults.
- Log: `%LOCALAPPDATA%\new-project-scaffold\prune_cargo_targets.log`, with what was removed or skipped and the space freed.
- Stop it: `Unregister-ScheduledTask -TaskName 'Prune Cargo targets'` in PowerShell. The next `install.sh` registers it again.
- Checks: `python3 tools/check_prune_cargo_targets.py`.

---

## Keeping projects in sync with the standards

The standards live here; each project carries copies. `templates/standards-manifest.json` lists every synced file and how it syncs:

| Mode | Files | What sync does |
| --- | --- | --- |
| `head` | `AGENTS.md` | the shared part (through the `<!-- standards:project-section` marker) is compared and replaced; the project's section below it is kept byte for byte. A file with no marker yet is kept and the standard written beside it as `AGENTS.standards.md`, to move the project's content below the marker by hand |
| `exact` | `plinth/coding-standards-*.md` (the ones the project uses), `.github/hooks/*`, PR and issue templates, `labels.json`, `setup-github.sh`, review configs, `.gitmessage`, markdownlint config, `.claude/commands/spec-*.md` | copied verbatim — except on a project's **first** sync, where a differing file is kept and the standard is written beside it as `<name>.standards<ext>` to merge by hand |
| `create` | `plinth/deviations.md`, `plinth/test-audit-log.md` | written only if missing (project-owned after that) |
| `merge-words` | `cspell.json` | the standard's spelling words are added to the project's list |
| `review` | `ci.yml`, `lefthook.yml`, the other workflows, `dependabot.yml`, `release-please-config.json` | never written; reported only when **the standard changed** since the project last synced, as a diff of that change |

A project's `plinth/standards.lock` records which version of each template it was last reconciled with, so a project's own customizations of `review` files aren't reported as drift — only the standard's later changes are. `new-project` writes it at scaffold time, so a new project starts in sync (its action pins included); an existing repo gets one from its first `mark-synced`.

- **Check** (read-only; the weekday digest runs it and files a `standards-sync` issue — it never changes a repo): `python3 tools/standards_sync.py check <project-dir> [--json]`. Exit 0 = current, 1 = behind, 2 = error. An up-to-date `.sh` git hook that isn't executable in git is reported as `not-executable` and counts as behind: lefthook can't run it on Linux or macOS, which blocks every commit there. `apply` and `mark-synced` set the bit (#34).
- **Sync** from a thread opened in that project: `/standards-sync` — updates this checkout, runs `apply`, walks through the hand merges, then `mark-synced` (which writes the lock and `plinth/STANDARDS_VERSION`, and refuses while anything is unmerged) and opens a `chore/standards-sync` PR. A branch that changes `.github/workflows/` is pushed by Morgan, because the agent's token has no `workflow` scope. After merge, re-run `setup-github.sh` so the repo settings the synced workflows rely on are applied.
- **Opt a file out** with a line `sync-skip: <path>` in the project's `plinth/deviations.md`, next to the reason.
- Regression checks: `bash tools/check_standards_sync.sh`.

## Adding the tooling to an existing (non-scaffolded) project

The global hooks and user-level slash commands already apply. To opt into the lint hook:

1. Copy `templates/config/cspell.json` to the project root to enable cspell.
2. Copy `templates/config/.markdownlint.json` and `templates/config/.markdownlintignore` to the project root to enable markdownlint. Without the ignore file, markdownlint fails on `CHANGELOG.md` the first time release-please writes one.
3. (Optional) Copy `templates/claude/settings.json` to `.claude/settings.json` for baseline permissions.

To adopt the standards v1 contract (the manual port for an existing repo):

1. Copy `templates/AGENTS.md` to the repo root. If the repo already has an `AGENTS.md`, merge: shared rules come from the template, and the repo's own content goes below the project-section marker.
2. Move everything project-specific from `CLAUDE.md` below that marker: what the project is, branching model and PR target, test command, coverage floor, lasting decisions. Rules that duplicate the shared contract go, and so does session state (it belongs in the next thread's opening prompt). `CLAUDE.md` is then a title line and `@AGENTS.md`.
3. Copy `templates/plinth/deviations.md`, `STANDARDS_VERSION` and `test-audit-log.md` into `plinth/`, and record any true exceptions to the shared contract as deviations.

To opt into the git workflow bundle:

1. Copy `templates/lefthook.yml`, `templates/gitmessage` → `.gitmessage`, and `templates/github/` → `.github/` into the project, plus the review configs (`templates/config/.coderabbit.yaml` → `.coderabbit.yaml`, `templates/config/greptile.json` → `.greptile/config.json`).
   - Apply the standard labels with `bash tools/apply_labels.sh [--dry-run] owner/repo` (from this repo). It creates or updates labels, renames case variants such as `Not4AI` → `NOT4AI`, standardizes colors and descriptions, and never deletes a repo's own labels.
   - **Before running the new `setup-github.sh` on an existing repo:** pin its workflows to SHAs (`tools/pin_actions.py`; enforcement is skipped until they are), and if its release-please runs on the default token, note that the script leaves "Actions can create PRs" alone so release PRs keep working.
2. `chmod +x .github/hooks/*.sh .github/hooks/*.py .github/setup-github.sh`.
3. `git config commit.template .gitmessage` and `lefthook install`.
4. After first push: `bash .github/setup-github.sh` (add `--trunk-only` if no `develop` branch).

The tdd-guard hook needs no per-project setup — it fires on any git repo.

---

## Troubleshooting

- **A hook isn't firing:** check it's registered in `~/.claude/settings.json` under `hooks.PreToolUse` or `hooks.PostToolUse`. Restart Claude Code after config changes.
- **A hook is firing too aggressively:** enable the log env var (see each hook's section), reproduce, read the log, adjust config or patterns.
- **cspell/markdownlint not running:** confirm `cspell` / `markdownlint` are on PATH (`pnpm list -g`). Confirm the project has `cspell.json` / `.markdownlint.json` at the repo root.
- **tdd-guard blocked a legitimate skip:** add the `tdd-guard: allow-skip` marker in the same edit, with a stated reason.
- **merge-guard prompted for something harmless, or for a merge you had approved:** that's a bug. Narrow it in `merge-guard.py` and add the case to `tools/check_merge_guard.py`. The prompt's text says which action it saw.
- **A commit printed `Can't find lefthook in PATH`:** the lefthook hooks did **not** run, even if the commit went through. `LEFTHOOK_BIN` is missing from that environment (see Prerequisites).
- **`setup-github.sh` fails with 404 / "resource not accessible":** the repo must exist on GitHub and you must be authenticated. `gh repo view` to confirm, then `gh auth status`.
- **Pre-commit hook refuses a legitimate commit on `main`:** for a freshly-scaffolded repo, the first commit is made by the scaffold script *before* `lefthook install` runs, so the initial commit goes through. After that, use feature branches.

---

## Key file locations

```text
~/dev/new-project-scaffold/
  new-project                  # scaffold script (bash)
  install.sh                   # syncs user/ into ~/.claude/
  plinth/                      # this repo's own design docs (checklist + rationale convo)
  templates/                   # what the scaffold copies
    config/                    # .editorconfig, .gitignore, cspell.json, .markdownlint.json, .markdownlintignore
    claude/                    # settings.json + commands/spec-*.md
    AGENTS.md                  # the shared working contract (standards v1), copied to every project root
    plinth/                    # bootstrap-language.md, deviations.md, STANDARDS_VERSION, test-audit-log.md
    features/                  # Gherkin scaffold — README.md + example.feature
    nlspec/                    # tiered NLSpec templates
    coding-standards/          # binding standards docs copied by /bootstrap-<lang> commands
      coding-standards-rust.md
      coding-standards-python.md
      coding-standards-python-data.md
      coding-standards-typescript.md
      coding-standards-nextjs.md
      coding-standards-tauri.md
    lefthook.yml               # pre-commit / commit-msg / pre-push hook config
    gitmessage                 # Conventional Commits template (copied as .gitmessage)
    github/
      workflows/
        ci.yml                     # path-filtered lint + test + audit + aggregate gate
        audit.yml                  # reusable dependency-advisory workflow
        audit-nightly.yml          # daily audit; opens/updates/closes a `security` issue
        dependabot-auto-merge.yml  # auto-squash-merges green patch/minor updates
        release-please.yml         # opens/maintains a release PR from commits
      ISSUE_TEMPLATE/              # structured bug / enhancement / docs forms
      PULL_REQUEST_TEMPLATE.md
      dependabot.yml               # monthly grouped updates, 3-day cooldown
      release-please-config.json   # release-please config (release-type, changelog sections)
      .release-please-manifest.json  # tracks current version (starts at 0.0.0)
      setup-github.sh              # repo settings: protection, labels, supply chain, security (re-runnable; --dry-run)
      labels.json                  # the standard label set
      hooks/                       # scripts referenced from lefthook.yml
        no-commit-on-protected.sh
        conventional-commits.sh
        no-push-to-protected.sh
  user/                        # versioned sources for ~/.claude/ (sync via install.sh)
    commands/
      spec-quick.md
      spec-interview.md
      spec-audit.md
      bootstrap-monorepo.md
      bootstrap-rust.md
      bootstrap-python.md
      bootstrap-typescript.md
      bootstrap-nextjs.md
      bootstrap-tauri.md
      handoff.md
    agents/                    # user-level agents: scout, implementer, reviewer, deep
    hooks/
      merge-guard.py
      open-brain-sweep.py
      lint-on-write.py
      tdd-guard.py
    CLAUDE.md                  # global instructions -> ~/.claude/CLAUDE.md
    settings.json              # managed settings fragment, merged into ~/.claude/settings.json
    mcp-servers.json           # pinned user-scope MCP servers
    retired.txt                # files install.sh deletes from ~/.claude/
  tools/
    install_user_env.py        # settings merge, MCP pins, retirement, weekly task (called by install.sh)
    prune_cargo_targets.py     # weekly cleanup of oversized Cargo dev builds
    check_prune_cargo_targets.py  # its checks (real cargo builds in a temp folder)
    check_merge_guard.py       # merge-guard regression checks
    check_tdd_guard.py         # tdd-guard regression checks
    check_pin_actions.py       # pin_actions regression checks
    pin_actions.py             # pins `uses:` to SHAs of the newest release >= 3 days old

~/.claude/
  settings.json                # managed keys merged from user/settings.json; the rest is Claude Code's
  CLAUDE.md                    # installed from user/CLAUDE.md
  commands/ agents/ hooks/     # live copies — synced from user/ (+ hook *.log output)

~/dev/prodkit/                  # optional — required for /spec-interview
~/dev/claude_research/permissions-mastery/
  interrogating-cc-logs.md     # notes on session-log schema
```

---

## Open / not-yet-done

Items from the new-project checklist and related automation ideas that have not been built:

### Hook / permissions

- **Red-before-green hook** — PostToolUse captures test-runner output, PreToolUse on source Write/Edit requires a recent failing test. v2 of the TDD enforcement story.

### Scaffold / per-language

- **Additional language bootstraps** — Rust, Python, TypeScript, Next.js, Tauri are built (including BDD runner wiring). Go, SvelteKit, and other stacks still need research + a `/bootstrap-<lang>` command + a `coding-standards-<lang>.md`. New language bootstraps should also wire the matching BDD runner (e.g. `godog` for Go, `@cucumber/cucumber` for SvelteKit).
- **`/feature` or `/tdd-feature` slash command** — structured new-feature entry that sequences behavior interview → gherkin → failing test → run-to-fail → implement → run-to-pass via TaskCreate.

### Meta

- **Always-current todo list** accessible without context regeneration — biggest open design question.

---

Last updated: 2026-07-11 (promoted to standalone repo; heliotrek CI/CD + workflow-rule port).
