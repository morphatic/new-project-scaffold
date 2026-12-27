#!/usr/bin/env python3
"""
check_prune_cargo_targets.py — checks for tools/prune_cargo_targets.py.

Builds small real crates with cargo in a temp folder and runs the real script
on them, with real builds and test runs in progress. Never touches ~/dev.
Run after any change to the script (Windows only, needs cargo and git):

    python3 tools/check_prune_cargo_targets.py
"""
# cspell:ignore CACHEDIR libsample millis mklink profraw rlib
from __future__ import annotations

import contextlib
import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# No background file watcher (a global core.fsmonitor=true) in the test repos:
# each one outlives its repo and holds about 46 MB.
os.environ.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="core.fsmonitor", GIT_CONFIG_VALUE_0="false")

sys.path.insert(0, str(Path(__file__).resolve().parent))
import prune_cargo_targets as prune  # noqa: E402

SCRIPT = Path(prune.__file__)
ENV = {k: v for k, v in os.environ.items() if not k.startswith("CARGO_") or k == "CARGO_HOME"}
TINY = "0.000001"  # 1 kB: every real build is over it
failures = 0


def ok(name: str, passed: bool, detail: str = "") -> None:
    global failures
    print(f"{'ok  ' if passed else 'FAIL'} {name}" + ("" if passed else f"\n     {detail}"), flush=True)
    failures += not passed


def write(path: Path, text: str = "x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def run(*cmd: object, cwd: Path) -> None:
    subprocess.run([str(c) for c in cmd], cwd=cwd, env=ENV, check=True, capture_output=True)


def crate(folder: Path) -> Path:
    write(folder / "Cargo.toml", '[package]\nname = "sample"\nversion = "0.0.0"\nedition = "2021"\n[workspace]\n')
    write(folder / "src" / "lib.rs", "")
    run("cargo", "build", "--offline", cwd=folder)
    return folder


def script(root: Path, *args: str) -> tuple[int, str]:
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), "--log", str(root / "prune.log"), *args],
        capture_output=True, encoding="utf-8", errors="replace",
    )
    return proc.returncode, proc.stdout + proc.stderr


