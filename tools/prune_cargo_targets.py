#!/usr/bin/env python3
"""
prune_cargo_targets.py — clear oversized Cargo dev builds under ~/dev.

    python3 tools/prune_cargo_targets.py --dry-run     # report only
    python3 tools/prune_cargo_targets.py               # clean what is over the limit
    python3 tools/prune_cargo_targets.py --root DIR --limit-gb 5

Cargo never deletes old build output, so `target/debug` only grows (#50).
`install.sh` registers this script as a weekly Windows scheduled task.

For every `target/` that sits beside a `Cargo.toml` (worktrees and nested
crates included), `target/debug` and `target/llvm-cov-target/debug` are
measured separately, and each one over the limit is removed with
`cargo clean --profile dev`. Nothing else in `target/` is touched: release
builds, docs, coverage reports and files a project keeps there all stay. (That
is why it doesn't use `cargo llvm-cov clean`, which also deletes the reports in
`target/llvm-cov`.) The cost is one full rebuild.

A repo with a build or test run in progress is skipped, along with all its
worktrees. `cargo clean` doesn't check for this itself: it deletes files under
a running build. Two checks are needed, because cargo releases its locks once
compiling is done and holds none while `cargo test` runs the tests:
  - a cargo lock file in the target folder is held, or
  - a process runs from the target folder, or a Rust build tool names the
    project on its command line.
If the running processes can't be listed, nothing is removed.

Real runs append to %LOCALAPPDATA%/new-project-scaffold/prune_cargo_targets.log.
Exit status: 0 = done (skipped repos included), 1 = something failed.
Windows only. Checks: python3 tools/check_prune_cargo_targets.py
"""
# cspell:ignore creationflags NBLCK pythonw rustdoc subfolders UNLCK
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import stat
import subprocess
import sys
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

LIMIT_GB = 20.0
GB = 10**9
SKIP_DIRS = {".git", "node_modules", ".venv", "venv"}
LOCK_NAMES = (".cargo-lock", ".cargo-build-lock", ".cargo-artifact-lock")
BUILD_TOOLS = ("cargo", "rustc", "rustdoc", "clippy-driver", "link.exe", "lld-link", "rust-lld")
# The task runs under pythonw: without this, each child flashes a console.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def default_log() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "new-project-scaffold" / "prune_cargo_targets.log"


def norm(path: object) -> str:
    """Comparable form. Not os.path.normcase: MSYS2's Python uses `/` there."""
    return str(path).replace("/", "\\").replace("\\\\?\\", "").lower()


