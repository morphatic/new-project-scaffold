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
   - An approval covers specific PRs. "merge #48 and #49 when green" covers
     those two. "merge both", "yes to all", "merge it" and a plain "yes" cover
     the PRs Claude directly asked to merge ("Can I merge #48?"). Only when
     Claude's message names none does "merge it" cover one merge of any PR.
     A PR in another repo than the one Claude is working in counts only if that
     repo was mentioned.
   - A condition ("when CI is green", "once the findings are fixed") is
     Claude's to check; GitHub enforces the CI part. A question, a
     postponement or a condition on Morgan himself ("after I test it") is not
     an approval, and a stop or an exception anywhere in what he wrote wins
     ("merge both, but leave #48"). In doubt, the hook prompts.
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

Known limits: it can't see into a script file it didn't watch being written, a
command that a Python or Node program starts, or a variable whose value comes
from another command. It guards against carelessness, not evasion; GitHub's
branch protection is the backstop.

An error while reading a Bash command prompts if the text looks guarded, and
passes otherwise. An MCP merge tool, or an error while reading the approval,
prompts.
Check: python3 tools/check_merge_guard.py
"""

# cspell:ignore pushd Sidechain egrep nohup lgtm dont merg bmerg

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from typing import NamedTuple

PROTECTED = {"main", "develop"}
UNKNOWN = "?"  # no PR number, or one that only the shell knows


class Action(NamedTuple):
    """Something guarded that a command does."""

    why: str
    merge: bool = False
    pr: str = UNKNOWN
    repo: str = ""  # its repo's name, if that may not be the one Claude is in


# --- what a command runs -----------------------------------------------------
SHELLS = {"bash", "sh", "zsh", "dash"}
PLAIN = re.compile(r"[^\\'\"`$#<>;&|()\s]+")
ANSI_QUOTED = re.compile(r"\$'((?:[^'\\]|\\.)*)'?", re.S)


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
        redirect = ""  # the next word is a redirect's target, or a here-string
        here_strings: list[str] = []
        targets: list[str] = []
        heredocs: list[tuple[str, bool, bool]] = []  # (delimiter, quoted, strip tabs)
        line_start = len(self.commands)

        def end_word() -> None:
            nonlocal word, redirect
            if word is not None:
                {"": words, "<<<": here_strings}.get(redirect, targets).append(word)
                redirect = ""
            word = None

        def end_command() -> None:
            end_word()
            if words:
                self.commands.append(list(words))
                if program(words[0]) in ("echo", "printf"):
                    self.files += [(t, " ".join(words[1:])) for t in targets]
                if runs_stdin(words):
                    for text_in in here_strings:
                        self.commands += commands_of(text_in)
            words.clear()
            here_strings.clear()

        while i < n:
            c = text[i]
            if stop and c == stop:
                end_command()
                return i + 1
            if c == "\\":
                if text[i + 1 : i + 2] != "\n":
                    word = (word or "") + text[i + 1 : i + 2]
                i += 2
            elif m := PLAIN.match(text, i):
                word = (word or "") + m.group()
                i = m.end()
            elif c == "$" and (m := ANSI_QUOTED.match(text, i)):
                word = (word or "") + m.group(1)
                i = m.end()
            elif text.startswith("${", i):
                j = text.find("}", i)
                j = n if j < 0 else j + 1
                word = (word or "") + text[i:j]
                i = j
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
                m = re.compile(r"<<(-?)[ \t]*(?:'([^'\n]*)'|\"([^\"\n]*)\"|(\\?)([\w.+-]+))").match(text, i)
                if m:
                    delimiter = m.group(2) or m.group(3) or m.group(5) or ""
                    heredocs.append((delimiter, not m.group(5) or bool(m.group(4)), bool(m.group(1))))
                    i = m.end()
                else:
                    i += 2
            elif c in "<>":
                if word is not None and word.isdigit():
                    word = None  # the 2 of 2>&1
                end_word()
                m = re.compile(r"[<>]+[|&]?").match(text, i)
                i = m.end() if m else i + 1
                redirect = m.group() if m else c
            elif c == "&" and text.startswith("&>", i):
                end_word()
                i += 1
            elif c in ";&|()":
                end_command()
                redirect = ""
                i += 1
                if c == "(":
                    i = self.parse(i, ")")
            elif c == "\n":
                end_command()
                redirect = ""
                i += 1
                if heredocs:
                    for cmd in map(unwrapped, self.commands[line_start:]):
                        targets += cmd[1:] if cmd and program(cmd[0]) == "tee" else []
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
            if c == "\\":  # kept, as in "C:\\Users", unless it escapes something
                follows = text[i + 1 : i + 2]
                out.append(("" if follows in '$`"\\\n' else c) + follows.strip("\n"))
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
    """Every simple command `text` runs, those it hands to another shell
    (`timeout 60 bash -c`, `ssh host`) or writes to a script and runs included."""
    p = Parser(text)
    p.parse()
    out: list[list[str]] = []
    before: list[str] = []
    for words in p.commands:
        out.append(words)
        args = unwrapped(words)
        if not args or program(args[0]) in INERT:
            before = args
            continue
        k = next((k for k, a in enumerate(args[:SCAN]) if program(a) in OPENERS), None)
        if k is not None:
            prog, rest = program(args[k]), args[k + 1 :]
            flag = next((j for j, a in enumerate(rest[:-1]) if re.fullmatch(r"-\w*c|/{1,2}c|-command", a, re.I)), None)
            if prog == "eval":
                out += commands_of(" ".join(rest))
            elif prog == "trap":
                out += commands_of("".join(rest[:1]) if k == 0 else "")
            elif prog == "ssh":
                out += commands_of(" ".join(rest[1:]))
            elif flag is not None:
                out += commands_of(rest[flag + 1] if prog in SHELLS else " ".join(rest[flag + 1 :]))
            elif runs_stdin(args[k:]) and before and program(before[0]) in ("echo", "printf"):
                out += commands_of(" ".join(before[1:]))
        for target, body in p.files:
            name = os.path.basename(target)
            at = next((j for j, a in enumerate(args) if name and os.path.basename(a) == name), None)
            if at is not None and "-n" not in args[:at] and (at == 0 or args[at].startswith("./") or any(program(a) in SHELLS | {"source", "."} for a in args[:at])):
                out += commands_of(body)
        before = args
    return out


# Programs that run the command they are given as text.
OPENERS = SHELLS | {"eval", "trap", "script", "ssh", "powershell", "pwsh", "cmd"}
SCAN = 40  # how far into a command to look for a tool or a shell behind a wrapper
WRAPPERS = {"time", "command", "nohup", "exec", "sudo", "env", "then", "do", "else", "elif", "if", "while", "until", "!", "builtin", "{"}


def unwrapped(words: list[str]) -> list[str]:
    i = 0
    while i < len(words) and (words[i] in WRAPPERS or re.match(r"[A-Za-z_]\w*=", words[i])):
        i += 1
    return words[i:]


VARIABLE = re.compile(r"\$(?:(\w+)|\{(\w+)(?::?-([^}]*))?\})")


def variables(commands: list[list[str]]) -> dict[str, str]:
    """The variables the command itself sets to a single value. One that is main
    or develop at any point counts as that."""
    values: dict[str, set[str]] = {}
    for words in commands:
        if words[0] == "for" and len(words) > 3:
            values.setdefault(words[1], set()).update(words[3:])
        for word in words:
            if m := re.fullmatch(r"([A-Za-z_]\w*)=(.*)", word, re.S):
                values.setdefault(m.group(1), set()).add(m.group(2))
            elif word not in WRAPPERS | {"export", "local", "declare", "readonly"}:
                break
    return {name: min(found & PROTECTED or found) for name, found in values.items() if len(found) == 1 or found & PROTECTED}


def expanded(args: list[str], values: dict[str, str]) -> list[str]:
    out = [VARIABLE.sub(lambda m: values.get(m.group(1) or m.group(2), m.group(3) or m.group()), a) for a in args]
    if out[0] != args[0] and program(out[0]) not in TOOLS or program(out[0]) == "eval":
        return " ".join(out).split()  # `$cmd`, `eval "$cmd"`: the value holds a whole command
    return out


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
    "gh api": {"-X", "--method", "-f", "--raw-field", "-F", "--field", "-H", "--header", "-q", "--jq", "-t", "--template", "--input", "--cache", "-p", "--preview", "--hostname"},
    "deploy": {"-c", "--config", "-e", "--env", "--name", "--cwd", "--env-file", "--scope", "--token"},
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
    endpoint = "".join(positionals(args, VALUE_FLAGS["gh api"])[1:2])
    if endpoint == "graphql":
        if re.search(r"\b(mergePullRequest|enablePullRequestAutoMerge)\b", text):
            return Action("merges a pull request via GraphQL", merge=True)
        return None
    method = re.search(r"(?:^|\s)(?:-X|--method)[ =]?(\w+)", text)
    fields = any(re.match(r"-f|-F|--field|--raw-field|--input", a) for a in args)
    if (method.group(1).upper() if method else "POST" if fields else "GET") == "GET":
        return None
    if m := re.search(r"(?:/([\w.-]+))?/pulls/([^/\s]+)/merge$", endpoint):
        pr = m.group(2) if m.group(2).isdigit() else UNKNOWN
        return Action("merges a pull request via the GitHub API", merge=True, pr=pr, repo=m.group(1) or "")
    if re.search(r"/merges$|/releases\b|/git/tags\b", endpoint):
        return Action("changes merges, tags or releases via the GitHub API")
    if re.search(r"/dispatches$|/rerun", endpoint):
        return Action("runs a workflow via the GitHub API (it may release or deploy)")
    if "/git/refs" in endpoint:
        branch = re.search(r"(?:refs/)?heads/([^\s]+)", text)
        if not branch or branch.group(1) in PROTECTED or "refs/tags" in text:
            return Action("changes main, develop, a tag or an unknown ref via the GitHub API")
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
        number = re.search(r"(?:^#?|/pull/)(\d+)$", pos[2]) if len(pos) > 2 else None
        repo = re.search(r"(?:^| )(?:-R|--repo)[ =]?\S*?([\w.-]+)(?= |$)", " ".join(args)) or re.search(r"/([\w.-]+)/pull/\d+$", "".join(pos[2:3]))
        return Action("merges a pull request", merge=True, pr=number.group(1) if number else UNKNOWN, repo=repo.group(1) if repo else "")
    if pos[:1] == ["release"] and pos[1:2] and pos[1] in ("create", "edit", "delete", "upload", "delete-asset"):
        return Action("changes a GitHub release")
    if pos[:2] == ["workflow", "run"]:
        return Action("runs a workflow (it may release or deploy)")
    if pos[:2] == ["run", "rerun"]:
        return Action("re-runs a workflow (it may release or deploy)")
    return None


def package_action(prog: str, args: list[str]) -> Action | None:
    pos = [a for a in positionals(args, VALUE_FLAGS["package"]) if not a.startswith("+")]  # cargo +nightly
    pos = pos[2:] if pos[:1] == ["workspace"] else pos
    if "publish" in pos[:4] and pos[0] not in ("add", "install", "i", "remove", "view", "info", "why", "config", "test"):
        return Action("publishes a package")
    if prog == "cargo" and pos[:1] == ["release"]:
        return Action("releases a crate")
    if prog in PACKAGE_MANAGERS and pos:
        script = pos[1] if pos[0] in ("run", "run-script") and len(pos) > 1 else pos[0]
        if RELEASE_WORD.search(script) and not re.match(r"(test|check|lint|verify)\b", script):
            return Action("runs a deploy/release/publish script")
    return None


VERCEL_READS = set("alias build certs dev dns domains env git help inspect link list logs ls open project projects pull teams whoami".split())


def tool_action(prog: str, args: list[str], cwd: str | None, branch: str | None) -> Action | None:
    if prog == "gh":
        return gh_action(args)
    if prog == "git":
        return git_action(args, cwd, branch)
    if {"--dry-run", "--help", "-h"} & set(args):
        return None
    pos = positionals(args, VALUE_FLAGS["deploy"])
    if prog in PUBLISHERS:
        return package_action(prog, args)
    if prog == "twine" and "upload" in pos[:1]:
        return Action("publishes a package")
    if prog == "wrangler" and {"deploy", "publish"} & set(pos[:3]):
        return Action("deploys a Cloudflare Worker")
    production = any(re.match(r"--prod(=|$)", a) for a in args) and not set(pos[:1]) & VERCEL_READS
    if prog == "vercel" and (production or "promote" in pos[:1] or re.search(r"--target[= ]production\b", " ".join(args))):
        return Action("deploys to Vercel production")
    if prog == "convex" and "deploy" in pos[:2]:
        return Action("deploys Convex")
    return None


def git_out(cwd: str | None, *args: str) -> str | None:
    try:
        out = subprocess.run(["git", *args], cwd=cwd or None, capture_output=True, encoding="utf-8", errors="replace", timeout=5)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return out.stdout.strip() or None


def repo_name(cwd: str | None) -> str:
    url = git_out(cwd, "remote", "get-url", "origin") or ""
    return re.split(r"[/:\\]", url.rstrip("/").removesuffix(".git"))[-1]


def resolve_dir(base: str | None, target: str) -> str:
    target = os.path.expanduser(target)
    if os.name == "nt" and (m := re.match(r"/([a-zA-Z])(/|$)", target)):
        target = f"{m.group(1)}:/{target[3:]}"  # Git Bash's /c/Users
    if os.path.isabs(target) or target.startswith("/"):
        return target
    return os.path.join(base or os.getcwd(), target)


# A whole name shaped like a version: v1.2.3, 1.2, core-v0.5.0. A slash makes it
# a branch (fix/standards-3.0.3).
TAG_NAME = re.compile(r"(?:[\w.]+-)*v?\d+\.\d+[\w.+-]*|v\d+|(?:[\w.]+-)*v\$.*|\$\{?\w*(?:tag|version)\w*\}?", re.I)
# What a script writes for "the current branch".
CURRENT_BRANCH = re.compile(r"HEAD|@|\$\(git (?:branch --show-current|rev-parse --abbrev-ref HEAD|symbolic-ref --short HEAD)\)")


def git_action(args: list[str], cwd: str | None, branch: str | None) -> Action | None:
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
    why = push_reason(args, pos[1:], cwd, branch)
    if not why:
        return None
    remote = pos[0] if pos else "origin"
    url = remote if re.search(r"[/\\]", remote) else git_out(cwd, "remote", "get-url", "--push", remote)
    if url and re.match(r"[A-Za-z]:[\\/]|[/.~]", url):
        return None  # a repo on this disk
    return Action(why)


def switched_to(args: list[str]) -> str | None:
    """The branch that `git switch` / `git checkout` moves to, if that's clear."""
    if args[:1] not in (["switch"], ["checkout"]) or "--" in args:
        return None
    new = next((args[k + 1] for k, a in enumerate(args[:-1]) if a in ("-c", "-C", "-b", "-B")), None)
    name = new or "".join(positionals(args[1:])[:1])
    return name if new or args[0] == "switch" or name in PROTECTED else None