@contextlib.contextmanager
def in_progress(folder: Path, *cmd: str):
    """Run a cargo command that writes `started`, then waits until `stop` exists."""
    started, stop = folder / "started", folder / "stop"
    proc = subprocess.Popen([*cmd, "--offline"], cwd=folder, env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.time() + 40
        while not started.exists():
            if time.time() > deadline or proc.poll() is not None:
                raise RuntimeError(f"{cmd} did not start in {folder}")
            time.sleep(0.05)
        yield
    finally:
        write(stop)
        proc.wait(timeout=40)
        started.unlink(missing_ok=True)
        stop.unlink()


WAIT = """fn {name}() {{
    std::fs::write("started", "x").unwrap();
    for _ in 0..600 {{
        if std::path::Path::new("stop").exists() {{ return; }}
        std::thread::sleep(std::time::Duration::from_millis(100));
    }}
}}
"""


def check_what_is_removed(tmp: Path) -> None:
    root = tmp / "removal"
    app = crate(root / "app")
    target = app / "target"
    run("cargo", "build", "--release", "--offline", cwd=app)
    keep = [
        write(target / "svg" / "review.svg"),
        write(target / "loose.txt"),
        write(target / "doc" / "index.html"),
        write(target / "wasm32-unknown-unknown" / "debug" / "app.wasm"),
        write(target / "llvm-cov" / "html" / "index.html"),
        write(target / "llvm-cov-target" / "run.profraw"),
        target / "release" / "libsample.rlib",
    ]
    cov = write(target / "llvm-cov-target" / "debug" / "deps" / "small.rlib")
    write(target / "llvm-cov-target" / "CACHEDIR.TAG", "Signature: 8a477f597d28d172789f06886806bc55\n")
    nested = crate(root / "mono" / "api") / "target" / "debug"
    not_cargo = write(root / "java" / "target" / "debug" / "big.bin", "x" * 5000)
    vendored = write(root / "web" / "node_modules" / "m" / "target" / "debug" / "big.bin", "x" * 5000)
    write(vendored.parents[2] / "Cargo.toml", "")
    debug = target / "debug"

    rc, out = script(root)
    ok("under the default 20 GB limit nothing is removed", rc == 0 and debug.exists() and nested.exists(), out)
    size = prune.folder_size(debug)
    rc, out = script(app, "--limit-gb", repr(size / prune.GB))
    ok("exactly at the limit is not over it", rc == 0 and debug.exists(), out)

    (root / "prune.log").unlink()
    rc, out = script(root, "--limit-gb", TINY, "--dry-run")
    ok("--dry-run reports both builds", rc == 0 and out.count("would remove") == 2, out)
    ok("--dry-run removes and logs nothing", debug.exists() and nested.exists() and not (root / "prune.log").exists(), out)

    rc, out = script(root, "--limit-gb", TINY)
    ok("over the limit, target/debug is removed", rc == 0 and not debug.exists(), out)
    ok("a nested target is found and cleaned", not nested.exists(), out)
    missing = [str(p) for p in keep if not p.exists()]
    ok("only debug is removed", not missing, f"missing: {missing}")
    ok("llvm-cov-target is measured on its own (under the limit: kept)", cov.exists(), out)
    ok("a target without Cargo.toml, or in node_modules, is left alone", not_cargo.exists() and vendored.exists(), out)
    log = (root / "prune.log").read_text(encoding="utf-8")
    ok("the log says what was removed and how much", log.count("removed ") == 2 and "freed " in log, log)

    write(cov, "x" * 5000)
    rc, out = script(root, "--limit-gb", TINY)
    ok("an oversized llvm-cov-target/debug is removed", rc == 0 and not cov.exists(), out)
    missing = [str(p) for p in keep if not p.exists()]
    ok("coverage data and reports are kept", not missing, f"missing: {missing}")


def check_junction(tmp: Path) -> None:
    root = tmp / "junction"
    outside = write(tmp / "outside" / "debug" / "big.bin", "x" * 5000)
    write(root / "app" / "Cargo.toml", "")
    link, real = (str(p).replace("/", "\\") for p in (root / "app" / "target", tmp / "outside"))
    run("cmd", "/c", "mklink", "/J", link, real, cwd=tmp)
    rc, out = script(root, "--limit-gb", TINY)
    ok("a target that links elsewhere is not followed", rc == 0 and outside.exists(), out)


def check_running(tmp: Path) -> None:
    root = tmp / "running"
    main = crate(root / "main")
    write(main / ".gitignore", "target\nstarted\nstop\n")
    for cmd in (
        ["init", "-q"], ["add", "-A"],
        ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath=none", "commit", "-qm", "x"],
        ["worktree", "add", "-q", "../wt"],
    ):
        run("git", *cmd, cwd=main)
    worktree = crate(root / "wt")
    debugs = [main / "target" / "debug", worktree / "target" / "debug"]

    # A build: cargo itself holds the lock while the build script runs.
    ok("no lock is reported when nothing runs", prune.held_lock(worktree / "target") is None)
    write(worktree / "build.rs", WAIT.format(name="main"))
    with in_progress(worktree, "cargo", "build"):
        ok("cargo's lock is seen during a build", prune.held_lock(worktree / "target") is not None)
        other = crate(root / "other") / "target" / "debug"
        rc, out = script(root, "--limit-gb", TINY)
        ok("a repo with a build running is skipped, with its other worktrees",
           rc == 0 and all(d.exists() for d in debugs) and out.count("skipped ") == 2, out)
        ok("another repo is still cleaned", not other.exists(), out)
    (worktree / "build.rs").unlink()

    # A test run: compiled, so no lock is held. Only the process shows it.
    write(worktree / "src" / "lib.rs", "#[test]\n" + WAIT.format(name="waits"))
    with in_progress(worktree, "cargo", "test", "--lib"):
        ok("cargo holds no lock while tests run (why processes are checked)",
           prune.held_lock(worktree / "target") is None)
        rc, out = script(root, "--limit-gb", TINY)
        ok("a repo with tests running is skipped",
           rc == 0 and all(d.exists() for d in debugs) and out.count("skipped ") == 2, out)

    rc, out = script(root, "--limit-gb", TINY)
    ok("both are cleaned once nothing runs", rc == 0 and not any(d.exists() for d in debugs), out)


def check_failures(tmp: Path) -> None:
    root = tmp / "failures"
    debug = crate(root / "app") / "target" / "debug"

    def no_list() -> list[dict]:
        raise RuntimeError("no list")

    real, prune.list_processes = prune.list_processes, no_list
    raised = False
    try:
        prune.prune(root, 1000, False, lambda line: None)
    except RuntimeError:
        raised = True
    finally:
        prune.list_processes = real
    ok("nothing is removed when processes can't be listed", raised and debug.exists())

    write(root / "app" / "Cargo.toml", "not toml [")
    rc, out = script(root, "--limit-gb", TINY)
    ok("a failed clean is reported and exits 1", rc == 1 and "FAILED" in out and debug.exists(), out)


def main() -> int:
    if sys.platform != "win32":
        print("check_prune_cargo_targets.py: Windows only", file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory(prefix="prune-check-") as tmp:
        # Side by side: each works in its own folder.
        checks = (check_what_is_removed, check_junction, check_running, check_failures)
        with ThreadPoolExecutor(len(checks)) as pool:
            for result in [pool.submit(check, Path(tmp).resolve()) for check in checks]:
                result.result()
    print(f"\n{failures} failed" if failures else "\nall passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
