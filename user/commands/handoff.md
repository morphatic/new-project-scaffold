---
description: Task-boundary ritual — route what's lasting, sweep Open Brain, and launch the next task in a fresh thread
---

# /handoff

Run this at every task boundary (standards v1, morphatic/new-project-scaffold#9): when a unit of work is done, or before switching to unrelated work. The next task starts in a **fresh thread** whose opening prompt carries the session state, instead of a lossy compaction summary. Compaction is only the fallback.

Optional argument: `$ARGUMENTS` — a note from Morgan about what comes next.

## 1. Route what's lasting; write nothing ephemeral into the repo

Session state (what just happened, what's in flight, what's next) is stale within hours. It never goes into `CLAUDE.md`, `AGENTS.md` or `plinth/` (morphatic/new-project-scaffold#21). `CLAUDE.md` and `AGENTS.md` load into every session and subagent, a status note can't be committed on `main`, and "awaiting Morgan's approval" lines end up in public history. Route each item from this thread to one place:

| Content | Where it goes |
| --- | --- |
| What just happened, what's next, uncommitted work to carry over | **The new thread's opening prompt only** (step 3) |
| Open questions for Morgan | A GitHub issue: comment on the one it belongs to, or file a new one, so any agent finds it with `gh issue list` |
| Decisions Morgan made in this thread | Where the decision applies: the spec, `plinth/deviations.md` (an exception to the shared contract), a runbook; a lasting rule about how this project works goes in the `AGENTS.md` project section |
| Lasting project facts | The **This project** section of `AGENTS.md`, below the project-section marker |

The issue comments and file edits are real changes. Commit file edits with the work they belong to on the current feature branch. On `main` or `develop`, commits are refused: leave the edits uncommitted and list them in the opening prompt, so the next thread carries them onto its branch.

If the repo still has an old status note (a `## Current state` section in `CLAUDE.md`, or `plinth/planning/STATUS.md`), retire it now: lasting facts go to the `AGENTS.md` project section, open questions to issues, and the rest into the opening prompt. Then delete the note.

## 2. Sweep Open Brain

Sweep the whole conversation for uncaptured items in the three categories from `~/.claude/CLAUDE.md` (working agreements, cross-project decisions and resources, future project ideas). Capture each with `mcp__open-brain__capture_thought`. If there are none, say so.

## 3. Hand over

Write the opening prompt for the next thread. The new thread sees nothing of this one, so the prompt must stand alone. Keep it short:

- **Done:** what this thread finished, with PR and issue numbers.
- **In flight:** open branches and PRs and their exact state (CI, review findings, waiting on Morgan's approval).
- **Decided here:** anything Morgan decided in this thread that step 1 didn't record anywhere.
- **Carry over:** uncommitted files the next thread must take onto its branch, if any.
- **Next:** the next concrete step, plus `$ARGUMENTS` if given.
- **How to start:** "Run the Open Brain recall and read `AGENTS.md` first. If Morgan has already approved the next step, go ahead with it; otherwise present it and wait for his decision."

Then hand over:

- **In T3 Code** (the `mcp__t3-code__t3_thread_launch` and `mcp__t3-code__t3_thread_organize` tools exist; load them with ToolSearch if they are deferred):
  1. Call `t3_thread_launch` with a short `title` for the next task and the prompt as `message`. Leave the project and workspace at their defaults: the new thread opens in the same project checkout, so uncommitted files are still there.
  2. Call `t3_thread_organize` with `action: "settle"` and no `threadId`, which settles this thread.
  3. End with a two-line report (what was done, what is waiting on Morgan) and the new thread's `link`, verbatim.

  If the launch fails, say why and fall back to the manual handover below.
- **Anywhere else** (plain Claude Code CLI, other harnesses): end with the two-line report and the prompt in a fenced block, ready to paste. Say plainly that the handover is manual here: Morgan starts a fresh session and pastes the prompt.

Never write the prompt to a file in the repo.
