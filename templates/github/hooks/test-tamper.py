#!/usr/bin/env python3
"""
test-tamper.py — refuse commits that weaken the test suite without saying so.

Standards v1 (morphatic/new-project-scaffold#9, #10): tests are the
specification. The worst failure mode of agent-driven work is a green suite
that no longer checks anything, so these changes are refused unless the
commit explains them:

  1. a skip / focus / disable marker ADDED to a test file
     (.skip, .only, xit, #[ignore], @pytest.mark.skip, @wip, ...);
  2. a test function DELETED (net fewer test definitions in a test file);
  3. a tolerance CHANGED: a line that mentions a tolerance (epsilon, tol,
     orb, delta, precision, toBeCloseTo, assert_relative_eq, ...) whose
     numeric value was edited;
  4. a fixture or snapshot EDITED or DELETED (adding new ones is fine).

Allowed without explanation: environment-gated tests that run when a key is
present (`it.runIf(...)`, `describe.runIf(...)`, `skipIf` / `skipif` whose
condition reads the environment). They are a named category in AGENTS.md.

To make one of these changes on purpose, say why in the commit message with
a trailer, which stays in history:

    Test-Change: tolerance widened to 1e-9 per the SOFA comparison in #42

(The legacy inline marker `tdd-guard: allow-skip` on the added line also
allows a skip.) Morgan still approves the PR; the trailer makes the change
visible rather than silent.

Usage:
  lefthook commit-msg:  python3 .github/hooks/test-tamper.py <commit-msg-file>
                        (checks the staged diff)
  CI:                   python3 .github/hooks/test-tamper.py --range <base>...HEAD
                        (checks a PR's whole diff; a trailer in any commit of
                        the range explains it)

This replaces the Claude-only `tdd-guard` hook with a git-level check that
binds every agent and human, and extends it to cases 2-4.
"""
# cspell:ignore xtest ulps rtol allclose adoc morphatic
from __future__ import annotations

import re
import subprocess
import sys

TRAILER = re.compile(r"(?im)^Test-Change:[ \t]*\S")
INLINE_MARKER = "tdd-guard: allow-skip"

TEST_PATH = re.compile(
    r"(^|/)(tests?|spec|__tests__|features)/"
    r"|(^|/)test_[^/]+\.py$|_test\.(py|go|rs)$|_spec\.rb$"
    r"|\.(test|spec)\.[cm]?[jt]sx?$|\.feature$"
)
# A fixture is test DATA under a fixture-ish directory (README files and
# generator sources living alongside it are not), or any snapshot file.
FIXTURE_DIR = re.compile(r"(^|/)(fixtures?|testdata|test-data|__snapshots__|snapshots|golden)/|(^|/)tests?/data/")
FIXTURE_EXT = re.compile(r"\.(json|jsonl|ndjson|csv|tsv|ya?ml|toml|txt|dat|bin|xml|html|svg|png|snap|golden|out|expected)$", re.I)


class _Fixture:
    @staticmethod
    def search(path: str) -> bool:
        return bool(path.endswith(".snap") or (FIXTURE_DIR.search(path) and FIXTURE_EXT.search(path)))


FIXTURE_PATH = _Fixture()

DOC_EXT = re.compile(r"\.(md|markdown|rst|txt|adoc)$", re.I)

JS = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts")
PY = (".py",)
SKIPS: list[tuple[re.Pattern[str], str, tuple[str, ...]]] = [
    (re.compile(p), name, exts)
    for p, name, exts in [
        (r"\.skip\s*\(", ".skip(...)", JS),
        (r"\.only\s*\(", ".only(...) (focus skips the rest)", JS),
        (r"\bx(it|describe|test)\s*\(", "xit/xdescribe/xtest(...)", JS),
        (r"\bf(it|describe)\s*\(", "fit/fdescribe(...) (focus skips the rest)", JS),
        (r"\.todo\s*\(", ".todo(...)", JS),
        (r"@pytest\.mark\.(skip|xfail)\b", "@pytest.mark.skip / xfail", PY),
        (r"@unittest\.skip", "@unittest.skip", PY),
        (r"\bpytest\.skip\s*\(", "pytest.skip(...)", PY),
        (r"^\s*@skip(If|Unless)?\b", "@skip decorator", PY),
        (r"#\[ignore\b", "#[ignore]", (".rs",)),
        (r"\bt\.Skip(Now)?\s*\(", "t.Skip / t.SkipNow", (".go",)),
        (r"@(Ignore|Disabled)\b", "@Ignore / @Disabled", (".java", ".kt", ".kts", ".scala", ".groovy")),
        (r"^\s*@(skip|ignore|wip)\b", "@skip / @ignore / @wip tag", (".feature",)),
        (r"\bskip\s*[:(]", "skip / skip:", (".rb",)),
    ]
]
# Conditional skips are allowed when the condition reads the environment.
SKIPIF = re.compile(r"\.skipIf\s*\(|@pytest\.mark\.skipif\b")
ENV_READ = re.compile(r"process\.env|import\.meta\.env|os\.environ|os\.getenv|getenv\(|std::env|env::var")

