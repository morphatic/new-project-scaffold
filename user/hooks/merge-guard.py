#!/usr/bin/env python3
"""
merge-guard.py — Claude Code PreToolUse hook for Bash and MCP merge tools.

Enforces the standing rule from the standards v1 decision record
(morphatic/new-project-scaffold#9): never merge, release, tag, publish or
deploy without Morgan's explicit approval for that specific action —
including in auto mode, full access, /loop and unattended runs.

It does not block. For a guarded command it returns
`permissionDecision: "ask"`, which prompts Morgan in every permission mode.
In T3 Code's full-access threads it is the only thing that prompts, so every
needless prompt is this hook's fault. In its first two days it caused all 180
prompts he got, about two thirds of them for commands that only mentioned a
merge or a deploy. Hence the two rules below.

1. Only what the command RUNS counts. The command is parsed as shell: text in
   quotes, comments and heredocs is data (a commit message, a file being
   written), unless a shell runs it (`bash -c`, `eval`, `$(...)`, a heredoc fed
   to bash or to a script the same command then runs).

2. An approval Morgan has given counts (#22), for merges only:
   - Only his latest message, plus what he typed while Claude was working on
     it. Tool output, <system-reminder> and <pasted_content> text, other
     agents' messages and T3 Code's own ("Update on pull request ...") are not
     his, and don't replace his either.
   - "merge #48 and #49 when green" covers exactly those PRs. "merge both",
     "merge all three" and "yes to all" cover the PRs that Claude's message
     asked to merge. "merge it" and a plain "yes" to a merge question cover
     that one PR, or one merge if no number is to be found.
   - A condition ("when CI is green", "once the findings are fixed") is
     Claude's to check; GitHub enforces the CI part. A question, a negation, a
     postponement or a condition on Morgan himself ("after I test it") is not
     an approval.
   - Releases, tags, publishes, deploys, workflow runs, `--admin` merges and
     stacked merges prompt every time.
   - If the transcript can't be read, the hook prompts.

Guarded:
  - merges: `gh pr merge`, `gh api` calls that merge, the GraphQL merge
    mutations, and MCP merge tools (T3 Code's `pull_request_merge`, a GitHub
    MCP server's `merge_pull_request`; they have their own matcher in settings)
  - releases: `gh release create|edit|delete|upload`, `gh api` changes to
    releases, tags, or the main and develop refs
  - workflow runs: `gh workflow run`, `gh run rerun` (a workflow may release
    or deploy; the hook can't tell which)
  - publishes: `npm|pnpm|yarn|bun|cargo|uv|poetry publish`, `twine upload`
  - deploys: `wrangler deploy|publish`, `vercel --prod`, `vercel --target
    production`, `vercel promote`, `convex deploy`, and any package script
    whose name contains deploy, release or publish
  - git pushes of tags, `--mirror`, `--all`, and any push to main/develop:
    explicit refspec, `HEAD`/`@`, or a bare push while main/develop is checked
    out — in the payload cwd, the last `cd <dir>`, or `git -C <dir>`. A push to
    a repo on this disk (a test fixture) isn't guarded.
Not guarded: dry runs, `--help`, `gh pr merge --disable-auto`, and deleting a
branch other than main/develop.

Known limits: it can't see into a script file it didn't watch being written, or
a command that a Python or Node program starts. It guards against carelessness,
not evasion; GitHub's branch protection is the backstop.

An error while reading a Bash command prompts if the text looks guarded, and
passes otherwise. An MCP merge tool, or an error while reading the approval,
prompts.
Check: python3 tools/check_merge_guard.py
"""

# cspell:ignore Sidechain egrep nohup lgtm dont merg bmerg

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from typing import NamedTuple

PROTECTED = {"main", "develop"}
UNKNOWN = "?"


class Action(NamedTuple):
    """Something guarded that a command does."""

    why: str
    merge: bool = False
    pr: str | None = None  # None: the current branch's; UNKNOWN: can't tell


# --- what a command runs -----------------------------------------------------
SHELLS = {"bash", "sh", "zsh", "dash"}


