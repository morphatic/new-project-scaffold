# Open Brain — Morgan's cross-project memory (applies to ALL projects)

Morgan's Open Brain MCP (`mcp__open-brain__*`, user-scoped, connected in every project) is the long-term, cross-project memory. Claude Code's own memory is project-scoped; anything with relevance beyond the current project belongs in Open Brain.

## Capture proactively — do not wait to be asked

Call `mcp__open-brain__capture_thought` on your own initiative whenever one of these surfaces:

1. **Working agreements** — feedback, preferences, or corrections from Morgan about how Claude Code should work with him, when they apply beyond the current project. Prefix the thought content with: `Claude Code working agreement:`
2. **Cross-project decisions and resources** — key decisions, tools, data sources, or references that future projects should know about. Prefix with the domain, e.g.: `Claude Code project resource (astrology):`
3. **Future project ideas** — ideas Morgan mentions mid-project that should be picked up later. Prefix with: `Future project idea:`

Rules for captures:
- Write each thought as a standalone statement that makes sense with zero conversation context; include the why.
- Keep captures high-signal. The MCP has no edit or delete tool, so a bad capture is permanent. When in doubt whether something is cross-project or project-local, keep it in project memory instead.
- Mention the capture to Morgan in your response so he knows it happened (one line is enough).

## Recall — be aware of standing agreements

At the start of substantive work in any project, run `mcp__open-brain__search_thoughts` for `"Claude Code working agreement"` and once for the project's domain (e.g. `"Claude Code project resource astrology"`), and honor what comes back.

## Before compaction / at session end

When a hook-injected reminder about compaction or session end fires, sweep the conversation for uncaptured items in the three categories above and capture them to Open Brain before the context is lost.

# Tooling gotchas (all projects, this machine)

- **Never inline a multi-line script in a Bash heredoc.** On this Windows/git-bash harness, heredoc bodies containing quotes, backslash escapes, or non-ASCII fail unpredictably with `unexpected EOF while looking for matching `''`` — even quoted (`<< 'EOF'`) ones. Write the script to a scratch file with the Write tool and run it (`python <file>`, `node <file>`). Short, quote-free heredocs (plain text, simple JSON) are fine.
