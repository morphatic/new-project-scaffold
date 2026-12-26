#!/usr/bin/env python3
"""
merge-guard.py — Claude Code PreToolUse hook for Bash and MCP merge tools.

Enforces the standing rule from the standards v1 decision record
(morphatic/new-project-scaffold#9): never merge, release, tag, publish or
deploy without Morgan's explicit approval for that specific action —
including in auto mode, /loop and unattended runs.

It does not block. For a matching command it returns
`permissionDecision: "ask"`, which sends the call to the permission prompt
instead of the auto-mode classifier, so Morgan approves it himself. Because
`Bash(git *)` is allowed in settings, this hook is the gate on Claude's side
for git pushes; GitHub's branch protection is the backstop.

An approval Morgan has already given counts (#22). If the call is a merge
and nothing else, and Morgan's most recent genuine message clearly approves
merging ("merge approved", "ok to merge", "go ahead with the merge", "merge
it"), the hook returns "allow" instead: a second prompt right after an
explicit approval costs his attention and adds no safety. The rules:
  - Only his latest genuine message counts. Tool output, injected
    <system-reminder> text, <pasted_content> and messages other agents
    relay through T3 Code are not Morgan, and are skipped or stripped.
  - A question ("ok to merge?") or a negation in the same sentence ("don't
    merge yet", "merge approved once CI is green") is not an approval.
  - One approval covers ONE merge. The message is recorded as used next to
    the transcript, so a second merge in the same turn prompts again.
  - No PR number has to match (Morgan's call, 2026-12-26).
  - Releases, tags, publishes, deploys, workflow runs, `--admin` merges and
    stacked merges prompt every time.
  - If the transcript can't be read, the hook prompts.

MCP merge tools (T3 Code's `pull_request_merge`, a GitHub MCP server's
`merge_pull_request`) are registered with their own matcher in settings and
handled the same way as `gh pr merge`.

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

Never fails closed on its own errors while reading a Bash command: an
exception there exits 0 silently. An MCP merge tool, or an error while
reading the approval, prompts instead.
Check: python3 tools/check_merge_guard.py
"""

# cspell:ignore bvercel bconvex bwrangler btwine nohup bmerg bapprov doesn Sidechain

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import subprocess
import sys

PROTECTED = {"main", "develop"}

# --- approvals -----------------------------------------------------------
MERGE_REASONS = {"merges a pull request", "merges a pull request via GraphQL", "merges a pull request with an MCP tool"}
MCP_MERGE_TOOL = re.compile(r"^mcp__.*merge", re.I)
# Not Morgan: text other agents relay into this thread, and material the
# harness injects or he pastes.
RELAYED = re.compile(r"^\s*\[T3 Code: the agent in T3 thread\b", re.I)
STRIP_BLOCKS = re.compile(
    r"<(system-reminder|pasted_content|task-notification|local-command-stdout|local-command-stderr"
    r"|command-name|command-message|command-args|user-prompt-submit-hook)\b[^>]*>.*?</\1>",
    re.S | re.I,
)
APPROVE = [
    re.compile(p, re.I)
    for p in (
        # "merge approved", "#48 merge ok", "merge of #48 approved", "merge is a go"
        r"\bmerge(\s+(of\s+)?(pr\s*)?(#?\d+|it|this|that))?\s+(is\s+)?(approved|ok|okay|ok'?d|good\s+to\s+go|a\s+go)\b",
        r"\b(ok|okay|good|fine|clear|cleared|safe|free|approved|ready)\s+(for\s+(the\s+)?merge|to\s+merge)\b",
        r"\bgo\s+ahead\b[\w#\s,]{0,30}\bmerg",
        r"\b(you\s+(can|may)|feel\s+free\s+to|please|pls)\s+merge\b",
        r"\bapprov(e|ed|al)\b[\w#\s]{0,30}\bmerg",
        r"^\s*(ok(ay)?|yes|yep|sure|great|good|thanks)?[,!\s]*(go\s+ahead\s+and\s+)?(squash[-\s]?)?merge(\s+(it|this|that|them|the\s+pr|pr|now|away|#?\d+|both|all))*\s*[.!]*\s*$",
        r"\bship\s+it\b",
        r"\blgtm\b[\w#\s,]{0,20}\bmerge\b",
    )
]
NEGATION = re.compile(
    r"\b(don'?t|do\s+not|doesn'?t|not|never|wait|hold(\s+off)?|stop|until|unless|before|once|if|after|yet|later)\b|n't\b",
    re.I,
)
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