class Parser:
    """Enough shell to tell the words a command runs from the text it handles.

    `commands` collects every simple command as its list of words, including
    those inside $(...), backticks and subshells."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.commands: list[list[str]] = []
        self.files: list[tuple[str, str]] = []  # (redirect target, heredoc body)

    def parse(self, i: int = 0, stop: str = "") -> int:
        """Parse from `i` to an unquoted `stop` or the end; the index after it."""
        text, n = self.text, len(self.text)
        words: list[str] = []
        word: str | None = None
        redirect = False  # the next word is a redirect's target
        targets: list[str] = []
        heredocs: list[tuple[str, bool, bool]] = []  # (delimiter, quoted, strip tabs)
        line_start = len(self.commands)

        def end_word() -> None:
            nonlocal word, redirect
            if word is not None:
                if redirect:
                    targets.append(word)
                else:
                    words.append(word)
                redirect = False
            word = None

        def end_command() -> None:
            end_word()
            if words:
                self.commands.append(list(words))
            words.clear()

        while i < n:
            c = text[i]
            if stop and c == stop:
                end_command()
                return i + 1
            if c == "\\":
                if text[i + 1 : i + 2] != "\n":
                    word = (word or "") + text[i + 1 : i + 2]
                i += 2
            elif c == "'":
                j = text.find("'", i + 1)
                j = n if j < 0 else j
                word = (word or "") + text[i + 1 : j]
                i = j + 1
            elif c == '"':
                inner, i = self.double_quoted(i + 1, '"')
                word = (word or "") + inner
            elif c == "`" or text.startswith("$(", i):
                j = self.substitution(i)
                word = (word or "") + text[i:j]
                i = j
            elif c == "#" and word is None:
                j = text.find("\n", i)
                i = n if j < 0 else j
            elif text.startswith("<<", i) and not text.startswith("<<<", i):
                end_word()
                m = re.compile(r"<<(-?)[ \t]*(\\?)(['\"]?)([\w.+-]+)\3").match(text, i)
                if m:
                    heredocs.append((m.group(4), bool(m.group(2) or m.group(3)), bool(m.group(1))))
                    i = m.end()
                else:
                    i += 2
            elif c in "<>":
                if word is not None and word.isdigit():
                    word = None  # the 2 of 2>&1
                end_word()
                m = re.compile(r"[<>]+[|&]?").match(text, i)
                i = m.end() if m else i + 1
                redirect = True
            elif c == "&" and text.startswith("&>", i):
                end_word()
                i += 1
            elif c in ";&|()":
                end_command()
                redirect = False
                i += 1
                if c == "(":
                    i = self.parse(i, ")")
            elif c == "\n":
                end_command()
                redirect = False
                i += 1
                for delimiter, quoted, tabs in heredocs:
                    body, i = self.heredoc(i, delimiter, tabs)
                    if any(runs_stdin(cmd) for cmd in self.commands[line_start:]):
                        self.commands += commands_of(body)
                    elif not quoted:
                        sub = Parser(body)
                        sub.double_quoted(0, "")
                        self.commands += sub.commands
                    self.files += [(t, body) for t in targets]
                heredocs.clear()
                targets.clear()
                line_start = len(self.commands)
            elif c in " \t\r":
                end_word()
                i += 1
            else:
                word = (word or "") + c
                i += 1
        end_command()
        return n

    def double_quoted(self, i: int, stop: str) -> tuple[str, int]:
        """The text up to an unescaped `stop`, and the index after it. What it
        substitutes ($(...), backticks) is run, so it is parsed."""
        text, out = self.text, []
        while i < len(text):
            c = text[i]
            if stop and c == stop:
                return "".join(out), i + 1
            if c == "\\":
                out.append(text[i + 1 : i + 2])
                i += 2
            elif c == "`" or text.startswith("$(", i):
                j = self.substitution(i)
                out.append(text[i:j])
                i = j
            else:
                out.append(c)
                i += 1
        return "".join(out), i

    def substitution(self, i: int) -> int:
        """Parse the `...` or $(...) at `i`; the index after it."""
        if self.text[i] == "`":
            m = re.compile(r"`((?:[^`\\]|\\.)*)`?", re.S).match(self.text, i)
            assert m
            self.commands += commands_of(m.group(1).replace("\\`", "`"))
            return m.end()
        return self.parse(i + 2, ")")

    def heredoc(self, i: int, delimiter: str, tabs: bool) -> tuple[str, int]:
        lines = []
        while i < len(self.text):
            j = self.text.find("\n", i)
            j = len(self.text) if j < 0 else j
            line = self.text[i:j]
            i = j + 1
            if (line.lstrip("\t") if tabs else line).rstrip("\r") == delimiter:
                break
            lines.append(line)
        return "\n".join(lines), i


def commands_of(text: str) -> list[list[str]]:
    """Every simple command `text` runs, `bash -c`, `eval` and a script that it
    writes and then runs included."""
    p = Parser(text)
    p.parse()
    out = []
    for words in p.commands:
        out.append(words)
        args = unwrapped(words)
        if not args:
            continue
        prog = program(args[0])
        if prog in SHELLS:
            for k, a in enumerate(args[1:-1], 1):
                if re.fullmatch(r"-\w*c", a):
                    out += commands_of(args[k + 1])
                    break
        elif prog == "eval":
            out += commands_of(" ".join(args[1:]))
        for target, body in p.files:
            name = os.path.basename(target)
            if name and any(os.path.basename(a) == name for a in args) and (prog in SHELLS | {"source", "."} or prog == name.lower()):
                out += commands_of(body)
    return out


WRAPPERS = {"time", "command", "nohup", "exec", "sudo", "env", "then", "do", "else", "elif", "if", "while", "until", "!", "builtin", "{"}


def unwrapped(words: list[str]) -> list[str]:
    i = 0
    while i < len(words) and (words[i] in WRAPPERS or re.match(r"[A-Za-z_]\w*=", words[i])):
        i += 1
    return words[i:]


def program(word: str) -> str:
    base = re.split(r"[\\/]", word)[-1].lower()
    return re.sub(r"(\.exe|\.cmd)$", "", re.sub(r"(?<=.)@.*$", "", base))


def runs_stdin(words: list[str]) -> bool:
    """`bash`, `bash -s`, `sh -e`: a shell that reads its script from stdin."""
    args = unwrapped(words)
    return bool(args) and program(args[0]) in SHELLS and all(a.startswith("-") for a in args[1:])


# --- what is guarded ----------------------------------------------------------
PACKAGE_MANAGERS = {"npm", "pnpm", "yarn", "bun"}
PUBLISHERS = PACKAGE_MANAGERS | {"cargo", "uv", "poetry"}
TOOLS = PUBLISHERS | {"git", "gh", "twine", "wrangler", "vercel", "convex"}
# Programs that take a tool's name as text, not as something to run.
INERT = {"echo", "printf", "grep", "egrep", "rg", "sed", "awk", "cat", "which", "type", "for", "case", "[", "[[", "test"}
RELEASE_WORD = re.compile(r"deploy|release|publish", re.I)
# Flags that take a value, so the value isn't read as a subcommand.
VALUE_FLAGS = {
    "gh": {"-R", "--repo", "-t", "--subject", "-b", "--body", "-F", "--body-file", "--match-head-commit", "-A", "--author-email"},
    "package": {"--filter", "-F", "-w", "--workspace", "-C", "--dir", "--cwd", "--prefix", "-p", "--package", "--manifest-path"},
}


def positionals(args: list[str], value_flags: set[str] = frozenset()) -> list[str]:
    out, skip = [], False
    for a in args:
        if skip:
            skip = False
        elif a in value_flags:
            skip = True
        elif not a.startswith("-"):
            out.append(a)
    return out


def gh_api(args: list[str]) -> Action | None:
    text = " ".join(args)
    if re.search(r"\b(mergePullRequest|enablePullRequestAutoMerge)\b", text):
        return Action("merges a pull request via GraphQL", merge=True, pr=UNKNOWN)
    method = re.search(r"(?:^|\s)(?:-X|--method)[ =]?(\w+)", text)
    fields = any(a in ("-f", "-F", "--field", "--raw-field", "--input") for a in args)
    if (method.group(1).upper() if method else "POST" if fields else "GET") == "GET":
        return None
    if m := re.search(r"/pulls/([^/\s]+)/merge\b", text):
        return Action("merges a pull request via the GitHub API", merge=True, pr=m.group(1) if m.group(1).isdigit() else UNKNOWN)
    if re.search(r"/merges\b|/releases\b|/git/tags\b|refs/tags/|/git/refs/tags\b", text):
        return Action("changes merges, tags or releases via the GitHub API")
    if "/git/refs" in text:
        branch = re.search(r"(?:refs/)?heads/([^\s]+)", text)
        if not branch or branch.group(1) in PROTECTED:
            return Action("changes main, develop or an unknown ref via the GitHub API")
    return None


def gh_action(args: list[str]) -> Action | None:
    pos = positionals(args, VALUE_FLAGS["gh"])
    if pos[:1] == ["api"]:
        return gh_api(args)
    if "--help" in args or "-h" in args:
        return None
    if pos[:2] == ["pr", "merge"]:
        if "--disable-auto" in args:
            return None
        if len(pos) < 3:
            return Action("merges a pull request", merge=True, pr=UNKNOWN if {"-R", "--repo"} & set(args) else None)
        number = re.search(r"(?:^#?|/pull/)(\d+)$", pos[2])
        return Action("merges a pull request", merge=True, pr=number.group(1) if number else UNKNOWN)
    if pos[:1] == ["release"] and pos[1:2] and pos[1] in ("create", "edit", "delete", "upload", "delete-asset"):
        return Action("changes a GitHub release")
    if pos[:2] == ["workflow", "run"]:
        return Action("runs a workflow (it may release or deploy)")
    if pos[:2] == ["run", "rerun"]:
        return Action("re-runs a workflow (it may release or deploy)")
    return None


def package_action(prog: str, args: list[str]) -> Action | None:
    pos = [a for a in positionals(args, VALUE_FLAGS["package"]) if not a.startswith("+")]  # cargo +nightly
    if "publish" in pos[:2] and pos[0] in ("publish", "npm"):
        return Action("publishes a package")
    if prog in PACKAGE_MANAGERS and pos:
        script = pos[1] if pos[0] in ("run", "run-script") and len(pos) > 1 else pos[0]
        if RELEASE_WORD.search(script):
            return Action("runs a deploy/release/publish script")
    return None


def tool_action(prog: str, args: list[str], cwd: str | None) -> Action | None:
    if prog == "gh":
        return gh_action(args)
    if prog == "git":
        return git_action(args, cwd)
    if "--dry-run" in args or "--help" in args:
        return None
    pos = positionals(args)
    if prog in PUBLISHERS:
        return package_action(prog, args)
    if prog == "twine" and "upload" in pos[:1]:
        return Action("publishes a package")
    if prog == "wrangler" and {"deploy", "publish"} & set(pos[:3]):
        return Action("deploys a Cloudflare Worker")
    if prog == "vercel" and ("--prod" in args or "promote" in pos[:1] or re.search(r"--target[= ]production\b", " ".join(args))):
        return Action("deploys to Vercel production")
    if prog == "convex" and "deploy" in pos[:1]:
        return Action("deploys Convex")
    return None


def git_out(cwd: str | None, *args: str) -> str | None:
    try:
        out = subprocess.run(["git", *args], cwd=cwd or None, capture_output=True, encoding="utf-8", errors="replace", timeout=5)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return out.stdout.strip() or None


def resolve_dir(base: str | None, target: str) -> str:
    target = os.path.expanduser(target)
    if os.name == "nt" and (m := re.match(r"/([a-zA-Z])(/|$)", target)):
        target = f"{m.group(1)}:/{target[3:]}"  # Git Bash's /c/Users
    if os.path.isabs(target) or target.startswith("/"):
        return target
    return os.path.join(base or os.getcwd(), target)


# A whole name shaped like a version: v1.2.3, 1.2, core-v0.5.0. A slash makes it
# a branch (fix/standards-3.0.3).
TAG_NAME = re.compile(r"(?:[\w.]+-)*v?\d+\.\d+[\w.+-]*")


def git_action(args: list[str], cwd: str | None) -> Action | None:
    i = 0
    while i < len(args) and args[i].startswith("-"):
        if args[i] == "-C" and i + 1 < len(args):
            cwd = resolve_dir(cwd, args[i + 1])
        i += 2 if args[i] in ("-C", "-c", "--git-dir", "--work-tree", "--namespace") else 1
    if args[i : i + 1] != ["push"]:
        return None
    args = args[i + 1 :]
    if "--dry-run" in args or "-n" in args:
        return None
    pos = positionals(args, {"-o", "--push-option"})
    why = push_reason(args, pos[1:], cwd)
    if not why:
        return None
    remote = pos[0] if pos else "origin"
    url = remote if re.search(r"[/\\]", remote) else git_out(cwd, "remote", "get-url", "--push", remote)
    if url and re.match(r"[A-Za-z]:[\\/]|[/.~]", url):
        return None  # a repo on this disk
    return Action(why)


def push_reason(args: list[str], refspecs: list[str], cwd: str | None) -> str | None:
    for flag in args:
        if flag in ("--tags", "--follow-tags"):
            return "pushes tags"
        if flag in ("--mirror", "--all"):
            return f"pushes with {flag}"
    for spec in refspecs or ["HEAD"]:
        dst = spec.lstrip("+").split(":")[-1]
        if dst in ("HEAD", "@"):
            dst = git_out(cwd, "symbolic-ref", "--quiet", "--short", "HEAD") or dst
        branch = dst.removeprefix("refs/heads/")
        if branch in PROTECTED:
            return f"pushes to {branch}"
        if dst.startswith("refs/tags/") or TAG_NAME.fullmatch(dst):
            return f"pushes {dst}, which looks like a release tag"
    return None


def actions_of(command: str, cwd: str | None) -> list[Action]:
    actions: list[Action] = []
    for words in commands_of(command):
        args = unwrapped(words)
        if not args:
            continue
        prog = program(args[0])
        if prog == "cd" and len(args) > 1:
            cwd = resolve_dir(cwd, args[1])
            continue
        if prog in INERT:
            continue
        # `timeout 60 gh ...`, `npx wrangler ...`, `xargs gh ...`: look past a
        # program that isn't one of the tools for one that is.
        for k in range(len(args)):
            tool = program(args[k])
            if tool in TOOLS:
                if action := tool_action(tool, args[k + 1 :], cwd):
                    actions.append(action)
                if tool in ("git", "gh"):
                    break  # the rest is its own arguments
    return list(dict.fromkeys(actions))


LOOKS_GUARDED = re.compile(r"\bmerge|\bpush\b|\brelease\b|\bpublish\b|\bdeploy|\bpromote\b|\bworkflow\b|\brerun\b", re.I)


# --- approvals ----------------------------------------------------------------
# Not Morgan: what other agents and T3 Code itself send, and material the
# harness injects or he pastes.
NOT_MORGAN = re.compile(
    r"\s*(\[T3 Code: the agent in T3 thread\b|<agent-message\b|<task-notification\b|Delegated task node:"
    r"|Update on pull requests? #\d[^\n]*T3 Code is watching|Pull request #\d[^\n]*T3 Code stopped watching|Continue where you left off\. Your last turn was cut short)",
    re.I,
)
STRIP_BLOCKS = re.compile(
    r"<(system-reminder|pasted_content|t3_context|task-notification|local-command-stdout|local-command-stderr"
    r"|command-name|command-message|command-args|user-prompt-submit-hook)\b[^>]*>.*?</\1>",
    re.S | re.I,
)


class Message(NamedTuple):
    id: str
    text: str
    asked: str  # what Claude last said before it


class Approval(NamedTuple):
    id: str
    prs: frozenset[str]  # empty: any one merge


def morgan_text(entry: dict) -> tuple[str, bool] | None:
    """(the text Morgan typed, whether he typed it while Claude was working),
    or None if this entry isn't a message of his."""
    queued = entry.get("type") == "attachment"
    if queued:
        attachment = entry.get("attachment") or {}
        if attachment.get("type") != "queued_command" or attachment.get("commandMode") != "prompt":
            return None
        content = attachment.get("prompt")
    elif entry.get("type") == "user" and not entry.get("isMeta") and not entry.get("isCompactSummary"):
        content = (entry.get("message") or {}).get("content")
    else:
        return None
    if entry.get("isSidechain"):
        return None
    if isinstance(content, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
            return None
        content = "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    if not isinstance(content, str) or NOT_MORGAN.match(content):
        return None
    text = STRIP_BLOCKS.sub(" ", content).strip()
    return (text, queued) if text else None


def latest_messages(transcript_path: str) -> list[Message]:
    """Morgan's latest message, and those he typed while Claude worked on it."""
    messages: list[Message] = []
    said = ""
    with open(transcript_path, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if not isinstance(entry, dict):
                continue
            if entry.get("type") == "assistant" and not entry.get("isSidechain"):
                content = (entry.get("message") or {}).get("content")
                for b in content if isinstance(content, list) else []:
                    if isinstance(b, dict) and b.get("type") == "text" and b.get("text", "").strip():
                        said = b["text"]
                continue
            found = morgan_text(entry)
            if not found:
                continue
            text, queued = found
            ident = str(entry.get("uuid") or entry.get("timestamp") or hashlib.sha256(text.encode()).hexdigest())
            messages = [*(messages if queued else []), Message(ident, text, said)]
    return messages


_PR = r"(?:pr\s*)?#\d+"
_PRS = rf"{_PR}(?:(?:\s*,\s*(?:and\s+|then\s+)?|\s+(?:and|then)\s+|\s*&\s*)(?:merge\s+)?{_PR})*"
_WORDS = "two|three|four|five|six"
_COUNT = rf"(?:{_WORDS}|\d)"
_OBJECT = (
    rf"(?:{_PRS}|(?:pr\s*)?\d+|it|this|that|them|these|those|both(?:\s+of\s+them|\s+prs)?"
    rf"|all(?:\s+of)?(?:\s+them|\s+these)?(?:\s+{_COUNT})?(?:\s+prs)?|the\s+(?:{_COUNT}\s+)?prs?)"
)
_END = (
    r"(?=\s*(?:$|[.!;,:()—–-]|(?:and|then|now|away|once|when|after|as\s+soon\s+as|if|unless|but|with|without"
    r"|please|too|also|later|tomorrow|tonight|for\s+me)\b))"
)
APPROVE = re.compile(
    "|".join(
        (
            # "merge #48", "yes, merge both", "ok to merge", "you can merge it"
            r"(?:^|[,:—–-]\s*|\b(?:and|then|yes|yep|ok|okay|sure|great|thanks|please|pls|also|now|lgtm|approved|you\s+(?:can|may)|feel\s+free\s+to"
            r"|(?:ok|okay|good|fine|clear|cleared|safe|free|approved|approval|permission|ready)\s+to)\s+)"
            rf"(?:squash[-\s]?)?merge(?:\s+{_OBJECT})?{_END}",
            # "#48 merge approved", "merge of #48 is approved", "merge approved for both"
            rf"(?:{_PRS}\s+)?\bmerges?(?:\s+(?:of\s+)?{_OBJECT})?\s+(?:is\s+|are\s+)?(?:approved|ok|okay|ok'?d|good\s+to\s+go|a\s+go)\b"
            r"(?:\s+(?:for|on)\s+(?:both|all|them)\b)?",
            rf"{_PRS}\s+(?:is\s+|are\s+)?(?:approved|good\s+to\s+go)\b",
            # "go ahead with the merge", "approve the three PRs", "approved for merge"
            r"\bgo\s+ahead\s+with\s+(?:the|both|all)\s+(?:\w+\s+)?merges?\b",
            rf"\bapproved?\s+(?:for\s+)?(?:the\s+)?(?:{_COUNT}\s+)?(?:prs?\b|merg(?:e|es|ing)\b|{_PRS})",
            r"\bship\s+it\b",
        )
    ),
    re.I,
)
PLURAL = re.compile(rf"\b(?:both|all|them|these|those|prs|merges|{_WORDS})\b", re.I)
# In the same clause before the approval: it isn't one, or it isn't his to give.
UNDONE = re.compile(
    r"\b(?:not|never|no|dont|wait|hold|stop|until|unless|before|if|whether|why|how|should|would|could)\b|n't\b"
    r"|\b(?:i|we)(?:'ll|'d|'ve|'m|'re|\s+(?:will|can|want|need|plan|have|already))\b",
    re.I,
)
# Anywhere after it in the sentence.
POSTPONED = re.compile(
    r"^\W*(?:but\s+)?not\b|\bnot\s+(?:yet|now|until|before)\b|(?:n't|\bdont)\s+(?:merge|do)\b|\b(?:unless|later|tomorrow|tonight|wait|hold)\b"
    r"|\b(?:after|once|when|if|until|as\s+soon\s+as)\s+i\b",
    re.I,
)
REVOKED = re.compile(r"^\s*(?:wait|stop|hold)\b|(?:\bnot|n't|\bdont|\bnever|\bstop|\bhold\s+off)\b[^.!?\n]*\bmerg", re.I)
YES = re.compile(
    r"\s*(?:(?:yes|yep|yeah|yup|sure|ok|okay|approved|agreed|go\s+ahead|do\s+it|please\s+do|sounds\s+good|please|thanks|thank\s+you)[\s,.!]*)+", re.I
)
YES_TO_ALL = re.compile(r"\s*yes[\s,]+(?:to\s+)?(?:all|both|everything)\b(?![^.!?\n]*\b(?:but|except)\b)", re.I)


def plain(text: str) -> str:
    """Without what would confuse the matching: link targets, emphasis, and
    quoted phrases that mention merging. A T3 chip becomes its PR number."""
    text = re.sub(r"\[Review comment: (#\d+);[^\]]*\]", r"\1", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text).replace("’", "'")
    text = re.sub(r"[\"“][^\"“”\n]*merg[^\"“”\n]*[\"”]", " ", text, flags=re.I)
    return re.sub(r"[*_`]", "", text)


def sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?;])\s+|\n+", text) if s.strip()]


