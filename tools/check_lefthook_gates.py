#!/usr/bin/env python3
"""
check_lefthook_gates.py — regression checks for the scaffold's git-level gates:
templates/github/hooks/test-tamper.py, dod-evidence.py, and the pre-push hooks
no-push-to-protected.sh, docs-only-push.sh and run-tests.sh.

Builds throwaway git repos, stages a change or pushes to a local remote, and
asserts whether each check refuses it. Run after changing any of them:

    python3 tools/check_lefthook_gates.py            # everything
    python3 tools/check_lefthook_gates.py commit     # one half: test-tamper and dod-evidence
    python3 tools/check_lefthook_gates.py push       # the other: pre-push hooks and lefthook.yml

The halves share nothing, so they can run at the same time.
"""
# cspell:ignore goldens untick muls backticked pytestmark vitest vite addopts naddopts regen AYANAMSHA ephe sepl testpaths ntestpaths ARCSEC justfile unpushed
from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TAMPER = ROOT / "templates" / "github" / "hooks" / "test-tamper.py"
DOD = ROOT / "templates" / "github" / "hooks" / "dod-evidence.py"
PUSH = ROOT / "templates" / "github" / "hooks" / "no-push-to-protected.sh"
LEFTHOOK = shutil.which("lefthook") or sys.exit("lefthook not found: pnpm add -g lefthook")


# A global core.fsmonitor=true starts a background watcher (about 46 MB) in every
# repo git touches, and it outlives the repo. Hundreds of test repos ran this
# machine out of memory, so it's off for everything started from here.
# The identity is set here too, which saves two git calls per repo.
_config = {"core.fsmonitor": "false", "user.email": "t@t", "user.name": "t"}
os.environ["GIT_CONFIG_COUNT"] = str(len(_config))
for _i, (_key, _value) in enumerate(_config.items()):
    os.environ.update({f"GIT_CONFIG_KEY_{_i}": _key, f"GIT_CONFIG_VALUE_{_i}": _value})
WORK = tempfile.TemporaryDirectory(prefix="gates-", ignore_cleanup_errors=True)  # removed on exit

sys.dont_write_bytecode = True  # new-project copies templates/github whole, __pycache__ included
_spec = importlib.util.spec_from_file_location("test_tamper", TAMPER)
HOOK = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(HOOK)


def sh(cwd: Path, *args: str) -> None:
    subprocess.run(args, cwd=cwd, check=True, capture_output=True)


def repo(files: dict[str, str]) -> Path:
    d = Path(tempfile.mkdtemp(dir=WORK.name))
    sh(d, "git", "init", "-q", "-b", "main")
    for name, text in files.items():
        p = d / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8", newline="\n")
    sh(d, "git", "add", "-A")
    sh(d, "git", "commit", "-qm", "base", "--no-verify")
    return d


def stage(d: Path, files: dict[str, str | None]) -> None:
    for name, text in files.items():
        p = d / name
        if text is None:
            p.unlink()
        else:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8", newline="\n")
    sh(d, "git", "add", "-A")


def tamper(d: Path, message: str = "test: change") -> int:
    msg = d / ".git" / "MSG"
    msg.write_text(message, encoding="utf-8")
    return run_tamper(d, str(msg))


def run_tamper(d: Path, *args: str) -> int:
    try:
        p = subprocess.run([sys.executable, str(TAMPER), *args], cwd=d, capture_output=True, text=True, encoding="utf-8", timeout=30)
    except subprocess.TimeoutExpired:
        return 98
    # A Python crash also exits 1; don't count it as a refusal.
    return 99 if "Traceback" in p.stderr else p.returncode


TS_BASE = "describe('a', () => {\n  it('adds', () => { expect(add(1, 2)).toBe(3); });\n  it('subs', () => { expect(sub(3, 1)).toBe(2); });\n});\n"
RS_BASE = "#[cfg(test)]\nmod tests {\n    const TOL: f64 = 1e-9;\n    #[test]\n    fn sun_longitude() { assert!((x() - 1.0).abs() < 1e-9); }\n}\n"
# Domain code on both sides of a src/ test module; the raw string holds a
# `}` in column 0 that must not end the module early.
RS_SRC = """const ASPECTS: &[Aspect] = &[Aspect { orb: 8.0 }];
fn check(n: usize) { assert!(n >= 100); }

#[cfg(test)]
#[allow(clippy::unwrap_used)]
mod tests {
    const JSON: &str = r#"{
}
"#;
    #[test]
    fn t() {
        assert!((x() - 1.0).abs() < 1e-9);
        assert!(count() >= 100);
        assert_relative_eq!(x(), 1.0, epsilon = 1e-9);
    }
}

fn after(orb: f64) { draw(Aspect { orb: 6.0 }); }
"""
# The shape of armilla's crates/core/src/time.rs (#53).
RS_LONG_ATTR = '#[allow(\n    clippy::unwrap_used,\n    reason = "tests may unwrap [see the standard]"\n)]'
RS_WRAPPED = "#[cfg(test)]\nmod tests {\n    #[test]\n    fn t() {\n        %s\n    }\n}\n"
ONE_LINE = 'assert!((r.max_orb - 8.0).abs() < 1e-12, "the default conjunction orb");'
WRAPPED = 'assert!(\n            (r.max_orb - 8.0).abs() < 1e-12,\n            "the default conjunction orb"\n        );'
PY_BASE = "import pytest\n\n\ndef test_a():\n    assert f() == pytest.approx(1.0, abs=1e-9)\n"

PYPROJECT = '[project]\nname = "x"\n\n[tool.ruff]\nline-length = 100\n\n[tool.pytest.ini_options]\ntestpaths = ["tests"]\n'

# (name, base files, staged change, commit message, expect refused?)
TS_TABLE = "it.each`\n  a | b\n  ${1} | ${2}\n`('adds $a', ({ a, b }) => { expect(f(a)).toBe(b); });\n"
VITEST = """export default defineConfig({
  test: {
    globals: true,
    include: [
      'src/**/*.{test,spec}.ts',
      'tests/**/*.test.ts',
    ],
    coverage: {
      include: ['src/**'],
      thresholds: { statements: 97, lines: 98 },
    },
  },
});
"""
PLAYWRIGHT = """export default defineConfig({
  projects: [
    { name: 'web' },
  ],
});
"""