def push_reason(args: list[str], refspecs: list[str], cwd: str | None, branch: str | None) -> str | None:
    for flag in args:
        if flag in ("--tags", "--follow-tags"):
            return "pushes tags"
        if flag in ("--mirror", "--all"):
            return f"pushes with {flag}"
    for spec in refspecs or ["HEAD"]:
        dst = spec.lstrip("+").split(":")[-1]
        if CURRENT_BRANCH.fullmatch(dst):
            dst = branch or git_out(cwd, "symbolic-ref", "--quiet", "--short", "HEAD") or dst
        name = dst.removeprefix("refs/heads/")
        if name in PROTECTED:
            return f"pushes to {name}"
        if dst.startswith("refs/tags/") or TAG_NAME.fullmatch(dst):
            return f"pushes {dst}, which looks like a release tag"
    return None


def actions_of(command: str, cwd: str | None) -> list[Action]:
    actions: list[Action] = []
    start = cwd
    branch = None  # what an earlier `git switch` in this command moved to
    commands = commands_of(command.replace("\r\n", "\n"))
    values = variables(commands)
    for words in commands:
        args = unwrapped(words)
        args = expanded(args, values) if args else args
        if not args:
            continue
        prog = program(args[0])
        if prog in ("cd", "pushd") and len(args) > 1:
            cwd, branch = resolve_dir(cwd, args[1]), None
            continue
        if prog in INERT:
            continue
        # `timeout 60 gh ...`, `npx wrangler ...`, `xargs gh ...`: look past a
        # program that isn't one of the tools for one that is.
        for k in range(min(len(args), SCAN)):
            tool = program(args[k])
            if tool in TOOLS:
                if tool == "git":
                    branch = switched_to(args[k + 1 :]) or branch
                if action := tool_action(tool, args[k + 1 :], cwd, branch):
                    if action.merge and not action.repo and cwd != start:
                        action = action._replace(repo=repo_name(cwd))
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