def numbers(text: str) -> set[str]:
    return set(re.findall(r"#(\d+)", text))


def merge_lines(asked: str) -> list[str]:
    """The sentences of Claude's message that talk about merging."""
    return [s for s in sentences(plain(asked)) if re.search(r"\bmerg(?:e|ing)\b", s, re.I)]


def all_asked(asked: str) -> set[str]:
    """What "both" or "all three" stands for: the PRs Claude talked about
    merging. If that isn't several, the list is elsewhere in its message."""
    prs = set().union(*map(numbers, merge_lines(asked)))
    return prs if len(prs) > 1 else numbers(plain(asked))


def approval_in(message: Message) -> Approval | None:
    text = plain(message.text)
    lines = merge_lines(message.asked)
    questions = [s for s in lines if "?" in s]
    found, prs = False, set()
    if YES.fullmatch(text) and questions:
        return Approval(message.id, frozenset().union(*map(numbers, questions)))
    if YES_TO_ALL.match(text) and lines:
        found, prs = True, set().union(*map(numbers, lines))
    for sentence in sentences(text):
        if sentence.endswith("?"):
            continue
        for m in APPROVE.finditer(sentence):
            clause = re.split(r"[,:;(—–]|\s-\s", sentence[: m.start()])[-1]
            if UNDONE.search(clause) or POSTPONED.search(sentence[m.end() :]):
                continue
            found = True
            named = set(re.findall(r"#(\d+)|\bmerge\s+(?:pr\s*)?(\d+)", m.group(), re.I))
            named = {a or b for a, b in named}
            if not named and PLURAL.search(m.group()):
                named = all_asked(message.asked)
            prs |= named
    return Approval(message.id, frozenset(prs)) if found else None