CASES: list[tuple[str, dict, dict, str, bool]] = [
    ("adds it.skip", {"src/a.test.ts": TS_BASE}, {"src/a.test.ts": TS_BASE.replace("it('subs'", "it.skip('subs'")}, "test: x", True),
    ("adds .only", {"src/a.test.ts": TS_BASE}, {"src/a.test.ts": TS_BASE.replace("it('subs'", "it.only('subs'")}, "test: x", True),
    ("adds #[ignore]", {"tests/t.rs": RS_BASE}, {"tests/t.rs": RS_BASE.replace("    #[test]\n", "    #[test]\n    #[ignore]\n")}, "test: x", True),
    ("adds pytest skip", {"tests/test_a.py": PY_BASE}, {"tests/test_a.py": PY_BASE.replace("def test_a", "@pytest.mark.skip\ndef test_a")}, "test: x", True),
    ("adds @wip tag", {"features/a.feature": "Feature: a\n  Scenario: b\n    Given c\n"}, {"features/a.feature": "Feature: a\n  @wip\n  Scenario: b\n    Given c\n"}, "test: x", True),
    ("deletes a test", {"src/a.test.ts": TS_BASE}, {"src/a.test.ts": TS_BASE.replace("  it('subs', () => { expect(sub(3, 1)).toBe(2); });\n", "")}, "test: x", True),
    ("deletes a test file", {"tests/test_a.py": PY_BASE}, {"tests/test_a.py": None}, "test: x", True),
    ("deletes a Rust integration test file", {"tests/it.rs": RS_BASE}, {"tests/it.rs": None}, "test: x", True),
    ("deletes a data README under tests/", {"tests/data/README.md": "# Data\n"}, {"tests/data/README.md": None}, "docs: x", False),
    ("widens a test tolerance", {"tests/t.rs": RS_BASE}, {"tests/t.rs": RS_BASE.replace("const TOL: f64 = 1e-9", "const TOL: f64 = 1e-6")}, "test: x", True),
    ("widens pytest.approx", {"tests/test_a.py": PY_BASE}, {"tests/test_a.py": PY_BASE.replace("abs=1e-9", "abs=1e-3")}, "test: x", True),
    ("widens a source TOLERANCE const", {"src/lib.rs": "pub const MAX_TOLERANCE: f64 = 1e-9;\n"}, {"src/lib.rs": "pub const MAX_TOLERANCE: f64 = 1e-6;\n"}, "fix: x", True),
    ("edits a fixture", {"tests/fixtures/a.json": "{\"v\": 1}\n"}, {"tests/fixtures/a.json": "{\"v\": 2}\n"}, "test: x", True),
    ("edits a snapshot", {"src/__snapshots__/a.snap": "x\n"}, {"src/__snapshots__/a.snap": "y\n"}, "test: x", True),
    # review follow-ups on #16 (each was a reproduced bypass)
    ("widens a compound-named test tolerance", {"tests/t.rs": "const MAX_TOL: f64 = 1e-9;\n"}, {"tests/t.rs": "const MAX_TOL: f64 = 1e-6;\n"}, "test: x", True),
    ("widens POSITION_TOLERANCE_DEG", {"tests/t.rs": "pub const POSITION_TOLERANCE_DEG: f64 = 1e-9;\n"}, {"tests/t.rs": "pub const POSITION_TOLERANCE_DEG: f64 = 1e-6;\n"}, "test: x", True),
    ("widens a TS LON_TOLERANCE", {"src/a.test.ts": "const LON_TOLERANCE = 1e-9;\n"}, {"src/a.test.ts": "const LON_TOLERANCE = 1e-6;\n"}, "test: x", True),
    ("widens a suffixed Rust literal", {"tests/t.rs": "const TOL: f64 = 1e-9_f64;\n"}, {"tests/t.rs": "const TOL: f64 = 1e-6_f64;\n"}, "test: x", True),
    ("comment inserted before a widened TOL", {"tests/t.rs": "const A: u8 = 1;\nconst TOL: f64 = 1e-9;\n"}, {"tests/t.rs": "// widened\nconst A: u8 = 2;\nconst TOL: f64 = 1e-6;\n"}, "test: x", True),
    ("#[ignore] in a src/ unit-test module", {"src/lib.rs": RS_BASE}, {"src/lib.rs": RS_BASE.replace("    #[test]\n", "    #[test]\n    #[ignore]\n")}, "test: x", True),
    ("deletes a #[test] in src/", {"src/lib.rs": RS_BASE}, {"src/lib.rs": RS_BASE.replace("    #[test]\n    fn sun_longitude() { assert!((x() - 1.0).abs() < 1e-9); }\n", "")}, "test: x", True),
    ("#[cfg_attr(..., ignore)]", {"tests/t.rs": RS_BASE}, {"tests/t.rs": RS_BASE.replace("    #[test]\n", "    #[test]\n    #[cfg_attr(windows, ignore)]\n")}, "test: x", True),
    ("pytestmark module skip", {"tests/test_a.py": PY_BASE}, {"tests/test_a.py": "pytestmark = pytest.mark.skip(reason='slow')\n" + PY_BASE}, "test: x", True),
    ("pytest.param marks skip", {"tests/test_a.py": PY_BASE}, {"tests/test_a.py": PY_BASE + "CASES = [pytest.param(1, marks=pytest.mark.skip)]\n"}, "test: x", True),
    ("self.skipTest", {"tests/test_a.py": PY_BASE}, {"tests/test_a.py": PY_BASE.replace("    assert", "    self.skipTest('x')\n    assert")}, "test: x", True),
    ("vitest { skip: true }", {"src/a.test.ts": TS_BASE}, {"src/a.test.ts": TS_BASE.replace("it('subs', () =>", "it('subs', { skip: true }, () =>")}, "test: x", True),
    ("runIf(false)", {"src/a.test.ts": TS_BASE}, {"src/a.test.ts": TS_BASE.replace("it('subs'", "it.runIf(false)('subs'")}, "test: x", True),
    ("test file moved out of tests", {"src/a.test.ts": TS_BASE}, {"src/a.test.ts": None, "attic/a.ts": TS_BASE}, "chore: x", True),
    ("test file renamed .disabled", {"src/a.test.ts": TS_BASE}, {"src/a.test.ts": None, "src/a.test.ts.disabled": TS_BASE}, "chore: x", True),
    ("fixture moved out and edited", {"tests/fixtures/a.json": "{\"v\": 1, \"w\": 2, \"x\": 3}\n"}, {"tests/fixtures/a.json": None, "tests/a.json": "{\"v\": 1, \"w\": 2, \"x\": 4}\n"}, "chore: x", True),
    ("vitest config exclude", {"vitest.config.ts": "export default {\n  test: {},\n};\n"}, {"vitest.config.ts": "export default {\n  test: { exclude: ['src/slow/**'] },\n};\n"}, "chore: x", True),
    ("pytest addopts -k", {"pyproject.toml": "[tool.pytest.ini_options]\n"}, {"pyproject.toml": "[tool.pytest.ini_options]\naddopts = '-k \"not slow\"'\n"}, "chore: x", True),
    ("package.json test script narrowed", {"package.json": "{\n  \"scripts\": {\n    \"test\": \"vitest run\"\n  }\n}\n"}, {"package.json": "{\n  \"scripts\": {\n    \"test\": \"vitest run src/fast\"\n  }\n}\n"}, "chore: x", True),
    # which pyproject.toml table a key is in (#42)
    ("pytest testpaths below a ruff table", {"pyproject.toml": PYPROJECT}, {"pyproject.toml": PYPROJECT.replace('testpaths = ["tests"]', 'testpaths = ["tests/fast"]')}, "chore: x", True),
    ("pytest addopts added with a ruff exclude", {"pyproject.toml": PYPROJECT}, {"pyproject.toml": PYPROJECT.replace("line-length = 100", 'line-length = 100\nextend-exclude = [".github/hooks"]') + "addopts = '--deselect tests/a.py'\n"}, "chore: x", True),
    ("exclude in a table that isn't a linter's", {"pyproject.toml": PYPROJECT}, {"pyproject.toml": PYPROJECT + '\n[tool.uv.workspace]\nexclude = ["packages/slow"]\n'}, "chore: x", True),
    ("exclude in a table whose name only starts like ruff", {"pyproject.toml": PYPROJECT}, {"pyproject.toml": PYPROJECT + '\n[tool.ruffian]\nexclude = ["a"]\n'}, "chore: x", True),
    ("ruff extend-exclude and force-exclude", {"pyproject.toml": PYPROJECT}, {"pyproject.toml": PYPROJECT.replace("line-length = 100", 'line-length = 100\nextend-exclude = [".github/hooks"]\nforce-exclude = true')}, "chore: x", False),
    ("ruff exclude in a sub-table", {"pyproject.toml": PYPROJECT}, {"pyproject.toml": PYPROJECT + '\n[tool.ruff.format]\nexclude = ["*.pyi"]\n'}, "chore: x", False),
    ("ruff exclude in a new pyproject.toml", {"a.txt": "a\n"}, {"pyproject.toml": '[tool.ruff]\nextend-exclude = [".github/hooks"]\n'}, "chore: x", False),
    ("mypy exclude", {"pyproject.toml": PYPROJECT}, {"pyproject.toml": PYPROJECT + '\n[tool.mypy]\nexclude = ["build"]\n'}, "chore: x", False),
    # floors, bands, ceilings, coverage (#20)
    ("lowers a FLOOR_ constant", {"tests/parity.rs": "const FLOOR_AYANAMSHA: usize = 141;\n"}, {"tests/parity.rs": "const FLOOR_AYANAMSHA: usize = 100;\n"}, "test: x", True),
    ("lowers a TS minRows", {"src/a.test.ts": "const minRows = 50;\n"}, {"src/a.test.ts": "const minRows = 5;\n"}, "test: x", True),
    ("raises a *_CEILING", {"tests/sweep.rs": "const SWEEP_WITHIN_DAY_CEILING: f64 = 1.2e-5;\n"}, {"tests/sweep.rs": "const SWEEP_WITHIN_DAY_CEILING: f64 = 1.5e-4;\n"}, "test: x", True),
    ("widens a *_BAND", {"tests/t.rs": "const LAT_BAND: f64 = 1e-6;\n"}, {"tests/t.rs": "const LAT_BAND: f64 = 1e-3;\n"}, "test: x", True),
    ("assert >= FLOOR -> >= 0", {"tests/t.rs": "fn f() {\n    assert!(executed >= FLOOR_X, \"rows\");\n}\n"}, {"tests/t.rs": "fn f() {\n    assert!(executed >= 0, \"rows\");\n}\n"}, "test: x", True),
    ("assert < bound raised", {"tests/test_a.py": "def test_a():\n    assert err < 1e-9\n"}, {"tests/test_a.py": "def test_a():\n    assert err < 1e-3\n"}, "test: x", True),
    ("toBeGreaterThanOrEqual lowered", {"src/a.test.ts": "expect(rows).toBeGreaterThanOrEqual(100);\n"}, {"src/a.test.ts": "expect(rows).toBeGreaterThanOrEqual(1);\n"}, "test: x", True),
    ("plinth/coverage-floor lowered", {"plinth/coverage-floor": "90\n"}, {"plinth/coverage-floor": "85\n"}, "chore: x", True),
    ("ci --fail-under lowered", {".github/workflows/ci.yml": "      - run: cargo tarpaulin --fail-under 95\n"}, {".github/workflows/ci.yml": "      - run: cargo tarpaulin --fail-under 80\n"}, "ci: x", True),
    ("pytest --cov-fail-under lowered", {"pyproject.toml": "[tool.pytest.ini_options]\naddopts = '--cov-fail-under=90'\n"}, {"pyproject.toml": "[tool.pytest.ini_options]\naddopts = '--cov-fail-under=70'\n"}, "chore: x", True),
    ("coverage fail_under lowered", {"pyproject.toml": "[tool.coverage.report]\nfail_under = 90\n"}, {"pyproject.toml": "[tool.coverage.report]\nfail_under = 60\n"}, "chore: x", True),
    ("vitest thresholds lowered", {"vitest.config.ts": "      thresholds: { statements: 97, branches: 92, functions: 98, lines: 98 },\n"}, {"vitest.config.ts": "      thresholds: { statements: 97, branches: 80, functions: 98, lines: 98 },\n"}, "chore: x", True),
    ("edits a binary fixture", {"tests/data/ephe/sepl_18.se1": "SE\x00\x01\x02data"}, {"tests/data/ephe/sepl_18.se1": "SE\x00\x01\x03data"}, "test: x", True),
    ("edits an unknown-extension fixture", {"tests/fixtures/a.custom": "1\n"}, {"tests/fixtures/a.custom": "2\n"}, "test: x", True),
    # golden files named rather than kept in golden/ (#52)
    ("edits goldens.json", {"crates/export/tests/goldens.json": "{\"a\": 1}\n"}, {"crates/export/tests/goldens.json": "{\"a\": 2}\n"}, "test: x", True),
    ("edits goldens.json with a trailer", {"crates/export/tests/goldens.json": "{\"a\": 1}\n"}, {"crates/export/tests/goldens.json": "{\"a\": 2}\n"}, "test: x\n\nTest-Change: new font metrics, reviewed in #9\n", False),
    ("edits golden.json", {"tests/golden.json": "{}\n"}, {"tests/golden.json": "[]\n"}, "test: x", True),
    ("edits a file under goldens/", {"tests/goldens/a.svg": "<svg/>\n"}, {"tests/goldens/a.svg": "<svg></svg>\n"}, "test: x", True),
    ("adds goldens.json", {"a.txt": "a\n"}, {"tests/goldens.json": "{}\n"}, "test: x", False),
    ("a file that only mentions golden isn't a fixture", {"src/golden-hour.json": "1\n"}, {"src/golden-hour.json": "2\n"}, "feat: x", False),
    ("Rust src orb with tolerance-free change", {"src/lib.rs": "pub fn f() -> u8 { 1 }\n"}, {"src/lib.rs": "pub fn f() -> u8 { 2 }\n"}, "fix: x", False),
    # Rust unit tests inside src/ (#37)
    ("src/ test module: assertion bound raised", {"src/a.rs": RS_SRC}, {"src/a.rs": RS_SRC.replace("< 1e-9", "< 1e-1")}, "test: x", True),
    ("src/ test module: assertion floor lowered", {"src/a.rs": RS_SRC}, {"src/a.rs": RS_SRC.replace("count() >= 100", "count() >= 1")}, "test: x", True),
    ("src/ test module: epsilon widened", {"src/a.rs": RS_SRC}, {"src/a.rs": RS_SRC.replace("epsilon = 1e-9", "epsilon = 1e-1")}, "test: x", True),
    ("src/ test module: found when lines above it move", {"src/a.rs": RS_SRC}, {"src/a.rs": "// one\n// two\n" * 10 + RS_SRC.replace("epsilon = 1e-9", "epsilon = 1e-1")}, "test: x", True),
    ("src/ test module: found in a renamed file", {"src/a.rs": RS_SRC}, {"src/a.rs": None, "src/b.rs": RS_SRC.replace("epsilon = 1e-9", "epsilon = 1e-1")}, "test: x", True),
    ("src/ test module under cfg(all(test, ...))", {"src/a.rs": RS_SRC.replace("cfg(test)", 'cfg(all(test, feature = "x"))')}, {"src/a.rs": RS_SRC.replace("cfg(test)", 'cfg(all(test, feature = "x"))').replace("epsilon = 1e-9", "epsilon = 1e-1")}, "test: x", True),
    ("src/ test module: tightening is fine", {"src/a.rs": RS_SRC}, {"src/a.rs": RS_SRC.replace("1e-9", "1e-12").replace("count() >= 100", "count() >= 200")}, "test: x", False),
    # an assert that rustfmt wrapped (#73)
    *[
        (f"wrapped assert: {name}", {path: RS_WRAPPED % old}, {path: RS_WRAPPED % new}, "test: x", refused)
        for path in ("src/a.rs", "tests/a.rs")
        for name, old, new, refused in [
            (f"bound raised in {path}", WRAPPED, WRAPPED.replace("1e-12", "5.0"), True),
            (f"bound tightened in {path}", WRAPPED, WRAPPED.replace("1e-12", "1e-15"), False),
            (f"floor lowered in {path}", WRAPPED.replace("< 1e-12", ">= 100"), WRAPPED.replace("< 1e-12", ">= 1"), True),
            (f"second condition raised in {path}", WRAPPED.replace("1e-12,", "1e-12\n            && y.abs() < 1e-9,"), WRAPPED.replace("1e-12,", "1e-12\n            && y.abs() < 1e-1,"), True),
            (f"wrapping one in {path}", ONE_LINE, WRAPPED, False),
            (f"unwrapping one in {path}", WRAPPED, ONE_LINE, False),
            (f"loosened while wrapping in {path}", ONE_LINE, WRAPPED.replace("1e-12", "5.0"), True),
        ]
    ],
    ("a new snapshot with a very long string doesn't hang the hook", {"a.txt": "a\n"}, {"tests/snapshots/a.snap": 'x < "' + "<g/> " * 60_000 + '"\n' + '"' + "<g/> " * 60_000 + '"\n'}, "test: x", False),
    ("wrapped assert: integer suffix dropped while tightening", {"tests/a.rs": "assert!(\n    n >= 100usize,\n);\n"}, {"tests/a.rs": "assert!(\n    n >= 200,\n);\n"}, "test: x", False),
    ("wrapped assert: floor with an integer suffix lowered", {"tests/a.rs": "assert!(\n    n >= 100usize,\n);\n"}, {"tests/a.rs": "assert!(\n    n >= 1usize,\n);\n"}, "test: x", True),
    ("bound raised below an assert added in the same hunk", {"tests/a.rs": "assert!(err < 1e-9);\n"}, {"tests/a.rs": "assert!(\n    n < 5,\n);\nassert!(err < 1e-1);\n"}, "test: x", True),
    ("a tolerance in a command-line argument", {"tests/a.rs": 'run(&[\n    "--orb=1.0",\n]);\n'}, {"tests/a.rs": 'run(&[\n    "--orb=9.0",\n]);\n'}, "test: x", True),
    ("a tolerance under a string key", {"tests/a.rs": 'let o = json!({\n    "orb": 1.0,\n});\n'}, {"tests/a.rs": 'let o = json!({\n    "orb": 9.0,\n});\n'}, "test: x", True),
    ("a condition in a test isn't a wrapped assert", {"tests/a.rs": RS_WRAPPED % "if n < 5 {}\n        let ok = n < 5;"}, {"tests/a.rs": RS_WRAPPED % "if n < 9 {}\n        let ok = n < 9;"}, "test: x", False),
    ("a wrapped comparison in domain code", {"src/a.rs": "fn f(x: f64) -> bool {\n    g(\n        x.abs() < 1e-9,\n    )\n}\n"}, {"src/a.rs": "fn f(x: f64) -> bool {\n    g(\n        x.abs() < 1e-3,\n    )\n}\n"}, "feat: x", False),
    ("orb above a src/ test module is domain data", {"src/a.rs": RS_SRC}, {"src/a.rs": RS_SRC.replace("orb: 8.0", "orb: 9.0")}, "feat: x", False),
    ("assert above a src/ test module is domain code", {"src/a.rs": RS_SRC}, {"src/a.rs": RS_SRC.replace("n >= 100", "n >= 10")}, "feat: x", False),
    ("orb below a src/ test module is domain data", {"src/a.rs": RS_SRC}, {"src/a.rs": RS_SRC.replace("orb: 6.0", "orb: 7.0")}, "feat: x", False),
    ("src/ test module below a multi-line attribute", {"src/a.rs": RS_SRC.replace("#[allow(clippy::unwrap_used)]", RS_LONG_ATTR)}, {"src/a.rs": RS_SRC.replace("#[allow(clippy::unwrap_used)]", RS_LONG_ATTR).replace("epsilon = 1e-9", "epsilon = 1e-1")}, "test: x", True),
    ("orb below a test module that ends in a comment", {"src/a.rs": RS_SRC.replace("}\n\nfn after", "} // mod tests\n\nfn after")}, {"src/a.rs": RS_SRC.replace("}\n\nfn after", "} // mod tests\n\nfn after").replace("orb: 6.0", "orb: 7.0")}, "feat: x", False),
    ("cfg(test) on a fn doesn't open a module", {"src/a.rs": "#[cfg(test)]\nfn h() {}\nmod m {\n    fn f() { g(Aspect { orb: 8.0 }); }\n}\n"}, {"src/a.rs": "#[cfg(test)]\nfn h() {}\nmod m {\n    fn f() { g(Aspect { orb: 9.0 }); }\n}\n"}, "feat: x", False),
    # decimal places: larger is stricter (#64)
    *[
        (f"decimal places: {name}", {path: f"{old}\n"}, {path: f"{new}\n"}, "test: x", refused)
        for name, path, old, new, refused in [
            ("toBeCloseTo loosened", "src/a.test.ts", "expect(x).toBeCloseTo(1.5, 9);", "expect(x).toBeCloseTo(1.5, 0);", True),
            ("toBeCloseTo tightened", "src/a.test.ts", "expect(x).toBeCloseTo(1.5, 2);", "expect(x).toBeCloseTo(1.5, 6);", False),
            ("toBeCloseTo precision dropped (the default is 2)", "src/a.test.ts", "expect(x).toBeCloseTo(1.5, 9);", "expect(x).toBeCloseTo(1.5);", True),
            ("toBeCloseTo precision added", "src/a.test.ts", "expect(x).toBeCloseTo(1.5);", "expect(x).toBeCloseTo(1.5, 6);", False),
            ("toBeCloseTo precision added below the default", "src/a.test.ts", "expect(x).toBeCloseTo(1.5);", "expect(x).toBeCloseTo(1.5, 1);", True),
            ("toBeCloseTo expected value lowered", "src/a.test.ts", "expect(x).toBeCloseTo(1.5, 9);", "expect(x).toBeCloseTo(1.4, 9);", True),
            ("toBeCloseTo expected value changed while tightening", "src/a.test.ts", "expect(x).toBeCloseTo(1.5, 6);", "expect(x).toBeCloseTo(1.4, 9);", True),
            ("toBeCloseTo with commas inside its arguments", "src/a.test.ts", "expect(f(1, 2)).toBeCloseTo(g('a,)', [3, 4]), 9);", "expect(f(1, 2)).toBeCloseTo(g('a,)', [3, 4]), 3);", True),
            ("two toBeCloseTo on a line, the second loosened", "src/a.test.ts", "expect(x).toBeCloseTo(1, 9); expect(y).toBeCloseTo(2, 9);", "expect(x).toBeCloseTo(1, 9); expect(y).toBeCloseTo(2, 3);", True),
            ("toBeCloseTo number replaced by a name", "src/a.test.ts", "expect(x).toBeCloseTo(1.5, 9);", "expect(x).toBeCloseTo(1.5, LOOSE);", True),
            ("toBeCloseTo reworded only", "src/a.test.ts", "expect(x).toBeCloseTo(1.5, 9);", "expect(sun.lon).toBeCloseTo(1.5, 9); // degrees", False),
            ("expect.closeTo loosened", "src/a.test.ts", "expect(p).toEqual({ x: expect.closeTo(1.5, 9) });", "expect(p).toEqual({ x: expect.closeTo(1.5, 1) });", True),
            ("PRECISION lowered", "src/a.test.ts", "const PRECISION = 6;", "const PRECISION = 2;", True),
            ("PRECISION raised", "src/a.test.ts", "const PRECISION = 2;", "const PRECISION = 6;", False),
            ("PRECISION as a tolerance, widened", "tests/t.rs", "const PRECISION: f64 = 1e-9;", "const PRECISION: f64 = 1e-3;", True),
            ("PRECISION as a tolerance, tightened", "tests/t.rs", "const PRECISION: f64 = 1e-3;", "const PRECISION: f64 = 1e-9;", False),
            ("places= lowered", "tests/test_a.py", "        self.assertAlmostEqual(x, 1.5, places=9)", "        self.assertAlmostEqual(x, 1.5, places=2)", True),
            ("places= raised", "tests/test_a.py", "        self.assertAlmostEqual(x, 1.5, places=2)", "        self.assertAlmostEqual(x, 1.5, places=9)", False),
            ("positional places lowered", "tests/test_a.py", "        self.assertAlmostEqual(x, 1.5, 9)", "        self.assertAlmostEqual(x, 1.5, 2)", True),
            ("places= raised above the default of 7", "tests/test_a.py", "        self.assertAlmostEqual(x, 1.5)", "        self.assertAlmostEqual(x, 1.5, places=9)", False),
            ("places= swapped for a delta", "tests/test_a.py", "        self.assertAlmostEqual(x, 1.5, places=9)", "        self.assertAlmostEqual(x, 1.5, delta=0.5)", True),
            ("delta= tightened", "tests/test_a.py", "        self.assertAlmostEqual(x, 1.5, delta=0.5)", "        self.assertAlmostEqual(x, 1.5, delta=0.1)", False),
            (".not.toBeCloseTo loosened (more places)", "src/a.test.ts", "expect(x).not.toBeCloseTo(1.5, 2);", "expect(x).not.toBeCloseTo(1.5, 9);", True),
            (".not.toBeCloseTo tightened (fewer places)", "src/a.test.ts", "expect(x).not.toBeCloseTo(1.5, 9);", "expect(x).not.toBeCloseTo(1.5, 2);", False),
            ("a # inside a string isn't a comment", "src/a.test.ts", "expect(x, `row #${i}, #2 of a`).toBeCloseTo(1.5, 9);", "expect(x, `row #${i}, #2 of a`).toBeCloseTo(1.5, 0);", True),
            ("Python's // isn't a comment", "tests/test_a.py", "        self.assertAlmostEqual(n // 2, x, places=9)", "        self.assertAlmostEqual(n // 2, x, places=0)", True),
            ("PRECISION with a unit is a tolerance, widened", "src/a.test.ts", "const PRECISION_ARCSEC = 1;", "const PRECISION_ARCSEC = 60;", True),
            ("precisionDeg is a tolerance, tightened", "src/a.test.ts", "const precisionDeg = 1;", "const precisionDeg = 0.5;", False),
            ("delta= widened", "tests/test_a.py", "        self.assertAlmostEqual(x, 1.5, delta=0.1)", "        self.assertAlmostEqual(x, 1.5, delta=0.5)", True),
        ]
    ],
    # tests that stop running (#64)
    *[
        (f"adds {new}", {"src/a.test.ts": TS_BASE}, {"src/a.test.ts": TS_BASE.replace(old, new)}, "test: x", refused)
        for old, new, refused in [
            ("it('subs'", "it.skip.each([1])('subs'", True),
            ("it('subs'", "it.skip.each`a`('subs'", True),
            ("describe('a'", "describe.only.each([1])('a'", True),
            ("it('subs'", "it.fails('subs'", True),
            ("it('subs'", "xit.each([1])('subs'", True),
            ("it('subs'", "it.each([1])('subs'", False),
            ("it('subs'", "it.concurrent('subs'", False),
            ("expect(add(1, 2))", "expect(fit.residual(3))", False),
            ("expect(add(1, 2))", "expect(caller.todo.create({ a: 1 }))", False),
            ("expect(add(1, 2))", "expect(opts.only.includes('x'))", False),
        ]
    ],
    ("deletes an it.each`...` table", {"src/a.test.ts": TS_BASE + TS_TABLE}, {"src/a.test.ts": TS_BASE}, "test: x", True),
    ("adds an it.each`...` table", {"src/a.test.ts": TS_BASE}, {"src/a.test.ts": TS_BASE + TS_TABLE}, "test: x", False),
    *[
        (f"vitest config: {name}", {"vitest.config.ts": VITEST}, {"vitest.config.ts": VITEST.replace(old, new)}, "chore: x", refused)
        for name, old, new, refused in [
            ("include narrowed", "'tests/**/*.test.ts'", "'tests/fast/**/*.test.ts'", True),
            ("include entry removed", "      'tests/**/*.test.ts',\n", "", True),
            ("include entry added", "      'tests/**/*.test.ts',\n", "      'tests/**/*.test.ts',\n      'e2e/**/*.test.ts',\n", False),
            ("include put on one line", "[\n      'src/**/*.{test,spec}.ts',\n      'tests/**/*.test.ts',\n    ]", "['src/**/*.{test,spec}.ts', 'tests/**/*.test.ts']", False),
            ("include glob widened with braces", "'tests/**/*.test.ts'", "'tests/**/*.test.{ts,tsx}'", False),
            ("include glob narrowed inside braces", "*.{test,spec}.ts", "*.{test}.ts", True),
            ("comments added to include", "      'src/**/*.{test,spec}.ts',\n", "      // unit tests, next to the code\n      'src/**/*.{test,spec}.ts', // unit\n", False),
            ("threshold lowered behind a stricter one for a folder", "{ statements: 97, lines: 98 }", "{ 'src/core/**': { lines: 100 }, statements: 97, lines: 50 }", True),
            ("threshold added for a folder", "{ statements: 97, lines: 98 }", "{ 'src/ui/**': { lines: 60 }, statements: 97, lines: 98 }", False),
            ("threshold raised", "lines: 98", "lines: 99", False),
            ("a version number after a threshold key", "globals: true,", "globals: true, // lines: 1.2.3", False),
            ("coverage include changed", "include: ['src/**']", "include: ['src/core/**']", False),
            ("thresholds deleted", "      thresholds: { statements: 97, lines: 98 },\n", "", True),
            ("one threshold deleted", "statements: 97, ", "", True),
            ("thresholds reformatted", "{ statements: 97, lines: 98 }", "{\n        statements: 97,\n        lines: 98,\n      }", False),
            ("unrelated setting", "globals: true", "globals: false", False),
        ]
    ],
    ("vitest include added to a config without one", {"vitest.config.ts": "export default {\n  test: {},\n};\n"}, {"vitest.config.ts": "export default {\n  test: { include: ['src/fast/**'] },\n};\n"}, "chore: x", True),
    ("vitest config deleted", {"vitest.config.ts": VITEST}, {"vitest.config.ts": None}, "chore: x", True),
    ("vitest config replaced by a weaker vite config", {"vitest.config.ts": VITEST}, {"vitest.config.ts": None, "vite.config.ts": "export default { test: { include: ['src/a.test.ts'], coverage: { thresholds: { lines: 10 } } } };\n"}, "chore: x", True),
    ("vitest settings moved into an existing vite config", {"vitest.config.ts": VITEST, "vite.config.ts": "export default {};\n"}, {"vitest.config.ts": None, "vite.config.ts": "// moved\n" + VITEST}, "chore: x", False),
    ("playwright project added", {"playwright.config.ts": PLAYWRIGHT}, {"playwright.config.ts": PLAYWRIGHT.replace("  projects: [\n", "  projects: [\n    { name: 'setup', testMatch: /.*\\.setup\\.ts/ },\n")}, "chore: x", False),
    ("playwright project narrowed", {"playwright.config.ts": PLAYWRIGHT}, {"playwright.config.ts": PLAYWRIGHT.replace("name: 'web'", "name: 'web', testMatch: /fast/")}, "chore: x", True),
    ("a bracket inside a testMatch regex", {"playwright.config.ts": "export default {\n  testMatch: [/[^[]+\\.spec\\.ts/],\n" + "  a: { b: 1, c: 2 },\n" * 14 + "};\n"}, {"playwright.config.ts": "export default {\n  retries: 2,\n  testMatch: [/[^[]+\\.spec\\.ts/],\n" + "  a: { b: 1, c: 2 },\n" * 14 + "};\n"}, "chore: x", False),
    ("vitest include in a new config", {"a.txt": "a\n"}, {"vitest.config.ts": VITEST}, "chore: x", False),
    ("thresholds moved to another config", {"vite.config.ts": VITEST}, {"vite.config.ts": VITEST.replace("      thresholds: { statements: 97, lines: 98 },\n", ""), "vitest.config.ts": "export default { test: { coverage: {\n  thresholds: { statements: 97, lines: 98 },\n} } };\n"}, "chore: x", False),
    ("--fail-under deleted", {".github/workflows/ci.yml": "      - run: cargo tarpaulin --fail-under 95\n"}, {".github/workflows/ci.yml": "      - run: cargo tarpaulin\n"}, "ci: x", True),
    ("--fail-under moved to plinth/coverage-floor", {".github/workflows/ci.yml": "      - run: cargo tarpaulin --fail-under 95\n"}, {".github/workflows/ci.yml": "      - run: cargo llvm-cov --fail-under-lines $(cat plinth/coverage-floor)\n", "plinth/coverage-floor": "98\n"}, "ci: x", False),
    ("--fail-under lowered while moved to plinth/coverage-floor", {".github/workflows/ci.yml": "      - run: cargo tarpaulin --fail-under 95\n"}, {".github/workflows/ci.yml": "      - run: cargo llvm-cov --fail-under-lines $(cat plinth/coverage-floor)\n", "plinth/coverage-floor": "50\n"}, "ci: x", True),
    ("--fail-under lowered while moved to a justfile", {".github/workflows/ci.yml": "      - run: cargo tarpaulin --fail-under 95\n"}, {".github/workflows/ci.yml": "      - run: just cov\n", "justfile": "cov:\n    cargo tarpaulin --fail-under 10\n"}, "ci: x", True),
    ("workflow with --fail-under deleted", {".github/workflows/cov.yml": "      - run: cargo tarpaulin --fail-under 95\n"}, {".github/workflows/cov.yml": None}, "ci: x", True),
    ("plinth/coverage-floor deleted", {"plinth/coverage-floor": "90\n"}, {"plinth/coverage-floor": None}, "chore: x", True),
    ("cucumber.json tags filter added", {"cucumber.json": '{\n  "default": {\n    "format": ["progress"]\n  }\n}\n'}, {"cucumber.json": '{\n  "default": {\n    "tags": "@smoke",\n    "format": ["progress"]\n  }\n}\n'}, "chore: x", True),
    ("cucumber.json tags line only gains a comma", {"cucumber.json": '{\n  "default": {\n    "tags": "not @wip"\n  }\n}\n'}, {"cucumber.json": '{\n  "default": {\n    "tags": "not @wip",\n    "strict": true\n  }\n}\n'}, "chore: x", False),
    ("cucumber.json tags narrowed", {"cucumber.json": '{ "default": { "tags": "not @wip" } }\n'}, {"cucumber.json": '{ "default": { "tags": "@smoke" } }\n'}, "chore: x", True),
    ("cucumber.json setting beside tags on one line", {"cucumber.json": '{ "default": { "tags": "not @wip" } }\n'}, {"cucumber.json": '{ "default": { "tags": "not @wip", "strict": true } }\n'}, "chore: x", False),
    ("cucumber.json format changed", {"cucumber.json": '{\n  "default": {\n    "format": ["progress"]\n  }\n}\n'}, {"cucumber.json": '{\n  "default": {\n    "format": ["html"]\n  }\n}\n'}, "chore: x", False),
    # allowed
    ("trailer explains it", {"src/a.test.ts": TS_BASE}, {"src/a.test.ts": TS_BASE.replace("it('subs'", "it.skip('subs'")}, "test: x\n\nTest-Change: flaky upstream, tracked in #12\n", False),
    ("inline legacy marker", {"src/a.test.ts": TS_BASE}, {"src/a.test.ts": TS_BASE.replace("it('subs'", "// tdd-guard: allow-skip (tracked in #3)\n  it.skip('subs'").replace("it.skip('subs', () => { expect(sub(3, 1)).toBe(2); });", "it.skip('subs', () => { expect(sub(3, 1)).toBe(2); }); // tdd-guard: allow-skip")}, "test: x", False),
    ("adds a new test", {"src/a.test.ts": TS_BASE}, {"src/a.test.ts": TS_BASE.replace("});\n", "  it('muls', () => { expect(mul(2, 3)).toBe(6); });\n});\n")}, "test: x", False),
    ("adds a new fixture", {"tests/t.rs": RS_BASE}, {"tests/fixtures/new.json": "{}\n"}, "test: x", False),
    ("env-gated runIf", {"src/a.test.ts": TS_BASE}, {"src/a.test.ts": TS_BASE.replace("it('subs'", "it.runIf(process.env.API_KEY)('subs'")}, "test: x", False),
    ("env-gated skipIf", {"src/a.test.ts": TS_BASE}, {"src/a.test.ts": TS_BASE.replace("it('subs'", "it.skipIf(!process.env.API_KEY)('subs'")}, "test: x", False),
    ("skipIf(true) refused", {"src/a.test.ts": TS_BASE}, {"src/a.test.ts": TS_BASE.replace("it('subs'", "it.skipIf(true)('subs'")}, "test: x", True),
    ("runIf on an env-derived variable", {"src/a.test.ts": TS_BASE}, {"src/a.test.ts": TS_BASE.replace("describe('a'", "describe.runIf(apiKey !== undefined)('a'")}, "test: x", False),
    ("tightened tolerance is fine", {"tests/t.rs": "const DIST_TOL: f64 = 1e-3;\n"}, {"tests/t.rs": "const DIST_TOL: f64 = 2e-6;\n"}, "test: x", False),
    ("tolerance word among inputs isn't a tolerance", {"src/a.test.ts": "const dec = declination(289.5, 28.3, eps);\n"}, {"src/a.test.ts": "const dec = declination(289.57, 28.39, eps);\n"}, "test: x", False),
    ("comment mentioning places", {"tests/t.rs": "/// which places the result at 1.26\n"}, {"tests/t.rs": "/// which places the result at 1.27\n"}, "test: x", False),
    ("source orb is domain data", {"src/aspects.rs": "pub fn default_orb() -> f64 { 8.0 }\nlet orb = 8.0;\n"}, {"src/aspects.rs": "pub fn default_orb() -> f64 { 6.0 }\nlet orb = 6.0;\n"}, "feat: x", False),
    ("Iterator::skip in Rust test", {"tests/t.rs": RS_BASE}, {"tests/t.rs": RS_BASE.replace("x() - 1.0", "v.iter().skip(1).count() as f64 - 1.0")}, "test: x", False),
    ("raises a FLOOR_ constant", {"tests/parity.rs": "const FLOOR_AYANAMSHA: usize = 100;\n"}, {"tests/parity.rs": "const FLOOR_AYANAMSHA: usize = 141;\n"}, "test: x", False),
    ("raises a FLOOR_ with a numeric trailing comment", {"tests/parity.rs": "const FLOOR_HOUSES: usize = 550;\n"}, {"tests/parity.rs": "const FLOOR_HOUSES: usize = 575; // 5 dates x 5 lats x 23 systems\n"}, "test: x", False),
    ("lowers a FLOOR_ with a trailing comment", {"tests/parity.rs": "const FLOOR_HOUSES: usize = 575; // 5 x 5 x 23\n"}, {"tests/parity.rs": "const FLOOR_HOUSES: usize = 500; // 5 x 5 x 20\n"}, "test: x", True),
    ("tightens a *_CEILING", {"tests/sweep.rs": "const SWEEP_CEILING: f64 = 1.5e-4;\n"}, {"tests/sweep.rs": "const SWEEP_CEILING: f64 = 1.2e-5;\n"}, "test: x", False),
    ("raises the coverage floor", {"plinth/coverage-floor": "85\n"}, {"plinth/coverage-floor": "90\n"}, "chore: x", False),
    ("raises an assert floor", {"tests/t.rs": "fn f() {\n    assert!(executed >= 10);\n}\n"}, {"tests/t.rs": "fn f() {\n    assert!(executed >= FLOOR_X);\n}\n"}, "test: x", False),
    ("source MIN constant is domain data", {"src/heliacal.rs": "const MIN_YEAR: i32 = -5000;\n"}, {"src/heliacal.rs": "const MIN_YEAR: i32 = -13000;\n"}, "feat: x", False),
    ("source band is domain data", {"src/layout.rs": "const RING_BAND: f64 = 12.0;\n"}, {"src/layout.rs": "const RING_BAND: f64 = 18.0;\n"}, "feat: x", False),
    ("generator script beside fixtures", {"tests/data/gen.py": "N = 10\n"}, {"tests/data/gen.py": "N = 20\n"}, "test: x", False),
    ("adds a new binary fixture", {"tests/t.rs": RS_BASE}, {"tests/data/ephe/new.se1": "SE\x00\x01"}, "test: x", False),
    ("rename test body only", {"src/a.test.ts": TS_BASE}, {"src/a.test.ts": TS_BASE.replace("expect(add(1, 2)).toBe(3)", "expect(add(2, 2)).toBe(4)")}, "test: x", False),
]

