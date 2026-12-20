#!/usr/bin/env python3
"""
merge-guard.py — Claude Code PreToolUse hook for Bash.

Enforces the standing rule from the standards v1 decision record
(morphatic/new-project-scaffold#9): never merge, release, tag, publish or
deploy without Morgan's explicit approval for that specific action —
including in auto mode, /loop and unattended runs.

It does not block. For a matching command it returns
`permissionDecision: "ask"`, which sends the call to the permission prompt
instead of the auto-mode classifier, so Morgan approves it himself.

Guarded:
  - gh pr merge                        (and `gh api .../pulls/N/merge`)
  - gh release create|edit|delete|upload
  - npm|pnpm|yarn|cargo|uv publish
  - git push of tags (--tags, --follow-tags, refs/tags/..., vX.Y.Z), --mirror,
    --all, or any push to main/develop (explicit refspec, or a bare push
    while main/develop is checked out)
  - deploys: wrangler deploy|publish, vercel --prod / vercel deploy --prod,
    convex deploy

Matching is deliberately loose: a false positive costs one prompt, a false
negative costs an unapproved release. Phrases inside quoted strings (e.g. a
commit message mentioning `gh pr merge`) will prompt too.

This is a Claude Code hook, so it binds Claude only. The matching rules for
protected branches are mirrored in each project's lefthook pre-push hook,
which binds every agent and human.

Never fails closed on its own errors: an exception exits 0 silently.
Check: python3 tools/check_merge_guard.py
"""

# cspell:ignore bvercel
from __future__ import annotations

import json
import re
import shlex
import subprocess
import sys

PROTECTED = {"main", "develop"}

# Whole-command patterns. Run against the raw command text so they also see
# inside `bash -c '...'`, `$(...)` and similar wrappers.
PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bgh\s+pr\s+merge\b"), "merges a pull request"),
    (re.compile(r"\bgh\s+api\b[^\n]*/pulls/\d+/merge\b"), "merges a pull request via the API"),
    (re.compile(r"\bgh\s+release\s+(create|edit|delete|upload)\b"), "changes a GitHub release"),
    (re.compile(r"\b(npm|pnpm|yarn|cargo|uv)\s+publish\b"), "publishes a package"),
    (re.compile(r"\bwrangler\s+(deploy|publish)\b"), "deploys a Cloudflare Worker"),
    (re.compile(r"\bvercel\b[^\n|;&]*--prod\b"), "deploys to Vercel production"),
    (re.compile(r"\bconvex\s+deploy\b"), "deploys Convex"),
]

# git global options that take a separate value argument.
GIT_OPTS_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace"}
SEGMENT_SPLIT = re.compile(r"&&|\|\||[;|\n]")
TAG_LIKE = re.compile(r"^(refs/tags/|v\d+(\.\d+)*([-+].*)?$)")


def push_args(tokens: list[str]) -> list[str] | None:
    """If tokens are a `git ... push ...` command, return the args after `push`."""
    # Skip leading VAR=value assignments.
    i = 0
    while i < len(tokens) and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tokens[i]):
        i += 1
    if i >= len(tokens) or tokens[i] not in ("git", "git.exe"):
        return None
    i += 1
    while i < len(tokens) and tokens[i].startswith("-"):
        opt = tokens[i]
        i += 2 if opt in GIT_OPTS_WITH_VALUE else 1
    if i < len(tokens) and tokens[i] == "push":
        return tokens[i + 1 :]
    return None


def current_branch(cwd: str | None) -> str | None:
    try:
        out = subprocess.run(
            ["git", "symbolic-ref", "--quiet", "--short", "HEAD"],
            cwd=cwd or None,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None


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
        dst_short = dst.removeprefix("refs/heads/")
        if dst_short in PROTECTED:
            return f"pushes to {dst_short}"
        if TAG_LIKE.match(dst):
            return f"pushes tag {dst}"
    if not refspecs:
        branch = current_branch(cwd)
        if branch in PROTECTED:
            return f"pushes the checked-out {branch} branch"
    return None


def reasons_for(command: str, cwd: str | None) -> list[str]:
    reasons = [why for pat, why in PATTERNS if pat.search(command)]
    for segment in SEGMENT_SPLIT.split(command):
        try:
            tokens = shlex.split(segment, posix=True)
        except ValueError:
            tokens = segment.split()
        args = push_args(tokens)
        if args is not None:
            why = push_reason(args, cwd)
            if why:
                reasons.append(why)
    return list(dict.fromkeys(reasons))


def main() -> None:
    try:
        payload = json.load(sys.stdin)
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