_PR = r"(?:prs?\s*)?#\d+"
_PRS = rf"{_PR}(?:(?:\s*,\s*(?:and\s+|then\s+)?|\s+(?:and|then)\s+|\s*&\s*)(?:merge\s+)?(?:prs?\s*)?#?\d+\b)*"
COUNTS = {w: n for n, w in enumerate("two three four five six seven eight nine ten".split(), 2)} | {"both": 2}
_COUNT = rf"(?:{'|'.join(COUNTS)}|\d)"
_OBJECT = (
    rf"(?:{_PRS}|(?:pr\s*)?\d+|it|(?:this|that)(?:\s+pr|\s+one)?|them|these|those|both(?:\s+of\s+them|\s+prs)?"
    rf"|all(?:\s+of)?(?:\s+them|\s+these)?(?:\s+{_COUNT})?(?:\s+prs)?|the\s+(?:{_COUNT}\s+)?prs?)"
)
_END = (
    r"(?=\s*(?:$|[.!;,:()—–-]|(?:and|then|now|away|once|when|after|as\s+soon\s+as|if|but|with|without"
    r"|please|too|also|for\s+me|in|into\s+(?:main|develop))\b))"
)
_START = r"(?:^|[,:]\s*|\s[—–-]\s+)"
APPROVE = re.compile(
    "|".join(
        (
            # "merge #48", "yes, merge both", "you can merge it", "then merge when green"
            rf"(?:{_START}|\b(?:and|then|yes|yep|ok|okay|sure|great|thanks|please|pls|also|now|lgtm|approved|just|let's|you\s+(?:can|may)|feel\s+free\s+to)\s+)"
            rf"(?:squash[-\s]?)?merge(?:\s+{_OBJECT})?{_END}",
            # "ok to merge", "#48 is good to merge", "you have my approval to merge"
            rf"(?:{_START}(?:{_PRS}\s+|it\s+)?(?:is\s+)?(?:ok|okay|good|fine|clear|cleared|safe|free|approved)"
            r"|\byou\s+have\s+(?:my\s+)?(?:approval|permission|ok|okay))"
            rf"\s+(?:to|for)\s+merge(?:\s+{_OBJECT})?{_END}",
            # "#48 merge approved", "merge of #48 is approved", "merge approved for both"
            rf"(?:{_PRS}\s+)?\bmerges?(?:\s+(?:of\s+)?{_OBJECT})?\s+(?:is\s+|are\s+)?(?:approved|ok|okay|ok'?d|good\s+to\s+go|a\s+go)\b"
            rf"(?:\s+(?:for|on|of)\s+(?:{_PRS}|both\b|all(?:\s+{_COUNT})?\b|them\b))?",
            rf"{_PRS}\s+(?:is\s+|are\s+)?(?:approved|good\s+to\s+go)\b",
            # "go ahead with the merge", "approve the three PRs"
            rf"\bgo\s+ahead\s+with\s+(?:the|both|all)\s+(?:\w+\s+)?merges?\b(?:\s+(?:for|of)\s+{_PRS})?",
            rf"(?:{_START}|\bi\s+)approved?\s+(?:the\s+)?(?:{_COUNT}\s+)?(?:{_PRS}|prs|merges?)\b(?:\s+(?:for|of)\s+{_PRS})?",
            rf"(?:{_START}|\byes\s+)ship\s+it\b",
        )
    ),
    re.I,
)
PLURAL = re.compile(rf"\b(?:both|all|them|these|those|prs|merges|{'|'.join(COUNTS)})\b", re.I)
# In the same clause before the approval: it isn't one, or it isn't his to give.
UNDONE = re.compile(
    r"\b(?:not|never|no|dont|wait|hold|stop|until|unless|before|if|whether|why|how|should|would|could|let\s+me|let\s+us|tell\s+me"
    r"|make\s+sure|ask|asks|needs?|must|get|will|has|says?|said|explain|describe|difference|docs|button)\b|n't\b"
    r"|\b(?:i|we|it|they)(?:'ll|'d|'ve|'m|'re|\s+(?:will|can|want|need|plan|have|already))\b",
    re.I,
)
# Anywhere after it in the sentence.
POSTPONED = re.compile(
    r"^\W*(?:but\s+)?not\b|\bnot\s+(?:now|until|before)\b|\b(?:unless|later|tomorrow|tonight|morning|evening|hours?|minutes?)\b"
    r"|\b(?:after|once|when|if|until|as\s+soon\s+as)\s+i\b|\blet\s+me\b(?!\s+know)|\b(?:check\s+with|ask|show)\s+me\b",
    re.I,
)
# Anywhere in what he wrote, these win over an approval.
STOP = re.compile(
    r"\b(?:wait|stop|pause|scratch\s+that|hang\s+on|hold\s+(?:off|on|it)|not\s+yet|cancel|never\s*mind|undo)\b|(?:n't|\bdont|\bnot|\bnever)\s+(?:\w+\s+)?merg"
    r"|^\s*(?:no|don't|dont)\b",
    re.I,
)
# "don't wait for CodeRabbit", "wait for CI, then merge": no stop.
NO_STOP = re.compile(
    r"\b(?:don'?t|do\s+not|no\s+need\s+to|without)\s+(?:wait(?:ing)?|stop(?:ping)?)\b"
    r"|\bwait\s+(?:for|until|till)\s+(?:the\s+)?(?:ci|checks?|tests?|green)\b",
    re.I,
)
_SOME = r"((?:#\d+(?:\s*(?:,|and|or|&)\s*)?)+)"
EXCEPT = re.compile(
    rf"\b(?:leave|hold|skip|not|except|but|keep|without)\b[^.;,#\n]{{0,30}}{_SOME}|{_SOME}\s*(?:needs|isn't|is\s+not|can\s+wait)\b"
    rf"|{_SOME}[^.;,\n]*\b(?:after|once|when)\s+i\b|\blet\s+me\b(?!\s+know)[^.;,\n]{{0,30}}{_SOME}",
    re.I,
)
YES = re.compile(
    r"(?:thanks[\s,.!]*)?(?:(?:yes|yep|yeah|yup|sure|ok|okay|approved|agreed|go\s+ahead|do\s+it|please\s+do|sounds\s+good)[\s,.!]*)+"
    r"(?:please|thanks|thank\s+you)?[\s.!]*",
    re.I,
)
YES_TO_ALL = re.compile(
    r"yes[\s,]+(?:to\s+)?(?:all|both|everything)"
    rf"(?:\s+(?:of\s+(?:them|these|those)|questions|prs|{_COUNT}))*(?=\s*(?:$|[.!,;:()–—-]|and\b|please\b))(?![^.!?\n]*\b(?:but|except)\b)",
    re.I,
)
# Claude asking for the merge itself, not for something around it.
ASK = re.compile(
    r"(?:\b(?:can|may|shall|should|could)\s+i\s+|\b(?:want|like)\s+me\s+to\s+)(?:(?:now|also|then)\s+|[^?.,;]{0,60}\band\s+(?:then\s+)?)?"
    rf"(?:squash[-\s]?)?merge\s+(?P<asked>{_OBJECT})(?![^?]*\b(?:or|tomorrow|later)\b[^?]*\?)"
    rf"|\bis\s+(?P<ready>{_PRS}|it)\s+(?:ok|okay|approved|good|clear)\s+(?:to|for)\s+merge\b",
    re.I,
)
# "I need your approval to merge #48": a request only as a question, or if it is
# wanted now ("When CI passes, I'll ask you to approve merging #48" isn't).
NEED = re.compile(
    rf"\b(?:ok|okay|approval|approve|permission|go-ahead)\s*(?:to|for)?:?\s+(?:squash[-\s]?)?merg(?:e|ing)\s+(?P<asked>{_OBJECT})", re.I
)
NEED_NOW = re.compile(r"\?$|^\W*approve\b|^(?!.*\b(?:i'll|i\s+will|then|later|first|(?:once|when|after)\s+(?:you|i|that)|will)\b).*\b(?:needs?|your)\b", re.I)
ASK_ITEM = re.compile(rf"^\W*(?:\d+[.)]\s*)?(?:squash[-\s]?)?merge\s+(?P<asked>{_PRS})", re.I)