# (name, Rust source, the lines rust_test_lines must return) (#53)
MODULE_CASES: list[tuple[str, str, set[int]]] = [
    ("a string that ends in r, above the module", 'fn a() { v["r"]; }\n#[cfg(test)]\nmod tests {\n    let tol = 1;\n}\n', {3, 4, 5}),
    ("a string that ends in a word r, above the module", 'fn a() { v["bad r"]; }\n#[cfg(test)]\nmod tests {\n    let tol = 1;\n}\n', {3, 4, 5}),
    ("a string that ends in r, in the module", '#[cfg(test)]\nmod tests {\n    let a = j["r"];\n}\nfn dom() { let orb = 3; }\n', {2, 3, 4}),
    ("a multi-line attribute", "#[cfg(test)]\n#[allow(\n    clippy::unwrap_used,\n    clippy::float_cmp\n)]\nmod tests {\n    let tol = 1;\n}\n", {6, 7, 8}),
    ("a block comment before mod", "#[cfg(test)]\n/* why\n   not */\nmod tests {\n    let tol = 1;\n}\n", {4, 5, 6}),
    ("a comment after the closing brace", "#[cfg(test)]\nmod tests {\n    let tol = 1;\n} // mod tests\nfn dom() { let orb = 3; }\n", {2, 3, 4}),
    ("braces in chars, strings and comments", "#[cfg(test)]\nmod tests {\n    let a = ('}', b'}', '\\'', \"}\\\"}\", '\"'); // }\n    /* } /* } */ } */\n    let b = br##\"}\"#}\"##;\n}\nfn dom<'a>(x: &'a str) {}\n", {2, 3, 4, 5, 6}),
    ("a test module in a doc comment", "/// #[cfg(test)]\n/// mod tests {\nfn dom() { let orb = 3; }\n", set()),
    ("a one-line module", "#[cfg(test)]\nmod t { fn a() {} }\nfn dom() {}\n", {2}),
    ("a module in its own file", "#[cfg(test)]\nmod tests;\nfn dom() { let orb = 3; }\n", set()),
    ("an unclosed module runs to the end", "#[cfg(test)]\nmod tests {\n    let tol = 1;", {2, 3}),
]

