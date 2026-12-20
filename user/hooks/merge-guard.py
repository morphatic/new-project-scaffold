#!/usr/bin/env python3
"""
merge-guard.py — Claude Code PreToolUse hook for Bash.

Enforces the standing rule from the standards v1 decision record
(morphatic/new-project-scaffold#9): never merge, release, tag, publish or
deploy without Morgan's explicit approval for that specific action —
including in auto mode, /loop and unattended runs.

It does not block. For a matching command it returns
`permissionDecision: "ask"`, which sends the call to the permission prompt
instead of the auto-mode classifier, so Morgan approves it himself. Because
`Bash(git *)` is allowed in settings, this hook is the gate on Claude's side
for git pushes; GitHub's branch protection is the backstop.

Guarded:
  - merges: `gh pr ... merge`, and `gh api` mutations of merges, refs and
    the GraphQL `mergePullRequest`
  - releases: `gh release create|edit|delete|upload`, `gh api` mutations of
    releases or tags
  - workflow runs: `gh workflow run`, `gh run rerun` (a workflow may release
    or deploy; the hook can't tell which)
  - publishes: `npm|pnpm|yarn|bun|cargo|uv|poetry publish` (flags allowed
    in between), `twine upload`
  - deploys: `wrangler ... deploy|publish`, `vercel --prod`,
    `vercel --target production`, `vercel promote`, `convex deploy`, and any
    package-manager script whose name contains deploy, release or publish
  - git pushes of tags (`--tags`, `--follow-tags`, refs/tags/..., anything
    shaped like a version such as v1.2.3 or core-v0.5.0), `--mirror`,
    `--all`, and any push to main/develop: explicit refspec, `HEAD`/`@`, or
    a bare push while main/develop is checked out — in the payload cwd, the
    last `cd <dir>`, or `git -C <dir>`.

Matching is deliberately loose: a false positive costs one prompt, a false
negative costs an unapproved release. Text inside quoted strings (a commit
message mentioning `gh pr merge`) prompts too. As a last resort, any segment
that mentions both `git ... push` and the word main or develop prompts.

This binds Claude only. Each scaffolded project's lefthook pre-push hook
refuses pushes from a checked-out main/develop for every agent and human,
but it does not inspect refspecs; branch protection on GitHub covers those.

Never fails closed on its own errors: an exception exits 0 silently.
Check: python3 tools/check_merge_guard.py
"""

# cspell:ignore bvercel bconvex bwrangler btwine nohup

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys

PROTECTED = {"main", "develop"}
SEG = r"[^;&|\n]*"  # "the rest of this shell segment"

# Whole-text patterns, run against the command and every `bash -c` body.
PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(rf"\bgh\b{SEG}\bpr\b{SEG}\bmerge\b"), "merges a pull request"),
    (re.compile(r"\bmergePullRequest\b"), "merges a pull request via GraphQL"),
    (re.compile(rf"\bgh\b{SEG}\brelease\b{SEG}\b(create|edit|delete|upload)\b"), "changes a GitHub release"),
    (re.compile(rf"\bgh\b{SEG}\bworkflow\s+run\b"), "runs a workflow (it may release or deploy)"),
    (re.compile(rf"\bgh\b{SEG}\brun\s+rerun\b"), "re-runs a workflow (it may release or deploy)"),
    (re.compile(rf"\b(npm|pnpm|yarn|bun|cargo|uv|poetry)\b{SEG}\bpublish\b"), "publishes a package"),
    (re.compile(r"\btwine\s+upload\b"), "publishes a package"),
    (re.compile(rf"\bwrangler\b{SEG}\b(deploy|publish)\b"), "deploys a Cloudflare Worker"),
    (re.compile(rf"\bvercel\b{SEG}(--prod\b|--target[= ]production\b|\bpromote\b)"), "deploys to Vercel production"),
    (re.compile(rf"\bconvex\b{SEG}\bdeploy\b"), "deploys Convex"),
    (
        re.compile(rf"\b(npm|pnpm|yarn|bun)\b{SEG}\s(run\s+)?[\w:.@/-]*(deploy|release|publish)[\w:.-]*"),
        "runs a deploy/release/publish script",
    ),
]

GH_API = re.compile(rf"\bgh\s+api\b{SEG}")
GH_API_MUTATION = re.compile(r"(-X|--method)[ =]?\s*(POST|PUT|PATCH|DELETE)\b|\s(-f|-F|--field|--raw-field|--input)\b", re.I)
GH_API_SENSITIVE = re.compile(r"/merges?\b|/git/refs\b|/releases\b|/git/tags\b")

PUSH_FALLBACK = re.compile(rf"\bgit\b{SEG}\bpush\b")
PROTECTED_WORD = re.compile(r"(?<![\w/.-])(main|develop)(?![\w.-])")
TAG_LIKE = re.compile(r"(^|refs/tags/|[-/@])v?\d+\.\d+")

SPLIT = re.compile(r"&&|\|\||[;|\n&(){}]")
WRAPPERS = {"time", "command", "nohup", "exec", "sudo", "env", "xargs", "then", "do", "else", "!", "builtin"}
GIT_OPTS_WITH_VALUE = {"-c", "--git-dir", "--work-tree", "--namespace"}
SHELL_C = re.compile(r"""\b(?:bash|sh|zsh)\s+(?:-\w*\s+)*-c\s+(?:'([^']*)'|"((?:[^"\\]|\\.)*)")""")
EVAL = re.compile(r"""\beval\s+(?:'([^']*)'|"((?:[^"\\]|\\.)*)")""")


