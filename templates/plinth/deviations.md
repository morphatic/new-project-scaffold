# Deviations from the ecosystem standards

This repo follows the shared contract in `AGENTS.md` and the coding standards in `plinth/coding-standards-*.md`, synced from `new-project-scaffold` (version in `plinth/STANDARDS_VERSION`). Anything this repo does differently is recorded here, so the difference is a decision rather than drift. **Where this file and `AGENTS.md` disagree, this file wins for this repo.**

The standards sync (`tools/standards_sync.py`) reads one thing from this file mechanically: a line `sync-skip: <project path>` opts that file out of syncing entirely. That also hides the standard's future changes to the file, so add one only with Morgan's agreement, next to the reason. Everything else here is for whoever merges a sync or reads the weekday digest: keep a listed difference rather than reverting it.

## How to add a deviation

Propose it to Morgan with the reason; add a row only once he agrees. Keep each entry specific enough that an agent can apply it without asking. Project-specific *additions* to a coding standard (rules the shared standard doesn't cover, such as a domain-specific error model) also go here.

| Standard (file § section) | What this repo does instead | Why | Decided | Revisit |
| --- | --- | --- | --- | --- |
| *(none yet)* | | | | |
