#!/usr/bin/env python3
"""
pin_actions.py — pin GitHub Actions `uses:` references to commit SHAs.

    python3 tools/pin_actions.py [--check] [--same-major] [--min-age-days N] FILE...

Rewrites every `uses: owner/repo[/path]@ref` in the given files (workflow
YAML, or Markdown with YAML snippets; commented-out lines included) to

    uses: owner/repo@<40-char sha> # vX.Y.Z

choosing the newest stable release that is at least --min-age-days old
(default 3, the standards v1 release-age delay; morphatic/new-project-scaffold#9).
The trailing `# vX.Y.Z` comment is what lets Dependabot keep the pin current.

Branch refs with no releases (e.g. dtolnay/rust-toolchain@stable) are pinned
to the newest commit on that branch that is at least --min-age-days old, with
the branch name as the comment. dtolnay/rust-toolchain's version refs
(`@1.98.0`, or `@<sha> # 1.98.0`) work the same way: that ref IS the Rust
version it installs, so the pin only ever moves within that version's branch,
never to another version or to the action's own `v1` release (#42, #43).
Left alone:
  - local (`./...`) and docker:// references;
  - a bare SHA with no comment (someone pinned it deliberately);
  - a reference whose comment says more than its version label, e.g.
    `@<sha> # v4.2.2 held back until #123` or `@v4 # keep on v4 until ...`:
    the extra text is a reason, so the line is a deliberate hold;
  - text that isn't a YAML `uses:` key (prose in Markdown).

--same-major keeps each action on its current major version. `new-project`
uses it, so a fresh scaffold never takes a major nobody has reviewed; the
quarterly standards review runs without it and reads the release notes of
every major it moves to.

Used in three places:
  - `new-project` runs it (--same-major) on a fresh scaffold's workflows, so a
    new repo doesn't open with day-one Dependabot PRs (#7);
  - the quarterly standards review runs it on templates/ and user/commands/;
  - `/bootstrap-typescript` runs it after adding workflow steps (any bootstrap
    that edits workflows should).

Needs the `gh` CLI, authenticated. Offline, unauthenticated or rate-limited:
lines it can't resolve are left unchanged with a warning, and it exits 0 —
a scaffold must never fail because GitHub was unreachable. The first network
failure (or a 60-second overall budget) stops all further lookups, so a dead
network costs seconds, not minutes.

--check: change nothing; exit 1 if any line would change.
"""
from __future__ import annotations

import datetime as dt
import json
import time
import re
import shutil
import subprocess
import sys
from pathlib import Path

USES = re.compile(
    # Only a YAML `uses:` key: at the start of a line, optionally commented
    # out and/or a list item. Prose mentioning "uses:" is left alone.
    r"(?m)^(?P<pre>[ \t]*(?:#[ \t]*)?(?:-[ \t]+)?uses:[ \t]*)"
    r"(?P<action>[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_./-]+)?)"
    r"@(?P<ref>[A-Za-z0-9_.-]+)"
    r"(?P<comment>[ \t]*#[^\n]*)?"
)
SEMVER = re.compile(r"^v?(\d+)(?:\.(\d+))?(?:\.(\d+))?$")
SHA = re.compile(r"^[0-9a-f]{40}$")
# Actions whose version-shaped refs name the toolchain they install, not a
# release of the action. Each such ref is a branch. `v1` (with the `v`) is
# still a release of the action, which takes a `toolchain:` input instead.
TOOLCHAIN_REF_ACTIONS = {"dtolnay/rust-toolchain"}
TOOLCHAIN_VERSION = re.compile(r"^\d+(\.\d+){0,2}$")


class Offline(Exception):
    """GitHub is unreachable (or the time budget is spent): stop looking up."""


DEADLINE = time.monotonic() + 60
NETWORK_ERRORS = ("could not resolve", "connection", "timed out", "timeout", "dial tcp", "proxy", "tls", "eof")


def gh_api(path: str) -> object | None:
    if time.monotonic() > DEADLINE:
        raise Offline("time budget spent")
    try:
        out = subprocess.run(
            ["gh", "api", "-H", "Accept: application/vnd.github+json", path],
            capture_output=True,
            # Explicit: Windows Pythons default to cp1252 and crash on gh's
            # UTF-8 output (release notes are full of emoji).
            encoding="utf-8",
            errors="replace",
            timeout=15,
            check=False,
        )
    except subprocess.TimeoutExpired as e:
        raise Offline("gh timed out") from e
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        if any(k in (out.stderr or "").lower() for k in NETWORK_ERRORS):
            raise Offline((out.stderr or "").strip().splitlines()[-1:])
        return None
    if not out.stdout:
        return None
    try:
        return json.loads(out.stdout)
    except ValueError:
        return None