DOD_BASE = "# Spec\n\n## 9. Definition of Done\n\n- [ ] Parses dates.\n- [x] Old box without evidence.\n"
DOD_CASES: list[tuple[str, str, bool]] = [
    ("tick without evidence", DOD_BASE.replace("- [ ] Parses dates.", "- [x] Parses dates."), True),
    ("tick with backticked test", DOD_BASE.replace("- [ ] Parses dates.", "- [x] Parses dates. `parses_dates`"), False),
    ("tick with **CI**", DOD_BASE.replace("- [ ] Parses dates.", "- [x] Parses dates. **CI**."), False),
    ("tick with dated manual", DOD_BASE.replace("- [ ] Parses dates.", "- [x] Parses dates. **manual, 2026-12-20**"), False),
    ("tick with evidence on continuation", DOD_BASE.replace("- [ ] Parses dates.", "- [x] Parses dates\n  per the spec. Evidence: #42"), False),
    ("untouched old box is not flagged", DOD_BASE + "\nMore text.\n", False),
    ("ticked child without evidence", DOD_BASE.replace("- [ ] Parses dates.", "- [x] Parses dates. `parses_dates`\n  - [x] Including leap years."), True),
    ("heading inside a code fence doesn't end DoD", DOD_BASE.replace("- [ ] Parses dates.", "```sh\n# a comment\n```\n\n- [x] Parses dates."), True),
    ("tick outside DoD is ignored", DOD_BASE.replace("# Spec\n", "# Spec\n\n## Todo\n\n- [x] whatever\n"), False),
]