TEST_DEF = re.compile(
    r"^\s*(?:"
    r"#\[(?:tokio::)?test\b"                              # Rust
    r"|(?:async\s+)?def\s+test_\w*"                        # Python
    r"|func\s+Test\w*\s*\("                                # Go
    r"|(?:it|test)(?:\s*\.\s*\w+(?:\s*\([^)]*\))?)*\s*\("  # JS/TS: it(, it.skip(, it.runIf(x)(, test.each(t)(
    r"|Scenario(?: Outline)?:"                             # Gherkin
    r"|@Test\b"                                            # JVM
    r")"
)
TOLERANCE_WORD = re.compile(
    r"(?i)\b(tol|tolerance|eps|epsilon|delta|orb|precision|ulps?|max_?err\w*|atol|rtol|abs_?tol|rel_?tol|places)\b"
    r"|toBeCloseTo|assert_(?:relative|abs_diff|ulps)_eq|approx|assertAlmostEqual|isclose|allclose"
)
TOLERANCE_CONST = re.compile(r"\b[A-Z0-9_]*(TOL|TOLERANCE|EPS|EPSILON|ULPS?)[A-Z0-9_]*\b\s*(:\s*[\w<>:\[\]]+\s*)?=")
NUMBER = re.compile(r"(?<![\w.])[-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?(?![\w.])", re.I)


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], capture_output=True, encoding="utf-8", errors="replace", check=True
    ).stdout


def parse_diff(diff: str) -> dict[str, dict]:
    """{path: {"status", "added": [...], "removed": [...], "pairs": [(old, new)]}}"""
    files: dict[str, dict] = {}
    cur = None
    removed_block: list[str] = []
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            cur = None
            continue
        if line.startswith("+++ "):
            path = line[4:]
            if path == "/dev/null":
                continue
            path = path[2:] if path.startswith("b/") else path
            cur = files.setdefault(path, {"status": "M", "added": [], "removed": [], "pairs": []})
            continue
        if line.startswith("--- "):
            old = line[4:]
            if old == "/dev/null":
                cur = None  # new file: status set when +++ arrives
            continue
        if line.startswith("deleted file"):
            continue
        if cur is None:
            continue
        if line.startswith("@@"):
            removed_block = []
        elif line.startswith("-"):
            cur["removed"].append(line[1:])
            removed_block.append(line[1:])
        elif line.startswith("+"):
            cur["added"].append(line[1:])
            if removed_block:
                cur["pairs"].append((removed_block.pop(0), line[1:]))
    return files


def statuses(name_status: str) -> dict[str, str]:
    out = {}
    for line in name_status.splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            out[parts[-1]] = parts[0][0]
    return out


def find_problems(diff: str, name_status: str) -> list[str]:
    problems: list[str] = []
    files = parse_diff(diff)
    st = statuses(name_status)
    for path, status in st.items():
        if status == "D" and (TEST_PATH.search(path) or FIXTURE_PATH.search(path)):
            kind = "fixture/snapshot" if FIXTURE_PATH.search(path) else "test file"
            problems.append(f"{path}: {kind} deleted")
    for path, d in files.items():
        status = st.get(path, "M")
        ext = "." + path.rsplit(".", 1)[-1] if "." in path else ""
        if FIXTURE_PATH.search(path) and status not in ("A",):
            problems.append(f"{path}: fixture/snapshot edited")
            continue
        # Docs that live under tests/ (a data README) are prose, not tests.
        is_test = bool(TEST_PATH.search(path)) and not DOC_EXT.search(path)
        if is_test:
            for line in d["added"]:
                if INLINE_MARKER in line:
                    continue
                for rx, name, exts in SKIPS:
                    if ext in exts and rx.search(line):
                        problems.append(f"{path}: adds {name}: {line.strip()[:80]}")
                if SKIPIF.search(line) and not ENV_READ.search(line):
                    problems.append(f"{path}: adds a conditional skip not gated on the environment: {line.strip()[:80]}")
            removed_defs = sum(1 for l in d["removed"] if TEST_DEF.search(l))
            added_defs = sum(1 for l in d["added"] if TEST_DEF.search(l))
            if removed_defs > added_defs:
                problems.append(f"{path}: {removed_defs - added_defs} test definition(s) removed")
        for old, new in d["pairs"]:
            # In tests, any tolerance-bearing line counts. In source, only a
            # tolerance *constant* (TOLERANCE, MAX_EPSILON, ...): domain values
            # such as an astrological orb are legitimately edited there.
            rx = TOLERANCE_WORD if is_test else TOLERANCE_CONST
            if rx.search(old) and rx.search(new):
                if NUMBER.findall(old) != NUMBER.findall(new):
                    problems.append(f"{path}: tolerance changed: {old.strip()[:60]!r} -> {new.strip()[:60]!r}")
    return problems


def main(argv: list[str]) -> int:
    if argv[:1] == ["--range"] and len(argv) == 2:
        rng = argv[1]
        diff = git("diff", "-U0", "--no-color", "-M", rng)
        name_status = git("diff", "--name-status", "-M", rng)
        log_range = rng.replace("...", "..")
        messages = git("log", "--format=%B", log_range)
        where = f"the commits in {rng}"
    elif len(argv) == 1:
        diff = git("diff", "--cached", "-U0", "--no-color", "-M")
        name_status = git("diff", "--cached", "--name-status", "-M")
        with open(argv[0], encoding="utf-8", errors="replace") as f:
            messages = f.read()
        where = "the commit message"
    else:
        print(__doc__)
        return 2

    problems = find_problems(diff, name_status)
    if not problems:
        return 0
    if TRAILER.search(messages):
        print("test-tamper: test changes explained by a Test-Change trailer:")
        for p in problems:
            print(f"  - {p}")
        return 0
    print("test-tamper: these changes weaken or alter the test suite:\n")
    for p in problems:
        print(f"  - {p}")
    print(
        "\nTests are the specification (AGENTS.md § Testing). If the code is wrong, fix the code."
        f"\nIf this change is deliberate, explain it with a trailer in {where}:"
        "\n\n    Test-Change: <why, with the spec section or issue>\n"
    )
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
