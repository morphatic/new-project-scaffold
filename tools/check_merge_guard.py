#!/usr/bin/env python3
"""
check_merge_guard.py — regression checks for user/hooks/merge-guard.py.

Feeds PreToolUse payloads to the VERSIONED hook source (user/hooks/) via
subprocess and asserts ask vs pass-through. Run after any merge-guard change:

    python3 tools/check_merge_guard.py
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

HOOK = Path(__file__).resolve().parent.parent / "user" / "hooks" / "merge-guard.py"


def asks(command: str, cwd: str | None = None, tool: str = "Bash") -> bool:
    payload = {"tool_name": tool, "tool_input": {"command": command}, "cwd": cwd}
    proc = subprocess.run(
        [sys.executable, str(HOOK)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise SystemExit(f"hook exited {proc.returncode}: {proc.stderr}")
    if not proc.stdout.strip():
        return False
    out = json.loads(proc.stdout)["hookSpecificOutput"]
    return out["permissionDecision"] == "ask"


def make_repo(branch: str) -> str:
    d = tempfile.mkdtemp(prefix="merge-guard-")
    subprocess.run(["git", "init", "-q", "-b", branch, d], check=True)
    return d


ASK = [
    "gh pr merge 12",
    "gh pr merge 12 --squash --delete-branch",
    "cd repo && gh pr merge 12 --squash",
    "bash -c 'gh pr merge 3'",
    "gh api -X PUT repos/o/r/pulls/12/merge",
    "gh release create v1.2.3 --notes x",
    "gh release delete v1.2.3",
    "npm publish --provenance",
    "pnpm publish --access public",
    "cargo publish",
    "uv publish",
    "git push --tags",
    "git push origin --follow-tags",
    "git push origin v1.2.3",
    "git push origin refs/tags/v1.2.3",
    "git push origin main",
    "git push origin HEAD:main",
    "git push origin +feature:refs/heads/develop",
    "git -C ../x push origin develop",
    "GIT_TRACE=1 git push origin main",
    "git push --mirror backup",
    "git fetch && git push -u origin main",
    "pnpm dlx wrangler deploy",
    "npx vercel deploy --prod",
    "vercel --prod",
    "npx convex deploy",
]

PASS = [
    "gh pr view 12",
    "gh pr create --fill",
    "gh pr checks 12 --watch",
    "gh release view v1.2.3",
    "git push -u origin feat/thing",
    "git push origin feature/main-menu",
    "git push origin HEAD",
    "git tag -l",
    "npm view convex version",
    "pnpm install",
    "cargo build --release",
    "wrangler dev",
    "vercel dev",
    "git log --oneline main..develop",
    "echo deploying is not happening here",
]

failures: list[str] = []
for cmd in ASK:
    if not asks(cmd):
        failures.append(f"expected ASK: {cmd}")
for cmd in PASS:
    if asks(cmd):
        failures.append(f"expected PASS: {cmd}")

# Bare `git push` depends on the checked-out branch.
on_main = make_repo("main")
on_feat = make_repo("feat/x")
if not asks("git push", cwd=on_main):
    failures.append("expected ASK: bare git push on main")
if asks("git push", cwd=on_feat):
    failures.append("expected PASS: bare git push on feat/x")
if asks("gh pr merge 1", tool="Read"):
    failures.append("expected PASS: non-Bash tool")

total = len(ASK) + len(PASS) + 3
if failures:
    print("\n".join(failures))
    print(f"FAIL: {len(failures)} of {total} checks")
    sys.exit(1)
print(f"OK: {total} checks")