# (name, branch checked out, `git push` arguments, refused). The remote has main
# and develop, one commit behind the local branches, and `old`; it has no master
# or feat/x. There is a local tag v1.
PUSH_CASES: list[tuple[str, str, list[str], bool]] = [
    ("feature branch", "feat/x", ["origin", "feat/x"], False),
    ("HEAD", "feat/x", ["-u", "origin", "HEAD"], False),
    ("names that only contain main or develop", "feat/x", ["origin", "HEAD:feat/main", "HEAD:main-menu", "HEAD:fix/develop"], False),
    ("a tag named main", "feat/x", ["origin", "HEAD:refs/tags/main"], False),
    ("HEAD:main (#63)", "feat/x", ["origin", "HEAD:main"], True),
    ("full ref", "feat/x", ["origin", "HEAD:refs/heads/develop"], True),
    ("forced", "feat/x", ["origin", "+feat/x:main"], True),
    ("another local branch", "feat/x", ["origin", "main"], True),
    ("protected ref after an allowed one", "feat/x", ["origin", "feat/x", "HEAD:main"], True),
    ("--all", "feat/x", ["origin", "--all"], True),
    ("deleting develop", "feat/x", ["origin", "--delete", "develop"], True),
    ("detached HEAD", "--detach", ["origin", "HEAD:main"], True),
    ("from main", "main", ["origin", "main"], True),
    ("from develop", "develop", ["origin", "develop"], True),
    ("from main to a feature branch", "main", ["origin", "main:feat/y"], True),
    ("a tag, from main", "main", ["origin", "v1"], False),
    ("deleting an unprotected branch, from main", "main", ["origin", "--delete", "old"], False),
    ("deleting develop, from main", "main", ["origin", "--delete", "develop"], True),
    # A new project's first push: the branch isn't on the remote yet.
    ("creating a protected branch from itself", "master", ["-u", "origin", "master"], False),
    ("creating a protected branch from a feature branch", "feat/x", ["origin", "HEAD:master"], False),
    ("creating a protected branch with its tags", "master", ["origin", "master", "--tags"], False),
    ("creating one, updating another", "master", ["origin", "master", "main"], True),
]


