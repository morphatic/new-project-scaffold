# Quarterly standards review

Standards v1 (#9): the ecosystem standards in this repo are reviewed every quarter. An agent prepares one PR here; Morgan approves it. **Between reviews the standards are frozen** (Morgan, 2026-12-27, after five rounds in a week, each finding the next round's gaps): nothing under `templates/` that projects receive is merged. Findings wait as issues labelled `quarterly-review`. Three things don't wait, and go in immediately with the same steps for the affected part: a security problem, blocked work, and wasted money. The digest files a sync issue in every repo as soon as a synced template changes on `main`, so merging one starts a round.

Run it from a thread opened in this repo. Next reviews: 2027-03, 2027-06, 2027-09, 2027-12.

## 1. Gather (read-only)

- [ ] **Languages and tools:** current stable versions and breaking changes since the last review for Node LTS, pnpm, TypeScript (and the `typescript-eslint` supported range — the TS 7 hold), ESLint, Rust stable and edition, Python, uv, ruff, mypy, lefthook, cspell, markdownlint-cli, release-please. Primary sources only (release notes, changelogs, registry metadata).
- [ ] **GitHub Actions:** `python3 tools/pin_actions.py --check templates/github/workflows/*.yml user/commands/*.md`. For every major bump it reports, read the release notes for removed or changed inputs that the templates use.
- [ ] **Security:** GitHub advisories affecting the templates' tools and actions; changes to GitHub's Actions security features (SHA-pinning enforcement, token defaults, rulesets).
- [ ] **Claude Code and models:** Claude release notes since the last review — new or deprecated settings keys, hook contract changes, model releases. Propose a `user/settings.json` patch and any model-routing change for the agents in `user/agents/`.
- [ ] **Findings:** the open issues labelled `quarterly-review`. Close the ones not worth a rule or a line of code.
- [ ] **Practice:** the maintenance digests and `plinth/deviations.md` across the repos. A deviation that several repos share is a candidate for the standard; a standard that most repos deviate from is a candidate for change.

## 2. Propose (one PR in this repo)

- [ ] Template and standards changes, each with its reason and source.
- [ ] Refresh the pins: `python3 tools/pin_actions.py templates/github/workflows/*.yml user/commands/*.md`.
- [ ] Bump `templates/plinth/STANDARDS_VERSION` (major: a rule changes meaning or is removed; minor: a rule is added; patch: wording, pins, versions) and the marker comment at the top of `templates/AGENTS.md`.
- [ ] Smoke-test a real scaffold (see `CLAUDE.md`) and run `actionlint` on its workflows (`uvx --from actionlint-py actionlint`).
- [ ] PR description: what changed, why, which repos need the sync, and anything that needs a manual port beyond the sync.

## 3. After Morgan approves and merges

- [ ] `bash install.sh` for any `user/` change.
- [ ] The weekday digest flags repos whose `plinth/STANDARDS_VERSION` is behind and files a sync issue in each (it never changes a repo itself). The sync PR is opened from a thread in that repo, per AGENTS.md § Cross-repo work.
- [ ] Note the review's date and outcome below.

## Log

| Quarter | Standards version | PR | Notes |
| --- | --- | --- | --- |
| 2026-Q4 | 1.0.0 | #10 / #11 | Standards v1 introduced (#9). |
| 2026-Q4 (off-cycle) | 2.0.0 | #24–#31 | Fixes from the first two syncs (#19–#23). Major because two rules changed meaning: project facts live in the `AGENTS.md` project section instead of `CLAUDE.md`, and session state no longer goes into the repo. |
| 2026-Q4 (off-cycle) | 2.1.0 | #35–#48 | Fixes from the remaining v2 syncs (#38, #42–#45). Minor because a rule was added: Dependabot opens at most two PRs per ecosystem in a round, compatible and breaking. The approval-environment wording was corrected (private repos get no approval prompt); the rule itself is unchanged. |
| 2026-Q4 (off-cycle) | 3.0.0 | #57, #60–#62 | Fixes from the 2.1.0 syncs (#50–#59). Major because a rule changed meaning: two-tier repos promote `develop` to `main` with merge commits instead of squashes, because squashed promotions blocked each other. Trunk-only repos are unaffected. New rules: settled rules are reopened only with new evidence, and breaking `0.x` updates auto-merge on green (decided in #45, now in the contract). Also new: debug-info settings for Rust dev builds. |
| 2026-Q4 (off-cycle) | 3.0.1 | #66–#68 | Fixes from a security review and the astrologyjs sync (#63–#65); no rule changes. The push hook reads the push's destination, so `git push origin HEAD:main` is refused, a new project's first push is no longer refused, and lefthook no longer skips the hook when the checked-out branch is already pushed. Dependabot auto-merge is tied to the commit the run checked. test-tamper compares decimal places the right way round and catches more ways to stop a test. Squash commits always take the PR title. `lefthook.yml` and `dependabot-auto-merge.yml` are merged by hand in each repo, and `setup-github.sh` needs a re-run. |
| 2026-Q4 (off-cycle) | 3.0.2 | #71 | Fixes the pre-push checks (#70); no rule changes. The test and docs-only checks now run whichever branch is checked out; lefthook used to skip them when that branch was already pushed. Pushing a branch that isn't checked out is refused, because the tests would run on the wrong files. A hook that can't find lefthook now fails instead of letting the commit through. `lefthook.yml` is merged by hand in each repo, followed by `lefthook install` in each clone. |
| 2026-Q4 (off-cycle) | 3.1.0 | #79 | Last fixes before the external-review trial (#73, #76, #77). One new rule: the standards are frozen between quarterly reviews. test-tamper sees the bound of an assert that rustfmt wrapped. The authoring agent runs the level 1 review itself, with a `reviewer` subagent. CodeRabbit reviews a PR once instead of on every push, and Greptile is pinned to its cheapest tier. Every changed file is copied by `apply`: no hand merges, no workflow changes, no `setup-github.sh` re-run. |
