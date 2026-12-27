#!/usr/bin/env python3
"""
check_pin_actions.py — regression checks for tools/pin_actions.py.

Runs the real rewrite over one-line workflows with a stubbed GitHub API (no
network), and compares the result. Run after changing pin_actions.py:

    python3 tools/check_pin_actions.py
"""
from __future__ import annotations

import contextlib
import io
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pin_actions  # noqa: E402

OLD, V1, V6, V7, STABLE, R198 = ("0" * 40, "1" * 40, "6" * 40, "7" * 40, "a" * 40, "b" * 40)
RUST = "dtolnay/rust-toolchain"


def release(tag: str) -> dict:
    return {"tag_name": tag, "published_at": "2022-07-15T18:16:27Z", "draft": False, "prerelease": False}


def fake_api(path: str) -> object | None:
    """dtolnay/rust-toolchain has one release (v1) and a branch per version."""
    table = {
        f"repos/{RUST}/releases": [release("v1")],
        f"repos/{RUST}/commits/v1": {"sha": V1},
        f"repos/{RUST}/commits?sha=stable": [{"sha": STABLE}],
        f"repos/{RUST}/commits?sha=1.98.0": [{"sha": R198}],
        f"repos/{RUST}/commits?sha=1.98": [{"sha": R198}],
        "repos/actions/checkout/releases": [release("v7.0.1"), release("v6.1.0")],
        "repos/actions/checkout/commits/v7.0.1": {"sha": V7},
        "repos/actions/checkout/commits/v6.1.0": {"sha": V6},
    }
    key = path.split("&", 1)[0] if "?sha=" in path else path.split("?", 1)[0]
    return table.get(key)


# (name, same_major, `uses:` value before, expected after)
CASES = [
    ("Rust version pin stays on its version", False, f"{RUST}@{R198} # 1.98.0", f"{RUST}@{R198} # 1.98.0"),
    ("same with --same-major", True, f"{RUST}@{R198} # 1.98.0", f"{RUST}@{R198} # 1.98.0"),
    ("older commit of the version's branch is refreshed", False, f"{RUST}@{OLD} # 1.98.0", f"{RUST}@{R198} # 1.98.0"),
    ("Rust version branch ref is pinned as that version", False, f"{RUST}@1.98.0", f"{RUST}@{R198} # 1.98.0"),
    ("two-part Rust version", False, f"{RUST}@1.98", f"{RUST}@{R198} # 1.98"),
    ("unknown Rust version is left unchanged", False, f"{RUST}@{OLD} # 1.42.0", f"{RUST}@{OLD} # 1.42.0"),
    ("stable branch", False, f"{RUST}@stable", f"{RUST}@{STABLE} # stable"),
    ("the action's own v1 is still a release", False, f"{RUST}@v1", f"{RUST}@{V1} # v1"),
    ("ordinary action moves to the newest release", False, "actions/checkout@v6", f"actions/checkout@{V7} # v7.0.1"),
    ("--same-major holds the major", True, "actions/checkout@v6", f"actions/checkout@{V6} # v6.1.0"),
    ("a version without `v` is a release elsewhere", False, f"actions/checkout@{OLD} # 6.0.0", f"actions/checkout@{V7} # v7.0.1"),
    ("a comment with a reason is a hold", False, f"actions/checkout@{OLD} # v6.0.0 until #1", f"actions/checkout@{OLD} # v6.0.0 until #1"),
    ("a bare SHA is a hold", False, f"actions/checkout@{OLD}", f"actions/checkout@{OLD}"),
]

pin_actions.gh_api = fake_api
failures = []
with tempfile.TemporaryDirectory() as d:
    for name, same_major, before, after in CASES:
        wf = Path(d) / "wf.yml"
        wf.write_text(f"      - uses: {before}\n", encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            pin_actions.process(wf, pin_actions.Resolver(3, same_major), check=False)
        got = wf.read_text(encoding="utf-8").strip().removeprefix("- uses: ")
        if got != after:
            failures.append(f"{name}: expected {after!r}, got {got!r}")

if failures:
    print("\n".join(failures))
    print(f"FAIL: {len(failures)} of {len(CASES)}")
    sys.exit(1)
print(f"OK: {len(CASES)} checks")