def is_link(entry: os.DirEntry) -> bool:
    """Symlink or junction: never followed, so nothing outside is touched."""
    attrs = entry.stat(follow_symlinks=False).st_file_attributes
    return bool(attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def subdirs(folder: Path) -> list[Path]:
    """Real (not linked) subfolders; empty if the folder can't be read."""
    out = []
    try:
        with os.scandir(folder) as entries:
            for e in entries:
                try:
                    if e.is_dir(follow_symlinks=False) and not is_link(e):
                        out.append(Path(e.path))
                except OSError:
                    continue
    except OSError:
        pass
    return out


def find_targets(root: Path) -> list[Path]:
    found, stack = [], [root]
    while stack:
        folder = stack.pop()
        for sub in subdirs(folder):
            if sub.name in SKIP_DIRS:
                continue
            if sub.name == "target" and (folder / "Cargo.toml").is_file():
                found.append(sub)
            else:
                stack.append(sub)
    return sorted(found)


def folder_size(folder: Path) -> int:
    total, stack = 0, [str(folder)]
    while stack:
        try:
            with os.scandir(stack.pop()) as entries:
                for e in entries:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            if not is_link(e):
                                stack.append(e.path)
                        else:
                            total += e.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def repo_key(target: Path) -> str:
    """Same value for every worktree of a repo; the project folder if not in git."""
    try:
        proc = subprocess.run(
            ["git", "-C", str(target.parent), "rev-parse", "--path-format=absolute", "--git-common-dir"],
            capture_output=True, encoding="utf-8", errors="replace", check=False, creationflags=NO_WINDOW,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return norm(proc.stdout.strip())
    except OSError:
        pass
    return norm(target.parent)


def held_lock(target: Path) -> Path | None:
    """The first cargo lock file under `target` that another process holds."""
    import msvcrt

    level1 = subdirs(target)  # target/<profile>, target/<triple>, llvm-cov-target
    for folder in level1 + [d for sub in level1 for d in subdirs(sub)]:
        for name in LOCK_NAMES:
            lock = folder / name
            if not lock.is_file():
                continue
            try:
                with open(lock, "r+b") as f:
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                return lock
    return None


def list_processes() -> list[dict]:
    """Name, ExecutablePath and CommandLine of every process. Raises on failure."""
    script = (
        "$ErrorActionPreference='Stop';"
        "[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false);"
        "Get-CimInstance Win32_Process | Select-Object Name,ExecutablePath,CommandLine | ConvertTo-Json -Compress"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True, encoding="utf-8", errors="replace", check=False, timeout=120, creationflags=NO_WINDOW,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"could not list processes: {proc.stderr.strip()[:300]}")
    found = json.loads(proc.stdout)
    # This script and PowerShell are always running, so a shorter list is wrong.
    if not isinstance(found, list) or len(found) < 2:
        raise RuntimeError("could not list processes: the list came back empty")
    return found


def using_process(target: Path, processes: list[dict]) -> str | None:
    """The name of a process that is building or running from `target`."""
    inside, project = norm(target) + "\\", norm(target.parent) + "\\"
    for p in processes:
        name = p.get("Name") or "?"
        if norm(p.get("ExecutablePath") or "").startswith(inside):
            return name
        if name.lower().startswith(BUILD_TOOLS) and project in norm(p.get("CommandLine") or ""):
            return name
    return None


def busy_reason(targets: list[Path], processes: list[dict]) -> str | None:
    for target in targets:
        lock = held_lock(target)
        if lock:
            return f"build running, {lock} is locked"
        name = using_process(target, processes)
        if name:
            return f"{name} is running for {target.parent}"
    return None


def find_cargo() -> str:
    found = shutil.which("cargo") or shutil.which("cargo", path=str(Path.home() / ".cargo" / "bin"))
    if not found:
        raise RuntimeError("cargo not found on PATH or in ~/.cargo/bin")
    return found


def cargo_clean(cargo: str, manifest: Path, target_dir: Path) -> str | None:
    """Remove `target_dir`/debug. Returns an error message, or None."""
    # Run from the home folder with cargo's variables dropped, so neither the
    # project's .cargo/config.toml nor this shell can point cargo elsewhere.
    env = {
        k: v for k, v in os.environ.items()
        if k == "CARGO_HOME" or not (k.startswith("CARGO_") or k == "RUSTUP_TOOLCHAIN")
    }
    proc = subprocess.run(
        [cargo, "clean", "--profile", "dev", "--offline", "--color", "never",
         "--manifest-path", str(manifest), "--target-dir", str(target_dir)],
        cwd=Path.home(), env=env, capture_output=True, encoding="utf-8", errors="replace",
        check=False, creationflags=NO_WINDOW,
    )
    return None if proc.returncode == 0 else " ".join(proc.stderr.split())[:500]


def prune(root: Path, limit: int, dry_run: bool, say) -> int:
    targets = find_targets(root)
    # (target, folder given to cargo as --target-dir). Each has its own `debug`.
    builds = [(t, d) for t in targets for d in (t, t / "llvm-cov-target")]
    builds = [(t, d) for t, d in builds if (d / "debug") in subdirs(d)]
    with ThreadPoolExecutor(4) as pool:
        sizes = list(pool.map(lambda b: folder_size(b[1] / "debug"), builds))
    over = [(t, d, size) for (t, d), size in zip(builds, sizes) if size > limit]
    say(f"{len(targets)} target folders under {root}, {len(over)} dev builds over {limit / GB:g} GB")
    if not over:
        return 0

    cargo = find_cargo()
    repos: dict[str, list[Path]] = {}
    for target in targets:
        repos.setdefault(repo_key(target), []).append(target)
    repo_of = {t: members for members in repos.values() for t in members}

    failed, freed = 0, 0
    for target, target_dir, size in over:
        debug = target_dir / "debug"
        # Asked again for each folder: a clean can take minutes.
        reason = busy_reason(repo_of[target], list_processes())
        if reason:
            say(f"skipped {debug} ({size / GB:.1f} GB): {reason}")
            continue
        if dry_run:
            say(f"would remove {debug} ({size / GB:.1f} GB)")
            freed += size
            continue
        error = cargo_clean(cargo, target.parent / "Cargo.toml", target_dir)
        left = folder_size(debug) if debug.exists() else 0
        freed += size - left
        if error or left:
            failed += 1
            say(f"FAILED {debug}: {(size - left) / GB:.1f} GB removed, {left / GB:.1f} GB left. {error or ''}".rstrip())
        else:
            say(f"removed {debug} ({size / GB:.1f} GB)")
    say(f"{'would free' if dry_run else 'freed'} {freed / GB:.1f} GB")
    return 1 if failed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Clear oversized Cargo dev builds.")
    parser.add_argument("--root", type=Path, default=Path.home() / "dev", help="folder to search (default: ~/dev)")
    parser.add_argument("--limit-gb", type=float, default=LIMIT_GB, help=f"default: {LIMIT_GB:g}")
    parser.add_argument("--log", type=Path, default=default_log())
    parser.add_argument("--dry-run", action="store_true", help="report only; nothing is removed or logged")
    args = parser.parse_args()
    if sys.platform != "win32":
        print("prune_cargo_targets.py: Windows only", file=sys.stderr)
        return 1

    def say(line: str) -> None:
        if sys.stdout:  # None under pythonw
            print(line, flush=True)
        if not args.dry_run:
            args.log.parent.mkdir(parents=True, exist_ok=True)
            with open(args.log, "a", encoding="utf-8") as f:
                f.write(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S}  {line}\n")

    try:
        if not args.root.is_dir():
            raise RuntimeError(f"{args.root} is not a folder")
        return prune(args.root.resolve(), int(args.limit_gb * GB), args.dry_run, say)
    except Exception:  # nobody sees the scheduled task's output: log it
        say("FAILED " + traceback.format_exc().strip())
        return 1


if __name__ == "__main__":
    sys.exit(main())
