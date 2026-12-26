---
description: Task-boundary ritual — write the handoff note, sweep Open Brain, and hand over to a fresh thread
---

# /handoff

Run this at every task boundary (standards v1, morphatic/new-project-scaffold#9): when a unit of work is done, or before switching to unrelated work. It replaces "compact at 50–70%": the next task starts in a **fresh thread** with a short, current handoff note instead of a lossy compaction summary. Compaction is only the fallback.

Optional argument: `$ARGUMENTS` — a note from Morgan about what comes next.

## 1. Write the handoff note

Update the repo's status file. Use the first of these that exists:

1. a `## Current state` (or similarly named status) section in the repo's `CLAUDE.md`
2. a status doc under `plinth/` (e.g. `plinth/planning/STATUS.md`)
3. otherwise create `plinth/planning/STATUS.md`

Rewrite the section so it is **current**, not appended to — stale state sections have misled agents before. Keep it short:

- **Done** — what this task finished, with PR and issue numbers.
- **In flight** — open branches and PRs and their exact state: CI, review findings, waiting on Morgan's approval.
- **Next** — the next concrete step, and anything blocked (and on what).
- **Open questions** — decisions only Morgan can make.

The note is a docs-only change, and docs-only commits stay local until code joins them:

- **On a feature branch:** commit it there, so it rides along with that branch's code. Don't push just for the note.
- **On `main` or `develop`** (e.g. right after a merge): **don't commit.** Those branches refuse commits (lefthook's `no-commit-on-protected`). Leave the note uncommitted; `git switch -c <next-branch>` carries it into the next task's branch, where it gets committed with that work.

## 2. Sweep Open Brain

Sweep the whole conversation for uncaptured items in the three categories from `~/.claude/CLAUDE.md` (working agreements, cross-project decisions and resources, future project ideas). Capture each with `mcp__open-brain__capture_thought`. If there are none, say so.

## 3. Hand over

End with:

- a two-line report of what was done and what is waiting on Morgan
- a ready-to-paste opening prompt for the fresh thread, of the form "Continue from the handoff note in `<path>`: <next step>", including `$ARGUMENTS` if given

Then tell Morgan it is safe to close this thread and start the next one.
