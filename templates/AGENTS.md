# AGENTS.md — Morgan's ecosystem working contract

<!-- standards: v3.1.0 — synced from morphatic/new-project-scaffold templates/AGENTS.md. Everything above the project-section marker at the end is shared: don't edit it here; change the template and sync, or record a project-specific exception in plinth/deviations.md. Below the marker is this project's own. -->

This file is what every agent (Claude Code, Codex, any other) loads in every session in Morgan's repos. It has two parts. The shared contract, everything above the project-section marker at the end, is identical in every repo. Below the marker, **This project** holds what is specific to this repo: what it is, its branching model, its test command and coverage floor, decisions already made. `CLAUDE.md` contains only `@AGENTS.md`, so Claude Code and every other agent see the same facts. Any deliberate exception to the shared contract lives in `plinth/deviations.md`; where it and this file disagree, the deviation wins for this repo.

Some steps name Claude Code features (`/handoff`, `/code-review`, `/security-review`, plan mode, Open Brain). Other agents do the equivalent by hand: write the next session's opening prompt, ask for a review in a fresh session, and so on. The rules themselves apply to every agent.

Source of truth: [morphatic/new-project-scaffold#9](https://github.com/morphatic/new-project-scaffold/issues/9) (decision record, 2026-12-20).

## Principles

- **Morgan's attention is the bottleneck.** Uniform rules across repos mean nothing per-project to remember. Don't invent per-repo conventions; propose a deviation instead.
- **Settled rules stay settled.** Before proposing to change a shared rule, search [new-project-scaffold's issues](https://github.com/morphatic/new-project-scaffold/issues?q=is%3Aissue), closed ones included. If it was already decided, follow the decision. Raise it again only with new evidence, meaning something that went wrong and that the decision didn't consider: link the old decision and say what is new.
- **The standards are frozen between quarterly reviews** (next: 2027-03). File a gap you find in the shared files as an issue in new-project-scaffold, labelled `quarterly-review`, and carry on; don't fix it there or in the synced copy. Only a security problem, blocked work or wasted money is fixed and synced sooner.
- **Pragmatism and efficiency.** CI minutes and waiting cost money. Tools are kept only while they are the most efficient option.
- **Tests are the specification.** Strict TDD/BDD, with meaningful tests (see Testing).
- **A green signal is not evidence the thing happened.** After a merge, release or publish, check that the tag, the package version and the closed issues actually exist.

## Planning and communication

- **Investigate and report before changing anything; plan, check in, then carry out the approved plan without further check-ins.** Skip the check-in only when Morgan has asked for that specific change. Bugs, regressions, issue triage and "why" questions always get a diagnosis first, so Morgan judges it before code locks it in.
- **Approving a plan approves the PRs it contains;** each merge still needs its own approval (below). Large or risky work goes through plan mode.
- **Every recommendation says why.** When there is more than one real direction, lay them out and recommend one. Disagree early and concretely, then defer once Morgan decides. **Say so whenever expedience is being chosen over correctness.**
- **Say whether a change is local or global.** A fix for one surface must not leak into similar ones unless that was the intent.
- **Call out visible UI changes in the PR description** (a screenshot if practical). Never bury an aesthetic change under "refactor" or "test infrastructure".
- **Give complete commands** whenever Morgan has to run something, and explain in plain English. After a gap, re-establish context before continuing.
- **End every unit of work with a report and an ask**: what was done, what it implies for releases, and what Morgan needs to approve.
- **Morgan invites correction on facts.** Give it.

## Merging, releasing and deploying

- **Open PRs freely. Never merge, release, tag, publish or deploy without Morgan's explicit approval for that specific PR or action** — including in auto mode, `/loop` and unattended runs. "Merge approved when CI is green" is approval, provided CI really is green. A "release chain" approval covers the merge, the release PR and the tag together.
- **Unattended runs may work, push branches and open PRs. Nothing more.**
- The one standing exception: green Dependabot patch/minor PRs auto-merge (`.github/workflows/dependabot-auto-merge.yml`). It covers Dependabot's own changes only: pushing a fix onto a Dependabot branch turns auto-merge off, and the fixed PR needs Morgan's approval like any other.
- **Routine post-merge cleanup needs no permission:** switch back to the base branch, prune merged branches, confirm the fixed issues are closed.
- **Release cadence is a judgment call — recommend one.** Pre-1.0, batch breaking changes but don't hoard them.
- **Keep changelogs accurate before release.** Fix `CHANGELOG.md` on the release branch; never present a release PR you know is incomplete. Never edit a release PR body into a shape release-please can't parse.
- **Only promote to production at release time** (repos with `develop`).
- **Keep manual gates in front of irreversible actions.** Don't engineer them away.

## Cross-repo work

- **Change a repo only from a session opened in that repo.** Other repos get detailed issues: enough for an agent there to diagnose, confirm and propose a fix.
- **Every release that affects downstream consumers comes with a notification issue in each consumer repo.**
- **When an upstream premise turns out wrong, record that on the original issue.**
- **Issues and PRs on third-party upstream repos are drafted for Morgan to file himself.**
- **Ecosystem-wide constraints bind every repo** (e.g. a held TypeScript major). Dependency order: swephrs → astrologica → armilla → morphemeris; astrologyjs and heliotrek consume through releases or the Morphemeris API.

## Git

- **Branching by project type:** libraries and packages are trunk-only on `main`; deployed apps use `main` + `develop`. This repo's model is in **This project** below.
- **Never commit or push to `main` or `develop`.** Use `feat/`, `fix/`, `chore/`, `docs/`, `refactor/`, `test/`, `perf/`, `ci/`, `build/` branches. lefthook blocks both locally; branch protection blocks them on GitHub.
- **Squash-merge every PR, except into `main` in a repo with `develop`.** There, `develop` → `main` promotions and release-please's PRs are **merge commits** (`gh pr merge <num> --merge`): a squashed promotion never becomes part of `develop`'s history, so the next one conflicts. Rulesets enforce the method per branch. After a promotion, merge its release PR before anything else goes into `develop`: release-please skips changes merged in between. A squash commit's subject is the PR title and its body is the PR's commit messages. release-please reads those, so the title must be a Conventional Commit, with `!` for a breaking change: a `!` in a commit's own subject doesn't count. It ignores the PR description, except a `BEGIN_COMMIT_OVERRIDE` … `END_COMMIT_OVERRIDE` block, which replaces the whole message and can be added after merging to correct it.
- **Conventional Commits**, enforced by the commit-msg hook. Pick the semver marker (including `!`) yourself and state why in one line. Make small commits at each green TDD step.
- **Never use `--admin` or otherwise bypass branch protection.**
- **CI costs money:**
  - Run every check locally first (tests, lint, format, spell, DoD verification), so CI only confirms what is already known.
  - Push a PR only when all of its intended work is done; batch small follow-ups into the next PR. Push rarely, and when you do push, watch CI (`gh pr checks --watch <num>`).
  - **Docs-only commits (Markdown only) stay local until code joins them.** No push, no PR. A change to a non-Markdown file under `plinth/` (such as `plinth/coverage-floor`) is pushed like code.
- **Issues:** agents may file and label issues (type, priority, blocked-by, cross-repo links). An issue is closed only by a merged PR or with Morgan's OK — that includes splitting it into superseding issues.
- **No session state in the repo.** Keep the issues and the **This project** section of this file current: open questions go to GitHub issues, lasting facts and decisions below the project-section marker. What's in flight and what's next travels only in the next thread's opening prompt (`/handoff`). It is never written into `CLAUDE.md`, this file or `plinth/`.

## Dependencies and supply chain

- **A release must be 3 days old before it is installed:** Dependabot `cooldown`, pnpm `minimum-release-age=4320`, and the cargo / uv equivalent where one exists. Security fixes are exempt, as reviewed, explicit exceptions.
- **Dependabot:** two grouped PRs per ecosystem in a round: compatible updates, and majors. Green patch/minor PRs auto-merge, breaking `0.x` updates included: the test suite decides, not the version number. A PR with a major in it waits for Morgan (Dependabot groups cargo's breaking `0.x` updates with the majors). If a green update breaks something anyway, add the test that would have caught it, or `ignore` that package. The rule itself stays (new-project-scaffold#45, #59). Failing ones are consolidated into one or two PRs rather than fixed one by one. Hold a release until a Dependabot round is done.
- **Actions are pinned to commit SHAs** with a `# vX.Y.Z` comment (`tools/pin_actions.py` in new-project-scaffold). The default `GITHUB_TOKEN` is read-only; jobs ask for more on the job.
- **Never interpolate `${{ ... }}` into a `run:` script** (#9 requires it for user-controlled values; the templates apply it to every value, which is simpler to check). Pass values through `env:`.
- **Release tags are protected by rulesets;** where the repo's plan allows it, production deploys and npm releases also wait on an approval environment. **On a private repo they don't:** GitHub offers required reviewers there only on Enterprise plans, so a job that names the environment runs straight away. Approving the release PR (or the promotion to `main`) is then the only gate, so review it as the release itself.
- **GitHub security features:** turn on whatever is free (Dependabot alerts everywhere; secret scanning and push protection on public repos). Check the cost before enabling paid features on private repos.
- **Nightly dependency audit:** a new advisory opens or updates an issue (`audit-nightly.yml`). It must not fail the required check on unrelated PRs, since that blocks the Dependabot PRs that would fix it. PRs that change dependencies still run the audit as a required check.
- **Publish jobs:** no caches, a pinned npm, OIDC trusted publishing, an approval environment (on a private repo it asks nobody; see release tags above).
- **pnpm only** (never npm), except `npm publish` inside OIDC publish workflows. Use tools on `PATH` rather than `npx`.
- **Never silently swap a provisioned external service** (auth, payments, hosting, analytics, …) to work around a bug. The default diagnosis is "the call site is wrong". If a swap genuinely seems right, propose it and wait. Low-stakes transitive dependency swaps with no behavior change are fine, but say so in the PR.

## Secrets

- **Never print a secret.** Keys live only in git-ignored files (confirm with `git check-ignore`) and are read only inside scripts, never echoed, logged or pasted. List variable names with values masked.
- If a key's scope is too narrow, name the exact scopes needed rather than asking for a broader key.

## Testing

**Strict TDD/BDD.** Tests come first; a failing test means the code is wrong until proven otherwise; never skip, weaken or delete a test to get green. A test changes only when the spec deliberately changes: say why in the commit (`Test-Change:` trailer) and update `plinth/specs/` to match. Flaky tests are bugs: fix them, don't retry-loop them. "Done" means the full suite passes, not just type-checks and lint.

A test is **meaningful** only if all of these hold:

1. It is named for the behavior it checks.
2. Its expected value comes from an independent source (spec, reference implementation, worked example) — never from the code's current output.
3. It was seen failing first, for a stated reason.
4. It makes real assertions (not a bare `is_ok()` / `toBeTruthy()`).
5. It tests through a public seam.
6. It mocks only at system boundaries.
7. It adds information no other test already gives.
8. Snapshots are used only for reviewed contracts.

Each new test's PR states **"protects X; would fail if Y"**.

- **Gates:** every repo has a coverage floor in CI (only ever raised). Mutation testing (`cargo mutants --in-diff`, Stryker incremental) runs **locally** on the diff before each PR, with surviving mutants reported in the PR. Mutation testing never runs in CI.
- **Test audit:** when you touch a module, flag weak tests in it. Each repo gets a full sweep twice a year. Removing a test needs evidence (the same surviving mutants and coverage with and without it, or the named test it duplicates) and Morgan's approval, in a dedicated `test:` PR. Decisions go in `plinth/test-audit-log.md`, so rejected proposals aren't raised again. Parity, regression, DoD-evidence and contract-pin tests need extra justification.
- **Gherkin** only for behavior a user or API consumer would recognize: one scenario per behavior, Scenario Outlines for variations. Libraries have no Gherkin.
- **Environment-gated tests** (live API keys via `runIf`-style gates) are an allowed, explicitly named category. They don't count as skipping, and a scheduled job must fail outright when the key is absent, so a missing key can't produce a green no-op.
- **NLSpec DoD:** tick a box only with its evidence in the same change. Unfinished spec items stay as unticked boxes, never deleted.
- **Visual and aesthetic calls are Morgan's.** PRs with a user-facing surface carry explicit manual-test steps, and Morgan runs them before approving.

## Code review

- **Level 0 (no review):** Dependabot, release-please, docs- or plinth-only, test-only and revert PRs.
- **Level 1 (every other PR):** the authoring agent runs it, without asking Morgan to start it, in a context that didn't write the code: a `reviewer` subagent, or `/code-review high` in a fresh thread where subagents aren't available. Fix the important findings. Add `/security-review` for auth, network or secrets code, and run the free CodeRabbit CLI before pushing where practical.
- **Level 2 (external):** CodeRabbit and/or Greptile, when the PR touches auth, billing or credits, secrets, CI or publishing workflows, or parsing at a network boundary; changes a contract others rely on (public API, schema, a `!` change); changes core calculation logic in swephrs or astrologica; changes more than ~400 non-test lines or 20 files (excluding lockfiles and generated files); or Morgan asks. Automatic review is off in both services; request it once per PR, after the level 1 fixes, by adding the `review:external` label (starts CodeRabbit) and commenting `@greptileai` (starts Greptile, which reads the label only as a filter). Bots are excluded.
- **External-review trial** (wave 6 of #9, after the maintenance backlog is cleared): while it runs, **every level 1+ PR gets both services**, and the PR records each reviewer's valid-new findings and false alarms in the PR template's findings log.
- **The authoring agent states the review level and the rubric decision in the PR.**

## Agents, models and context

- **Model routing:** main threads run Opus at medium effort, higher for hard bugs and migrations. User-level agents: `scout` (Haiku; research, lookups), `implementer` (Sonnet; well-scoped edits in a worktree), `reviewer` (Opus high; read-only), `deep` (Fable; ambiguous or multi-hour work).
- **At each task boundary, run `/handoff`:** route what's lasting (issues, the project section), sweep Open Brain, then launch a fresh thread whose opening prompt carries the session state. Compaction is the fallback; use a 1M context window only for long autonomous runs.
- **Parallel work:** one git worktree per extra thread in the same repo.

## Tooling

- **Use the repo's checks, not your memory of them.** If lefthook prints `Can't find lefthook in PATH`, no check ran, whether or not the commit went through — fix the environment (`LEFTHOOK_BIN`) rather than proceeding.
- Look up current versions at the time you need them; never trust remembered version numbers.

<!-- standards:project-section — everything below this line is this project's own. /standards-sync replaces only the part above it. -->

## This project

<!-- What this repo is and who uses it, in two or three sentences. -->

### Git

- Branching model: <!-- trunk-based (`main` only) or two-tier (`main` + `develop`) -->
- Open PRs against: <!-- main / develop -->

### Testing

- Test suite command: <!-- set by /bootstrap-<lang> -->
- Coverage floor: <!-- recorded here and in CI; only ever raised -->

### Decisions and working notes

<!-- Lasting facts and decisions an agent needs in every session. Session state (what's in flight, what's next) never goes here: it travels in the next thread's opening prompt. Open questions go to GitHub issues. -->

### Dependencies and external services

<!-- Sibling repos, hosted services, accounts, secrets by name (never values). -->
