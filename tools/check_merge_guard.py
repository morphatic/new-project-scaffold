#!/usr/bin/env python3
"""
check_merge_guard.py — regression checks for user/hooks/merge-guard.py.

Feeds PreToolUse payloads to the VERSIONED hook source (user/hooks/) via
subprocess and asserts ask vs pass-through. Run after any merge-guard change:

    python3 tools/check_merge_guard.py

Every bypass ever found goes into ASK (or ASK_ON_MAIN) so it stays fixed.
"""
# cspell:ignore nohup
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


# Ask regardless of the checked-out branch.
ASK = [
    # merges
    "gh pr merge 12",
    "gh pr merge 12 --squash --delete-branch",
    "cd repo && gh pr merge 12 --squash",
    "bash -c 'gh pr merge 3'",
    "gh pr -R morphatic/x merge 12",
    "gh api -X PUT repos/o/r/pulls/12/merge",
    "gh api -X POST repos/o/r/merges -f base=main -f head=x",
    "gh api -X PATCH repos/o/r/git/refs/heads/main -f sha=abc",
    "gh api graphql -f query='mutation { mergePullRequest(input: {pullRequestId: \"x\"}) { clientMutationId } }'",
    # releases and workflow runs
    "gh release create v1.2.3 --notes x",
    "gh release delete v1.2.3",
    "gh release -R o/r upload v1 file.tgz",
    "gh api -X POST repos/o/r/releases -f tag_name=v1",
    "gh workflow run release.yml",
    "gh workflow run deploy.yml --ref main",
    "gh run rerun 123",
    # publishes
    "npm publish --provenance",
    "pnpm publish --access public",
    "pnpm -r publish",
    "pnpm --filter x publish",
    "npm --workspace x publish",
    "cargo publish",
    "uv publish",
    "twine upload dist/*",
    # deploys
    "pnpm dlx wrangler deploy",
    "wrangler versions deploy",
    "npx vercel deploy --prod",
    "vercel --prod",
    "vercel deploy --target=production",
    "vercel promote https://x.vercel.app",
    "npx convex deploy",
    "pnpm deploy:worker",
    "pnpm --filter mcp run deploy:worker",
    "pnpm convex:deploy",
    "npm run release",
    # pushes of tags, mirrors, protected branches
    "git push --tags",
    "git push origin --follow-tags",
    "git push origin v1.2.3",
    "git push origin refs/tags/v1.2.3",
    "git push origin swephrs-v0.5.0",
    "git push origin 1.2.3",
    "git push origin main",
    "git push origin HEAD:main",
    "git push origin +feature:refs/heads/develop",
    "git -C ../x push origin develop",
    "GIT_TRACE=1 git push origin main",
    "git push --mirror backup",
    "git fetch && git push -u origin main",
    "bash -c 'git push origin main'",
    'sh -c "git push origin develop"',
    "bash -c 'git fetch && git push origin main'",
    "(git push origin main)",
    "{ git push origin main; }",
    "if true; then git push origin main; fi",
    "time git push origin main",
    "command git push origin main",
    "/usr/bin/git push origin main",
    '"C:/Program Files/Git/cmd/git.exe" push origin main',
    "eval 'git push origin main'",
]

# Ask only when the effective checkout is on main.
ASK_ON_MAIN = [
    "git push",
    "git push origin HEAD",
    "git push -u origin HEAD",
    "git push origin @",
]

PASS = [
    "gh pr view 12",
    "gh pr create --fill",
    "gh pr checks 12 --watch",
    "gh release view v1.2.3",
    "gh api repos/o/r/git/refs/heads/main",
    "gh api repos/o/r/releases",
    "gh run view 123 --log-failed",
    "gh workflow view ci.yml",
    "git push -u origin feat/thing",
    "git push origin feature/main-menu",
    "git push origin fix/develop-docs",
    "git push origin HEAD",
    "git tag -l",
    "npm view convex version",
    "pnpm install",
    "pnpm add -D typescript",
    "pnpm test",
    "pnpm run build",
    "cargo build --release",
    "wrangler dev",
    "vercel dev",
    "convex dev",
    "git log --oneline main..develop",
    "git diff main...HEAD",
    "git switch main && git pull",
    "echo deploying is not happening here",
]

failures: list[str] = []
on_main = make_repo("main")
on_feat = make_repo("feat/x")

for cmd in ASK:
    if not asks(cmd, cwd=on_feat):
        failures.append(f"expected ASK: {cmd}")
for cmd in ASK_ON_MAIN:
    if not asks(cmd, cwd=on_main):
        failures.append(f"expected ASK on main: {cmd}")
    if asks(cmd, cwd=on_feat):
        failures.append(f"expected PASS on feat/x: {cmd}")
for cmd in PASS:
    if asks(cmd, cwd=on_feat):
        failures.append(f"expected PASS: {cmd}")

# The branch is resolved where the push runs: the last `cd`, or `git -C`.
for cmd in (f'cd "{on_main}" && git push', f'git -C "{on_main}" push origin HEAD'):
    if not asks(cmd, cwd=on_feat):
        failures.append(f"expected ASK (resolved to main): {cmd}")
if asks(f'cd "{on_feat}" && git push', cwd=on_main):
    failures.append("expected PASS: cd into feat/x checkout, then git push")
if asks("gh pr merge 1", tool="Read"):
    failures.append("expected PASS: non-Bash tool")

total = len(ASK) + 2 * len(ASK_ON_MAIN) + len(PASS) + 4
if failures:
    print("\n".join(failures))
    print(f"FAIL: {len(failures)} of {total} checks")
    sys.exit(1)
print(f"OK: {total} checks")