def plain(text: str) -> str:
    """Without what would confuse the matching: link targets, emphasis, and
    quoted phrases that mention merging. A T3 chip becomes its PR number."""
    text = re.sub(r"\[Review comment: (#\d+);[^\[\]]*\]", r"\1", text)
    text = re.sub(r"\[([^\[\]]*)\]\([^()]*\)", r"\1", text).replace("’", "'")
    text = re.sub(r"[\"“][^\"“”\n]*[\"”]", lambda m: " " if "merg" in m.group().lower() else m.group(), text)
    return re.sub(r"[*_`]", "", text)


def sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?;])\s+|\n+", text) if s.strip()]


def numbers(text: str) -> set[str]:
    found = set(re.findall(r"#(\d+)", text))
    for a, b in re.findall(r"#(\d+)\s*[–-]\s*#?(\d+)", text):  # "#24–#27"
        if int(a) < int(b) <= int(a) + 20:
            found |= {str(n) for n in range(int(a), int(b) + 1)}
    return found


def listed(phrase: str) -> set[str]:
    """The PRs a phrase of his or a question of Claude's names: "#47 and 48"."""
    return numbers(phrase) | set(re.findall(r"\d+", phrase)) if "#" in phrase else set()


def several(phrase: str, prs: set[str]) -> bool:
    """Whether "both", "all three" or "them" can stand for exactly these PRs."""
    word = re.search(rf"\b(?:{'|'.join(COUNTS)}|\d)\b", phrase, re.I)
    if not word:
        return len(prs) > 1
    count = word.group().lower()
    return len(prs) == (int(count) if count.isdigit() else COUNTS[count])


