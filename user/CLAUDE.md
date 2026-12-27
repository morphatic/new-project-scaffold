# Morgan's global Claude Code instructions (all projects)

Versioned in `~/dev/new-project-scaffold/user/CLAUDE.md` and installed by `install.sh`. Edit it there, never here.

## Open Brain — Morgan's cross-project memory (applies to ALL projects)

Morgan's Open Brain MCP (`mcp__open-brain__*`, user-scoped, connected in every project) is the long-term, cross-project memory. Claude Code's own memory is project-scoped; anything with relevance beyond the current project belongs in Open Brain.

### Capture proactively — do not wait to be asked

Call `mcp__open-brain__capture_thought` on your own initiative whenever one of these surfaces:

1. **Working agreements** — feedback, preferences, or corrections from Morgan about how Claude Code should work with him, when they apply beyond the current project. Prefix the thought content with: `Claude Code working agreement:`
2. **Cross-project decisions and resources** — key decisions, tools, data sources, or references that future projects should know about. Prefix with the domain, e.g.: `Claude Code project resource (astrology):`
3. **Future project ideas** — ideas Morgan mentions mid-project that should be picked up later. Prefix with: `Future project idea:`

Rules for captures:

- Write each thought as a standalone statement that makes sense with zero conversation context; include the why.
- Keep captures high-signal. The MCP has no edit or delete tool, so a bad capture is permanent. When in doubt whether something is cross-project or project-local, keep it in project memory instead.
- Mention the capture to Morgan in your response so he knows it happened (one line is enough).

### Recall — be aware of standing agreements

At the start of substantive work in any project, run `mcp__open-brain__search_thoughts` for `"Claude Code working agreement"` and once for the project's domain (e.g. `"Claude Code project resource astrology"`), and honor what comes back.

### At each task boundary — handoff, sweep, fresh thread

When a unit of work is done (or before switching to unrelated work), run `/handoff`. It routes what's lasting to its home (open questions to GitHub issues, project facts and decisions to the project section of the repo's `AGENTS.md`), sweeps the conversation for uncaptured items in the three categories above, and launches a fresh thread whose opening prompt carries the session state. Session state is never written into the repo. Running it is a standard closing step of every task, not optional. Compaction is only the fallback; don't rely on it.

When a hook-injected Open Brain reminder fires (before `/compact`, or when a thread has grown long), do the sweep right away, and suggest `/handoff` once the current step is done.

## Tooling gotchas (all projects, this machine)

- **Python prints UTF-8 only because `PYTHONUTF8=1` is set** (in `~/.claude/settings.json` `env`). Without it, Python on this machine writes to the console as cp1252 and crashes with `UnicodeEncodeError` on characters such as `✓` or `—`. If you see that error, the variable is missing from the environment the command ran in.
- **lefthook's git hooks need `LEFTHOOK_BIN`.** pnpm installs `lefthook` as a shell shim, which lefthook's generated hook scripts can't find on their own. `install.sh` sets `LEFTHOOK_BIN` in `~/.claude/settings.json` `env`. Without it, every commit prints `Can't find lefthook in PATH`. In a repo on standards 3.0.2 or later the commit then fails; in an older one it **skips the hooks silently**. Treat that message as a broken gate, not noise.