# Pushes go through lefthook with the shipped lefthook.yml: it skips a pre-push
# command when the checked-out branch has nothing left to push, so each case
# also runs with that branch already on the remote.
PUSH_RUNS = [(case, pushed) for case in PUSH_CASES for pushed in (False, True) if not pushed or case[1] == "feat/x"]
# From a main that is level with the remote.
PUSH_RUNS += [
    (("nothing to push", "main", ["origin", "main"], False), True),
    (("a tag", "main", ["origin", "v1"], False), True),
    (("--tags", "main", ["origin", "--tags"], False), True),
    (("deleting an unprotected branch", "main", ["origin", "--delete", "old"], False), True),
    (("deleting develop", "main", ["origin", "--delete", "develop"], True), True),
    (("another branch's commits to develop", "main", ["origin", "feat/x:develop"], True), True),
    (("main to a feature branch", "main", ["origin", "main:feat/y"], True), True),
]


def push_template() -> Path:
    """A project with the shipped hooks installed, and main, develop and old on its remote."""
    files = {p.relative_to(ROOT / "templates" / "github").as_posix(): p for p in PUSH.parent.iterdir() if p.is_file()}
    d = repo({
        "a.txt": "a\n",
        "lefthook.yml": (ROOT / "templates" / "lefthook.yml").read_text(encoding="utf-8"),
        **{f".github/{rel}": p.read_text(encoding="utf-8") for rel, p in files.items()},
    })
    for hook in (d / ".github" / "hooks").iterdir():
        hook.chmod(0o755)
    sh(d, "git", "add", "-A")
    sh(d, "git", "commit", "-q", "--amend", "--no-edit", "--no-verify")  # the modes, off Windows
    remote = d / ".git" / "remote.git"
    sh(d, "git", "init", "-q", "--bare", "-b", "trunk", str(remote))
    sh(d, "git", "remote", "add", "origin", "./.git/remote.git")  # relative, so a copy has its own
    sh(d, "git", "push", "-q", "origin", "main", "main:develop", "main:old", "--no-verify")
    sh(d, "git", "tag", "v1")
    sh(d, LEFTHOOK, "install")
    return d