def asked_prs(asked: str, items: bool) -> set[str]:
    """The PRs Claude directly asked to merge ("Can I merge #48?"). With
    `items`, those in a list of things to approve ("1. Squash-merge #48.") too."""
    text = plain(asked[-LONG:])
    prs: set[str] = set()
    before = ""
    for sentence in sentences(text):
        found = [m.group("asked") or m.group("ready") for m in ASK.finditer(sentence)]
        found += [m.group("asked") for m in NEED.finditer(sentence) if NEED_NOW.search(sentence)]
        found += [m.group("asked") for m in ASK_ITEM.finditer(sentence)] if items or re.fullmatch(r"[^?]*(?<!\bor)\?", sentence) and " or " not in sentence else []
        for what in found:
            nearest = [numbers(sentence), numbers(before), numbers(text)]
            if PLURAL.search(what):
                prs |= listed(what) or next((n for n in nearest if several(what, n)), set())
            else:  # "Can I merge it?"
                prs |= listed(what) or next((n for n in nearest if n), set())
                if not listed(what) and len(next((n for n in nearest if n), ())) > 1:
                    return set()  # which one?
        before = sentence
    return prs


LONG = 20_000  # characters; a longer message is pasted text


def his_words(message: Message) -> str:
    return NO_STOP.sub(" ", plain(message.text[:LONG]))