def bodies(command: str, depth: int = 0) -> list[str]:
    """The command plus the bodies of any `bash -c '...'` / `eval "..."`, recursively."""
    out = [command]
    if depth > 3:
        return out
    for rx in (SHELL_C, EVAL):
        for m in rx.finditer(command):
            inner = m.group(1) if m.group(1) is not None else m.group(2)
            out.extend(bodies(inner, depth + 1))
    return out


def tokens_of(segment: str) -> list[str]:
    try:
        toks = shlex.split(segment, posix=True)
    except ValueError:
        toks = segment.split()
    i = 0
    while i < len(toks) and (toks[i] in WRAPPERS or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", toks[i])):
        i += 1
    return toks[i:]


def program(tok: str) -> str:
    base = re.split(r"[\\/]", tok)[-1].lower()
    return base[:-4] if base.endswith(".exe") else base


def current_branch(cwd: str | None) -> str | None:
    try:
        out = subprocess.run(
            ["git", "symbolic-ref", "--quiet", "--short", "HEAD"],
            cwd=cwd or None,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return out.stdout.strip() or None


def resolve_dir(base: str | None, target: str) -> str:
    target = os.path.expanduser(target)
    if os.path.isabs(target) or re.match(r"^[A-Za-z]:[\\/]", target) or target.startswith("/"):
        return target
    return os.path.join(base or os.getcwd(), target)


def push_reason(args: list[str], cwd: str | None) -> str | None:
    flags = [a for a in args if a.startswith("-")]
    positional = [a for a in args if not a.startswith("-")]
    for f in flags:
        if f in ("--tags", "--follow-tags"):
            return "pushes tags"
        if f in ("--mirror", "--all"):
            return f"pushes with {f}"
    refspecs = positional[1:]  # positional[0] is the remote
    for spec in refspecs:
        dst = spec.lstrip("+").split(":")[-1]
        if dst in ("HEAD", "@"):
            dst = current_branch(cwd) or dst
        dst_short = dst.removeprefix("refs/heads/")
        if dst_short in PROTECTED:
            return f"pushes to {dst_short}"
        if TAG_LIKE.search(dst):
            return f"pushes {dst}, which looks like a release tag"
    if not refspecs:
        branch = current_branch(cwd)
        if branch in PROTECTED:
            return f"pushes the checked-out {branch} branch"
    return None


def git_push_reasons(text: str, cwd: str | None) -> list[str]:
    reasons: list[str] = []
    for raw in SPLIT.split(text):
        toks = tokens_of(raw)
        if not toks:
            continue
        prog = program(toks[0])
        if prog == "cd" and len(toks) > 1:
            cwd = resolve_dir(cwd, toks[1])
            continue
        if prog != "git":
            continue
        i, git_dir = 1, cwd
        while i < len(toks) and toks[i].startswith("-"):
            if toks[i] == "-C" and i + 1 < len(toks):
                git_dir = resolve_dir(cwd, toks[i + 1])
                i += 2
            elif toks[i] in GIT_OPTS_WITH_VALUE:
                i += 2
            else:
                i += 1
        if i < len(toks) and toks[i] == "push":
            why = push_reason(toks[i + 1 :], git_dir)
            if why:
                reasons.append(why)
            elif PROTECTED_WORD.search(raw):
                reasons.append("is a git push that mentions main or develop")
    return reasons


def reasons_for(command: str, cwd: str | None) -> list[str]:
    reasons: list[str] = []
    for text in bodies(command):
        reasons += [why for pat, why in PATTERNS if pat.search(text)]
        for m in GH_API.finditer(text):
            call = m.group(0)
            if GH_API_MUTATION.search(call) and GH_API_SENSITIVE.search(call):
                reasons.append("changes merges, refs or releases via the GitHub API")
        reasons += git_push_reasons(text, cwd)
        # Last resort for shapes the parser can't see through.
        for seg in re.split(r"&&|\|\||[;\n]", text):
            if PUSH_FALLBACK.search(seg) and PROTECTED_WORD.search(seg):
                reasons.append("is a git push that mentions main or develop")
    return list(dict.fromkeys(reasons))


def main() -> None:
    try:
        # Bytes, decoded explicitly: hooks run under whatever `python3` is on
        # PATH, and a cp1252 default would choke on non-ASCII and fail open.
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
        if payload.get("tool_name") != "Bash":
            sys.exit(0)
        command = (payload.get("tool_input") or {}).get("command") or ""
        reasons = reasons_for(command, payload.get("cwd"))
    except Exception:  # noqa: BLE001 — a broken guard must not wedge Bash
        sys.exit(0)
    if not reasons:
        sys.exit(0)
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "ask",
                    "permissionDecisionReason": (
                        "merge-guard: this command "
                        + "; ".join(reasons)
                        + ". Merges, releases, tags, publishes and deploys need "
                        "Morgan's explicit approval for this specific action."
                    ),
                }
            }
        )
    )
    sys.exit(0)


if __name__ == "__main__":
    main()