def approvals(transcript_path: str) -> list[Approval]:
    out: list[Approval] = []
    for message in latest_messages(transcript_path):
        approval = approval_in(message)
        if approval:
            out.append(approval)
        elif REVOKED.search(plain(message.text)):
            out.clear()
    return out


def used_file(transcript_path: str) -> str:
    return transcript_path + ".merge-guard-used"


def covered(merges: list[Action], transcript_path: str | None) -> bool:
    """Whether Morgan has approved every one of these merges. A PR can only be
    merged once, so an approval that names it needs no bookkeeping; one that
    names none is spent on the first merge."""
    if not transcript_path or not os.path.isfile(transcript_path):
        return False
    given = approvals(transcript_path)
    named = set().union(*(a.prs for a in given))
    if any(m.pr == UNKNOWN for m in merges):
        return False  # a PR number in a variable, or another repo's
    rest = [m for m in merges if m.pr not in named]
    if not rest or (len(merges) == len(named) == 1 and merges[0].pr is None):
        return True
    unnamed = [a for a in given if not a.prs]
    if len(rest) > 1 or not unnamed:
        return False
    try:
        with open(used_file(transcript_path), encoding="utf-8") as f:
            used = dict(line.split(maxsplit=1) for line in f.read().splitlines() if " " in line)
    except FileNotFoundError:
        used = {}
    pr = rest[0].pr or "current"
    for approval in unnamed:
        if approval.id not in used or used[approval.id] == pr:  # the same PR again: a retry
            if approval.id not in used:
                with open(used_file(transcript_path), "a", encoding="utf-8") as f:
                    f.write(f"{approval.id} {pr}\n")
            return True
    return False