def approval_in(message: Message) -> Approval | None:
    text = his_words(message)
    # He doesn't call himself Morgan: a prompt that does was written by an agent.
    if len(message.text) > LONG or STOP.search(text) or re.search(r"\bMorgan\b", text):
        return None
    asked = asked_prs(message.asked, items=False)
    if YES.fullmatch(text):
        return Approval(message.id, frozenset(asked)) if asked else None
    prs = asked_prs(message.asked, items=True) if YES_TO_ALL.match(text) else set()
    any_one = False
    for sentence in sentences(text):
        if sentence.endswith("?"):
            continue
        for m in APPROVE.finditer(sentence):
            phrase = m.group()
            clause = re.split(r"[,:;(—–]|\s-\s", sentence[: m.start()])[-1]
            if UNDONE.search(clause) or POSTPONED.search(sentence[m.end() :]):
                continue
            named = listed(phrase) | set(re.findall(r"\bmerge\s+(?:pr\s*)?(\d+)\b", phrase, re.I))
            if named:
                prs |= named
            elif not PLURAL.search(phrase):
                before = numbers(sentence[: m.start()])  # "#48 is green, merge it"
                prs |= asked or (before if len(before) == 1 else set())
                any_one = any_one or not (asked or numbers(sentence))
            elif re.search(_COUNT, phrase, re.I):  # "both", "all three"
                everything = numbers(plain(message.asked[-LONG:])) if "merge" in phrase.lower() else set()
                prs |= next((n for n in (asked, everything) if several(phrase, n)), set())
            elif len(asked) > 1:
                prs |= asked
    prs -= excepted(text)
    return Approval(message.id, frozenset(prs)) if prs or any_one else None