def parse_time(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def semver_key(tag: str) -> tuple[int, int, int] | None:
    m = SEMVER.match(tag)
    if not m:
        return None
    return tuple(int(g or 0) for g in m.groups())  # type: ignore[return-value]


class Resolver:
    def __init__(self, min_age_days: int, same_major: bool) -> None:
        self.cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=min_age_days)
        self.same_major = same_major
        self.offline = False
        self.cache: dict[tuple[str, str], tuple[str, str] | None] = {}

    def resolve(self, repo: str, ref: str, comment: str | None) -> tuple[str, str] | None:
        """Return (sha, label) for repo, or None if it can't be resolved."""
        # A pinned SHA carries its original ref in the comment (`# v6.0.1` or `# stable`).
        if SHA.match(ref):
            label = (comment or "").lstrip(" \t#").split()[:1]
            ref = label[0] if label else ref
        sv = semver_key(ref)
        if repo.lower() in TOOLCHAIN_REF_ACTIONS and TOOLCHAIN_VERSION.match(ref):
            sv = None  # a branch named after the toolchain version
        major = sv[0] if (sv and self.same_major) else None
        key = (repo, ref if sv is None else f"<release:{major}>")
        if key not in self.cache:
            if sv is not None:
                self.cache[key] = self._newest_release(repo, major)
            else:
                self.cache[key] = self._branch_head(repo, ref)
        return self.cache[key]

    def _newest_release(self, repo: str, major: int | None = None) -> tuple[str, str] | None:
        releases = gh_api(f"repos/{repo}/releases?per_page=50")
        best: tuple[tuple[int, int, int], str] | None = None
        if isinstance(releases, list):
            for r in releases:
                if r.get("draft") or r.get("prerelease") or not r.get("published_at"):
                    continue
                if parse_time(r["published_at"]) > self.cutoff:
                    continue
                k = semver_key(r.get("tag_name", ""))
                if k and major is not None and k[0] != major:
                    continue
                if k and (best is None or k > best[0]):
                    best = (k, r["tag_name"])
        if best is None:
            return None
        commit = gh_api(f"repos/{repo}/commits/{best[1]}")
        if not isinstance(commit, dict) or not SHA.match(commit.get("sha", "")):
            return None
        return commit["sha"], best[1]

    def _branch_head(self, repo: str, branch: str) -> tuple[str, str] | None:
        until = self.cutoff.strftime("%Y-%m-%dT%H:%M:%SZ")
        commits = gh_api(f"repos/{repo}/commits?sha={branch}&until={until}&per_page=1")
        if not isinstance(commits, list) or not commits:
            return None
        sha = commits[0].get("sha", "")
        return (sha, branch) if SHA.match(sha) else None


def process(path: Path, resolver: Resolver, check: bool) -> tuple[int, int]:
    text = path.read_text(encoding="utf-8")
    changed = unresolved = 0

    def sub(m: re.Match[str]) -> str:
        nonlocal changed, unresolved
        action, ref = m["action"], m["ref"]
        words = (m["comment"] or "").lstrip(" \t#").split()
        if SHA.match(ref) and not words:
            return m.group(0)  # a bare SHA: deliberately pinned
        if len(words) > 1:
            return m.group(0)  # the comment gives a reason: a deliberate hold
        repo = "/".join(action.split("/")[:2])
        if resolver.offline:
            unresolved += 1
            return m.group(0)
        try:
            got = resolver.resolve(repo, ref, m["comment"])
        except Offline as e:
            resolver.offline = True
            print(f"  ! GitHub unreachable ({e}); remaining pins left unchanged", file=sys.stderr)
            unresolved += 1
            return m.group(0)
        if got is None:
            unresolved += 1
            print(f"  ! {path}: could not resolve {action}@{ref}; left unchanged", file=sys.stderr)
            return m.group(0)
        sha, label = got
        new = f"{m['pre']}{action}@{sha} # {label}"
        if new != m.group(0):
            changed += 1
            print(f"  ~ {path}: {action}@{ref} -> {sha[:12]} # {label}")
        return new

    new_text = USES.sub(sub, text)
    if not check and new_text != text:
        path.write_text(new_text, encoding="utf-8", newline="\n")
    return changed, unresolved


def main(argv: list[str]) -> int:
    check = "--check" in argv
    same_major = "--same-major" in argv
    argv = [a for a in argv if a not in ("--check", "--same-major")]
    min_age = 3
    if "--min-age-days" in argv:
        i = argv.index("--min-age-days")
        min_age = int(argv[i + 1])
        del argv[i : i + 2]
    if not argv:
        print(__doc__)
        return 2
    if shutil.which("gh") is None:
        print("pin_actions: `gh` not on PATH; action pins left unchanged.", file=sys.stderr)
        return 0
    resolver = Resolver(min_age, same_major)
    total_changed = 0
    for name in argv:
        p = Path(name)
        if p.is_file():
            c, _ = process(p, resolver, check)
            total_changed += c
    if check and total_changed:
        print(f"pin_actions: {total_changed} reference(s) not pinned to the current release.")
        return 1
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception as e:  # noqa: BLE001 - never fail a scaffold over pins
        print(f"pin_actions: unexpected error, pins left as they were: {e!r}", file=sys.stderr)
        sys.exit(0)