def decide(actions: list[Action], payload: dict) -> tuple[str, str]:
    """('allow' | 'ask', reason)."""
    tool_input = payload.get("tool_input") or {}
    special = "--admin" in (tool_input.get("command") or "") or tool_input.get("stack")
    if all(a.merge for a in actions) and not special:
        try:
            if covered(actions, payload.get("transcript_path")):
                return "allow", "merge-guard: Morgan has approved this merge."
        except Exception:  # noqa: BLE001, S110 — can't read the approval: prompt
            pass
    return "ask", (
        "merge-guard: this command "
        + "; ".join(dict.fromkeys(a.why for a in actions))
        + ". Merges, releases, tags, publishes and deploys need "
        "Morgan's explicit approval for this specific action."
    )


def mcp_merge(tool_input: dict) -> Action:
    number = next((tool_input[k] for k in ("number", "pullNumber", "pull_number") if tool_input.get(k)), None)
    if number is None and (m := re.search(r"/pull/(\d+)", str(tool_input.get("url") or ""))):
        number = m.group(1)
    return Action("merges a pull request with an MCP tool", merge=True, pr=str(number) if number else UNKNOWN)


def main() -> None:
    try:
        # Bytes, decoded explicitly: hooks run under whatever `python3` is on
        # PATH, and a cp1252 default would choke on non-ASCII and fail open.
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
        tool = payload.get("tool_name") or ""
        tool_input = payload.get("tool_input") or {}
    except Exception:  # noqa: BLE001 — a broken guard must not wedge Bash
        sys.exit(0)
    if tool == "Bash":
        command = tool_input.get("command") or ""
        try:
            actions = actions_of(command, payload.get("cwd"))
        except Exception:  # noqa: BLE001 — couldn't parse it
            actions = [Action("couldn't be read, and mentions a guarded action")] if LOOKS_GUARDED.search(command) else []
    elif re.match(r"mcp__.*merge", tool, re.I):
        actions = [mcp_merge(tool_input)]
    else:
        actions = []
    if not actions:
        sys.exit(0)
    decision, why = decide(actions, payload)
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