def excepted(text: str) -> set[str]:
    return set().union(*(numbers(m.group()) for m in EXCEPT.finditer(text)))


def approvals(transcript_path: str) -> list[Approval]:
    out: list[Approval] = []
    for message in latest_messages(transcript_path):
        text = his_words(message)
        if STOP.search(text):
            out.clear()
        less = excepted(text)
        out = [Approval(a.id, a.prs - less) for a in out if not a.prs or a.prs - less]
        if approval := approval_in(message):
            out.append(approval)
    return out


def used_file(transcript_path: str) -> str:
    return transcript_path + ".merge-guard-used"


def elsewhere(merges: list[Action], transcript_path: str, cwd: str | None) -> bool:
    """Whether one of these is in a repo that is neither the one Claude is
    working in nor mentioned: "merge #48" doesn't mean that repo's #48."""
    home = repo_name(cwd) if any(m.repo for m in merges) else ""
    others = {m.repo for m in merges if m.repo and home and m.repo != home}
    said = "\n".join(f"{m.text}\n{m.asked}" for m in latest_messages(transcript_path)) if others else ""
    return any(not re.search(rf"(?<![\w.-]){re.escape(repo)}(?![\w-])", said) for repo in others)


def covered(merges: list[Action], transcript_path: str | None, cwd: str | None) -> bool:
    """Whether Morgan has approved every one of these merges. A PR can only be
    merged once, so an approval that names it needs no bookkeeping; one that
    names none is spent on the first merge."""
    if not transcript_path or not os.path.isfile(transcript_path):
        return False
    given = approvals(transcript_path)
    named = set().union(*(a.prs for a in given))
    if any(m.pr == UNKNOWN for m in merges) or elsewhere(merges, transcript_path, cwd):
        return False
    rest = [m for m in merges if m.pr not in named]
    if not rest:
        return True
    unnamed = [a for a in given if not a.prs]
    if len(rest) > 1 or not unnamed:
        return False
    try:
        with open(used_file(transcript_path), encoding="utf-8") as f:
            used = dict(line.split(maxsplit=1) for line in f.read().splitlines() if " " in line)
    except FileNotFoundError:
        used = {}
    pr = rest[0].pr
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
            if covered(actions, payload.get("transcript_path"), payload.get("cwd")):
                return "allow", "merge-guard: Morgan has approved this merge."
        except Exception:  # noqa: BLE001, S110 — can't read the approval: prompt
            pass
    return "ask", (
        "merge-guard: this command "
        + "; ".join(dict.fromkeys(a.why for a in actions))
        + ". Merges, releases, tags, publishes and deploys need "
        "Morgan's explicit approval for this specific action."
        + (" Put the PR's number in the command, so his approval can be matched to it." if any(a.merge and a.pr == UNKNOWN for a in actions) else "")
    )


def mcp_merge(tool_input: dict) -> Action:
    number = next((tool_input[k] for k in ("number", "pullNumber", "pull_number") if tool_input.get(k)), None)
    if number is None and (m := re.search(r"/pull/(\d+)", str(tool_input.get("url") or ""))):
        number = m.group(1)
    repo = str(tool_input.get("repository") or tool_input.get("repo") or "").rstrip("/").split("/")[-1]
    return Action("merges a pull request with an MCP tool", merge=True, pr=str(number) if number else UNKNOWN, repo=repo)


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