def message_text(entry: dict) -> str | None:
    """The text Morgan typed, or None if this entry isn't a genuine message."""
    if entry.get("type") != "user" or entry.get("isMeta") or entry.get("isSidechain") or entry.get("isCompactSummary"):
        return None
    content = (entry.get("message") or {}).get("content")
    if isinstance(content, str):
        text = content
    elif isinstance(content, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
            return None
        text = "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    else:
        return None
    if RELAYED.search(text):
        return None
    text = STRIP_BLOCKS.sub(" ", text).strip()
    return text or None


def latest_message(transcript_path: str) -> tuple[str, str] | None:
    """(id, text) of Morgan's most recent genuine message."""
    latest = None
    with open(transcript_path, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            text = message_text(entry) if isinstance(entry, dict) else None
            if text is not None:
                latest = (str(entry.get("uuid") or entry.get("timestamp") or hashlib.sha256(text.encode()).hexdigest()), text)
    return latest


def approves_merge(text: str) -> bool:
    for sentence in re.findall(r"[^.!?\n]+[.!?]*", text):
        if sentence.rstrip().endswith("?") or NEGATION.search(sentence):
            continue
        if any(p.search(sentence.strip()) for p in APPROVE):
            return True
    return False


def used_file(transcript_path: str) -> str:
    return transcript_path + ".merge-guard-used"


def approval_for(transcript_path: str | None) -> str | None:
    """The id of an unused merge approval in Morgan's latest message."""
    if not transcript_path or not os.path.isfile(transcript_path):
        return None
    msg = latest_message(transcript_path)
    if not msg or not approves_merge(msg[1]):
        return None
    try:
        with open(used_file(transcript_path), encoding="utf-8") as f:
            if msg[0] in f.read().split():
                return None
    except FileNotFoundError:
        pass
    return msg[0]


def mark_used(transcript_path: str, msg_id: str) -> None:
    with open(used_file(transcript_path), "a", encoding="utf-8") as f:
        f.write(msg_id + "\n")


def decide(reasons: list[str], payload: dict, command: str) -> tuple[str, str]:
    """('allow' | 'ask', reason)."""
    only_merge = all(r in MERGE_REASONS for r in reasons)
    multi = re.search(r"--admin\b", command) or (payload.get("tool_input") or {}).get("stack")
    if only_merge and not multi:
        try:
            transcript = payload.get("transcript_path")
            msg_id = approval_for(transcript)
            if msg_id:
                mark_used(transcript, msg_id)
                return "allow", "merge-guard: Morgan's latest message approves this merge (one merge per approval)."
        except Exception:  # noqa: BLE001, S110 — can't read the approval: prompt
            pass
    return "ask", (
        "merge-guard: this command "
        + "; ".join(reasons)
        + ". Merges, releases, tags, publishes and deploys need "
        "Morgan's explicit approval for this specific action."
    )


def main() -> None:
    try:
        # Bytes, decoded explicitly: hooks run under whatever `python3` is on
        # PATH, and a cp1252 default would choke on non-ASCII and fail open.
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
        tool = payload.get("tool_name") or ""
        if tool == "Bash":
            command = (payload.get("tool_input") or {}).get("command") or ""
            reasons = reasons_for(command, payload.get("cwd"))
        elif MCP_MERGE_TOOL.search(tool):
            command, reasons = "", ["merges a pull request with an MCP tool"]
        else:
            sys.exit(0)
    except Exception:  # noqa: BLE001 — a broken guard must not wedge Bash
        sys.exit(0)
    if not reasons:
        sys.exit(0)
    decision, why = decide(reasons, payload, command)
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": decision,
                    "permissionDecisionReason": why,
                }
            }
        )
    )
    sys.exit(0)


if __name__ == "__main__":
    main()