def push_repo() -> Path:
    """A copy of push_template(): building it takes a dozen processes."""
    return Path(shutil.copytree(PUSH_TEMPLATE, Path(tempfile.mkdtemp(dir=WORK.name)) / "r"))


def check_push(run: tuple[tuple[str, str, list[str], bool], bool]) -> str | None:
    (name, branch, args, refused), pushed = run
    d = push_repo()
    stage(d, {"a.txt": "b\n"})
    sh(d, "git", "commit", "-qm", "feat: b", "--no-verify")
    for b in ("develop", "master", "feat/x"):
        sh(d, "git", "branch", b)
    sh(d, "git", "switch", "-q", branch)
    if pushed and branch == "main":
        sh(d, "git", "reset", "-q", "--hard", "origin/main")
        sh(d, "git", "branch", "-q", "-u", "origin/main")
    elif pushed:
        sh(d, "git", "push", "-q", "-u", "origin", "feat/x", "--no-verify")
    p = subprocess.run(["git", "push", *args], cwd=d, capture_output=True, text=True, encoding="utf-8")
    out = p.stdout + p.stderr
    # A push that fails for another reason is a failure either way.
    if (p.returncode != 0) != refused or ("Refusing push" in out) != refused:
        state = "already on the remote" if pushed else "not pushed yet"
        return f"no-push-to-protected: {name} ({state}): expected {'REFUSE' if refused else 'ALLOW'}, rc={p.returncode}: {out.strip()[-300:]}"
    return None


# (name, checked-out branch, is it on the remote?, push arguments, do the tests run?, refused by)
# feat/x has two code commits (tag `older` on the first, `tip` on the second),
# feat/y another code commit, and docs a Markdown one.
CANT_TEST, DOCS_ONLY = "can't test this push", "this push changes only docs"
SUITE_CASES: list[tuple[str, str, bool, list[str], bool, str | None]] = [
    ("the checked-out branch", "feat/x", False, ["origin", "feat/x"], True, None),
    ("under another name", "feat/x", False, ["origin", "HEAD:feat/z"], True, None),
    ("detached HEAD", "--detach", False, ["origin", "HEAD:refs/heads/feat/z"], True, None),
    ("another branch (#70)", "feat/x", True, ["origin", "feat/y"], False, CANT_TEST),
    ("another branch, from an unpushed one", "feat/x", False, ["origin", "feat/y"], False, CANT_TEST),
    ("another branch, from main", "main", True, ["origin", "feat/y"], False, CANT_TEST),
    ("two branches", "feat/x", False, ["origin", "feat/x", "feat/y"], False, CANT_TEST),
    ("nothing to push", "feat/x", True, ["origin", "feat/x"], False, None),
    ("pushed commits under another name", "feat/x", True, ["origin", "feat/x:feat/z"], False, None),
    ("deleting a branch", "feat/x", True, ["origin", "--delete", "old"], False, None),
    ("deleting a branch, from an unpushed one", "feat/x", False, ["origin", "--delete", "old"], False, None),
    ("a tag on a pushed commit", "feat/x", False, ["origin", "v1"], False, None),
    ("a tag on the checked-out commit", "feat/x", False, ["origin", "tip"], True, None),
    ("a branch and an older tag on it", "feat/x", False, ["origin", "feat/x", "older"], True, None),
    ("an older tag, without its branch", "feat/x", False, ["origin", "older"], False, CANT_TEST),
    ("docs only", "docs", False, ["origin", "docs"], True, DOCS_ONLY),
    ("docs only, not checked out", "feat/x", True, ["origin", "docs"], False, DOCS_ONLY),
    ("a tag on a docs commit", "docs", False, ["origin", "docs-tag"], True, None),
]


def check_suite(case: tuple[str, str, bool, list[str], bool, str | None]) -> str | None:
    name, branch, pushed, args, runs, refusal = case
    d = push_repo()
    commits = (("feat/x", "a.txt", "1\n", "older"), ("feat/x", "a.txt", "2\n", "tip"), ("feat/y", "y.txt", "y\n", "y"), ("docs", "x.md", "x\n", "docs-tag"))
    for b, file, text, tag in commits:
        sh(d, "git", "switch", "-q", *([b] if tag == "tip" else ["-c", b, "main"]))
        stage(d, {file: text})
        sh(d, "git", "commit", "-qm", f"feat: {tag}", "--no-verify")
        sh(d, "git", "tag", tag)
    sh(d, "git", "switch", "-q", *(["--detach", "feat/x"] if branch == "--detach" else [branch]))
    if pushed:
        sh(d, "git", "push", "-q", "-u", "origin", branch, "--no-verify")
    # Not committed: the suite is whatever is on disk.
    (d / ".github" / "test-command").write_text("echo SUITE-RAN\n", encoding="utf-8", newline="\n")

    def push() -> tuple[int, str]:
        p = subprocess.run(["git", "push", *args], cwd=d, capture_output=True, text=True, encoding="utf-8")
        return p.returncode, p.stdout + p.stderr

    if runs and not refusal:  # a failing suite must stop the same push
        ok = (d / ".github" / "test-command").read_bytes()
        (d / ".github" / "test-command").write_text("false\n", encoding="utf-8", newline="\n")
        if push()[0] == 0:
            return f"run-tests: {name}: a failing suite didn't stop the push"
        (d / ".github" / "test-command").write_bytes(ok)
    rc, out = push()
    refusals = [r for r in (CANT_TEST, DOCS_ONLY) if r in out]
    if (rc != 0) != bool(refusal) or ("SUITE-RAN" in out) != runs or (refusal not in refusals if refusal else refusals):
        return f"pre-push: {name}: expected runs={runs}, refusal={refusal}; rc={rc}: {out.strip()[-400:]}"
    return None


def check_old_wiring() -> str | None:
    """A lefthook.yml from before 3.0.2 passes no argument: the suite just runs."""
    d = push_repo()
    (d / ".github" / "test-command").write_text("echo SUITE-RAN\n", encoding="utf-8", newline="\n")
    p = subprocess.run(["git", "-c", "alias.t=!.github/hooks/run-tests.sh", "t"], cwd=d, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    return None if p.returncode == 0 and "SUITE-RAN" in p.stdout else f"run-tests without arguments: expected the suite to run: {p.stdout}{p.stderr}"


def check_missing_lefthook() -> str | None:
    """A hook that can't find lefthook must fail, not skip the checks."""
    d = push_repo()
    stage(d, {"a.txt": "c\n"})
    # Only git and its shell on PATH. The hook also tries the path of the
    # lefthook that installed it, so blank that out.
    hook = d / ".git" / "hooks" / "pre-commit"
    text = hook.read_text(encoding="utf-8")
    hook.write_text(re.sub(r"""[^\s"']*lefthook\.exe|/[^\s"']*/lefthook(?=["'\s])""", "/nonexistent/lefthook", text), encoding="utf-8", newline="\n")
    env = {k: v for k, v in os.environ.items() if k != "LEFTHOOK_BIN"}
    git = shutil.which("git") or "git"
    env["PATH"] = os.pathsep.join([str(Path(git).parent), str(Path(shutil.which("sh") or "/bin/sh").parent)])
    p = subprocess.run([git, "commit", "-m", "feat: c"], cwd=d, capture_output=True, text=True, encoding="utf-8", env=env)
    out = p.stdout + p.stderr
    return None if p.returncode != 0 and "Can't find lefthook in PATH" in out else f"missing lefthook: expected the commit to fail: rc={p.returncode}: {out.strip()[-300:]}"


def check_push_wiring() -> list[str]:
    """Every pre-push command, here and in the template, needs the settings the push cases test."""
    out = []
    for name in ("lefthook.yml", "templates/lefthook.yml"):
        text = (ROOT / name).read_text(encoding="utf-8")
        if not re.search(r"^assert_lefthook_installed: true$", text, re.M):
            out.append(f"{name}: needs `assert_lefthook_installed: true`")
        commands = re.findall(r"^    ([\w-]+):\n((?:      .*\n)+)", text.partition("\npre-push:\n")[2], re.M)
        if "no-push-to-protected" not in dict(commands):
            out.append(f"{name}: no no-push-to-protected command")
        for command, block in commands:
            if not all(x in block for x in ("use_stdin: true", "files: git ls-files lefthook.yml", "{files}")):
                out.append(f"{name}: {command} needs `use_stdin: true`, and `files:` with `{{files}}` in `run`")
    if (ROOT / ".github/hooks/no-push-to-protected.sh").read_bytes() != PUSH.read_bytes():
        out.append(".github/hooks/no-push-to-protected.sh differs from the template")
    return out


def check_tamper(case: tuple[str, dict, dict, str, bool]) -> str | None:
    name, base, change, msg, refused = case
    d = repo(base)
    stage(d, change)
    want = int(refused)
    if (rc := tamper(d, msg)) != want:
        return f"test-tamper: {name}: expected {'REFUSE' if refused else 'ALLOW'}, rc={rc}"
    # CI's mode reads the same change from history.
    sh(d, "git", "commit", "-qm", msg, "--no-verify")
    if (rc := run_tamper(d, "--range", "HEAD~1...HEAD")) != want:
        return f"test-tamper --range: {name}: expected {'REFUSE' if refused else 'ALLOW'}, rc={rc}"
    return None


def check_modules(case: tuple[str, str, set[int]]) -> str | None:
    name, source, want = case
    got = HOOK.rust_test_lines(source)
    return None if got == want else f"rust_test_lines: {name}: expected {sorted(want)}, got {sorted(got)}"


def check_dod(case: tuple[str, str, bool]) -> str | None:
    name, text, refused = case
    d = repo({"plinth/specs/a.nlspec.md": DOD_BASE})
    stage(d, {"plinth/specs/a.nlspec.md": text})
    rc = subprocess.run([sys.executable, str(DOD), "plinth/specs/a.nlspec.md"], cwd=d, capture_output=True).returncode
    if (rc == 1) != refused:
        return f"dod-evidence: {name}: expected {'REFUSE' if refused else 'ALLOW'}, rc={rc}"
    return None


parts = sys.argv[1:] or ["commit", "push"]
if set(parts) - {"commit", "push"}:
    sys.exit("usage: check_lefthook_gates.py [commit] [push]")
failures: list[str] = []
total = 0


def run_all(jobs: list[tuple]) -> None:
    """Each case has its own repo and spends its time in git, so they run side by side."""
    global total
    workers = max(4, min(10, (os.cpu_count() or 4) // 2))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        failures.extend(r for r in pool.map(lambda job: job[0](*job[1:]), jobs) if r)
    total += len(jobs)


def check_dod_all() -> str | None:
    """--all audits the whole file, including the old box."""
    d = repo({"plinth/specs/a.nlspec.md": DOD_BASE})
    rc = subprocess.run([sys.executable, str(DOD), "--all", "plinth/specs/a.nlspec.md"], cwd=d, capture_output=True).returncode
    return None if rc == 1 else "dod-evidence --all: expected the old evidence-less box to be flagged"


def check_tamper_merge() -> str | None:
    """Merging main into a branch brings in changes main already explained."""
    d = repo({"tests/fixtures/f.json": "1\n", "a.txt": "a\n"})
    sh(d, "git", "switch", "-qc", "feat")
    stage(d, {"a.txt": "b\n"})
    sh(d, "git", "commit", "-qm", "feat: a", "--no-verify")
    sh(d, "git", "switch", "-q", "main")
    stage(d, {"tests/fixtures/f.json": "2\n"})
    sh(d, "git", "commit", "-qm", "test: regen", "-m", "Test-Change: regenerated", "--no-verify")
    sh(d, "git", "switch", "-q", "feat")
    subprocess.run(["git", "merge", "--no-commit", "--no-ff", "main"], cwd=d, capture_output=True)
    return None if tamper(d, "Merge branch 'main' into feat") == 0 else "test-tamper: merging main into a branch: expected ALLOW"


if "commit" in parts:
    run_all([*((check_tamper, c) for c in CASES), *((check_dod, c) for c in DOD_CASES), *((check_modules, c) for c in MODULE_CASES), (check_dod_all,), (check_tamper_merge,)])
if "push" in parts:
    PUSH_TEMPLATE = push_template()
    run_all([*((check_push, r) for r in PUSH_RUNS), *((check_suite, c) for c in SUITE_CASES), (check_old_wiring,), (check_missing_lefthook,)])
    failures += check_push_wiring()
    total += 3

if failures:
    print("\n".join(failures))
    print(f"FAIL: {len(failures)} of {total}")
    sys.exit(1)
print(f"OK: {total} checks")
