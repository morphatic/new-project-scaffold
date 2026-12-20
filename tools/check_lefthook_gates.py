#!/usr/bin/env python3
"""
check_lefthook_gates.py — regression checks for the scaffold's git-level gates:
templates/github/hooks/test-tamper.py and dod-evidence.py.

Builds throwaway git repos, stages a change, and asserts whether each check
refuses it. Run after changing either script:

    python3 tools/check_lefthook_gates.py
"""
# cspell:ignore untick muls backticked
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TAMPER = ROOT / "templates" / "github" / "hooks" / "test-tamper.py"
DOD = ROOT / "templates" / "github" / "hooks" / "dod-evidence.py"


def sh(cwd: Path, *args: str) -> None:
    subprocess.run(args, cwd=cwd, check=True, capture_output=True)


def repo(files: dict[str, str]) -> Path:
    d = Path(tempfile.mkdtemp(prefix="gates-"))
    sh(d, "git", "init", "-q", "-b", "main")
    sh(d, "git", "config", "user.email", "t@t")
    sh(d, "git", "config", "user.name", "t")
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
    return subprocess.run(
        [sys.executable, str(TAMPER), str(msg)], cwd=d, capture_output=True, text=True
    ).returncode


TS_BASE = "describe('a', () => {\n  it('adds', () => { expect(add(1, 2)).toBe(3); });\n  it('subs', () => { expect(sub(3, 1)).toBe(2); });\n});\n"
RS_BASE = "#[cfg(test)]\nmod tests {\n    const TOL: f64 = 1e-9;\n    #[test]\n    fn sun_longitude() { assert!((x() - 1.0).abs() < 1e-9); }\n}\n"
PY_BASE = "import pytest\n\n\ndef test_a():\n    assert f() == pytest.approx(1.0, abs=1e-9)\n"

# (name, base files, staged change, commit message, expect refused?)
CASES: list[tuple[str, dict, dict, str, bool]] = [
    ("adds it.skip", {"src/a.test.ts": TS_BASE}, {"src/a.test.ts": TS_BASE.replace("it('subs'", "it.skip('subs'")}, "test: x", True),
    ("adds .only", {"src/a.test.ts": TS_BASE}, {"src/a.test.ts": TS_BASE.replace("it('subs'", "it.only('subs'")}, "test: x", True),
    ("adds #[ignore]", {"tests/t.rs": RS_BASE}, {"tests/t.rs": RS_BASE.replace("    #[test]\n", "    #[test]\n    #[ignore]\n")}, "test: x", True),
    ("adds pytest skip", {"tests/test_a.py": PY_BASE}, {"tests/test_a.py": PY_BASE.replace("def test_a", "@pytest.mark.skip\ndef test_a")}, "test: x", True),
    ("adds @wip tag", {"features/a.feature": "Feature: a\n  Scenario: b\n    Given c\n"}, {"features/a.feature": "Feature: a\n  @wip\n  Scenario: b\n    Given c\n"}, "test: x", True),
    ("deletes a test", {"src/a.test.ts": TS_BASE}, {"src/a.test.ts": TS_BASE.replace("  it('subs', () => { expect(sub(3, 1)).toBe(2); });\n", "")}, "test: x", True),
    ("deletes a test file", {"tests/test_a.py": PY_BASE}, {"tests/test_a.py": None}, "test: x", True),
    ("widens a test tolerance", {"tests/t.rs": RS_BASE}, {"tests/t.rs": RS_BASE.replace("const TOL: f64 = 1e-9", "const TOL: f64 = 1e-6")}, "test: x", True),
    ("widens pytest.approx", {"tests/test_a.py": PY_BASE}, {"tests/test_a.py": PY_BASE.replace("abs=1e-9", "abs=1e-3")}, "test: x", True),
    ("widens a source TOLERANCE const", {"src/lib.rs": "pub const MAX_TOLERANCE: f64 = 1e-9;\n"}, {"src/lib.rs": "pub const MAX_TOLERANCE: f64 = 1e-6;\n"}, "fix: x", True),
    ("edits a fixture", {"tests/fixtures/a.json": "{\"v\": 1}\n"}, {"tests/fixtures/a.json": "{\"v\": 2}\n"}, "test: x", True),
    ("edits a snapshot", {"src/__snapshots__/a.snap": "x\n"}, {"src/__snapshots__/a.snap": "y\n"}, "test: x", True),
    # allowed
    ("trailer explains it", {"src/a.test.ts": TS_BASE}, {"src/a.test.ts": TS_BASE.replace("it('subs'", "it.skip('subs'")}, "test: x\n\nTest-Change: flaky upstream, tracked in #12\n", False),
    ("inline legacy marker", {"src/a.test.ts": TS_BASE}, {"src/a.test.ts": TS_BASE.replace("it('subs'", "// tdd-guard: allow-skip (tracked in #3)\n  it.skip('subs'").replace("it.skip('subs', () => { expect(sub(3, 1)).toBe(2); });", "it.skip('subs', () => { expect(sub(3, 1)).toBe(2); }); // tdd-guard: allow-skip")}, "test: x", False),
    ("adds a new test", {"src/a.test.ts": TS_BASE}, {"src/a.test.ts": TS_BASE.replace("});\n", "  it('muls', () => { expect(mul(2, 3)).toBe(6); });\n});\n")}, "test: x", False),
    ("adds a new fixture", {"tests/t.rs": RS_BASE}, {"tests/fixtures/new.json": "{}\n"}, "test: x", False),
    ("env-gated runIf", {"src/a.test.ts": TS_BASE}, {"src/a.test.ts": TS_BASE.replace("it('subs'", "it.runIf(process.env.API_KEY)('subs'")}, "test: x", False),
    ("env-gated skipIf", {"src/a.test.ts": TS_BASE}, {"src/a.test.ts": TS_BASE.replace("it('subs'", "it.skipIf(!process.env.API_KEY)('subs'")}, "test: x", False),
    ("non-env skipIf refused", {"src/a.test.ts": TS_BASE}, {"src/a.test.ts": TS_BASE.replace("it('subs'", "it.skipIf(slow)('subs'")}, "test: x", True),
    ("source orb is domain data", {"src/aspects.rs": "pub fn default_orb() -> f64 { 8.0 }\nlet orb = 8.0;\n"}, {"src/aspects.rs": "pub fn default_orb() -> f64 { 6.0 }\nlet orb = 6.0;\n"}, "feat: x", False),
    ("Iterator::skip in Rust test", {"tests/t.rs": RS_BASE}, {"tests/t.rs": RS_BASE.replace("x() - 1.0", "v.iter().skip(1).count() as f64 - 1.0")}, "test: x", False),
    ("rename test body only", {"src/a.test.ts": TS_BASE}, {"src/a.test.ts": TS_BASE.replace("expect(add(1, 2)).toBe(3)", "expect(add(2, 2)).toBe(4)")}, "test: x", False),
]

DOD_BASE = "# Spec\n\n## 9. Definition of Done\n\n- [ ] Parses dates.\n- [x] Old box without evidence.\n"
DOD_CASES: list[tuple[str, str, bool]] = [
    ("tick without evidence", DOD_BASE.replace("- [ ] Parses dates.", "- [x] Parses dates."), True),
    ("tick with backticked test", DOD_BASE.replace("- [ ] Parses dates.", "- [x] Parses dates. `parses_dates`"), False),
    ("tick with **CI**", DOD_BASE.replace("- [ ] Parses dates.", "- [x] Parses dates. **CI**."), False),
    ("tick with dated manual", DOD_BASE.replace("- [ ] Parses dates.", "- [x] Parses dates. **manual, 2026-12-20**"), False),
    ("tick with evidence on continuation", DOD_BASE.replace("- [ ] Parses dates.", "- [x] Parses dates\n  per the spec. Evidence: #42"), False),
    ("untouched old box is not flagged", DOD_BASE + "\nMore text.\n", False),
    ("tick outside DoD is ignored", DOD_BASE.replace("# Spec\n", "# Spec\n\n## Todo\n\n- [x] whatever\n"), False),
]

failures: list[str] = []
for name, base, change, msg, refused in CASES:
    d = repo(base)
    stage(d, change)
    rc = tamper(d, msg)
    if (rc == 1) != refused:
        failures.append(f"test-tamper: {name}: expected {'REFUSE' if refused else 'ALLOW'}, rc={rc}")

for name, text, refused in DOD_CASES:
    d = repo({"plinth/specs/a.nlspec.md": DOD_BASE})
    stage(d, {"plinth/specs/a.nlspec.md": text})
    rc = subprocess.run([sys.executable, str(DOD), "plinth/specs/a.nlspec.md"], cwd=d, capture_output=True).returncode
    if (rc == 1) != refused:
        failures.append(f"dod-evidence: {name}: expected {'REFUSE' if refused else 'ALLOW'}, rc={rc}")

# --all audits the whole file, including the old box.
d = repo({"plinth/specs/a.nlspec.md": DOD_BASE})
if subprocess.run([sys.executable, str(DOD), "--all", "plinth/specs/a.nlspec.md"], cwd=d, capture_output=True).returncode != 1:
    failures.append("dod-evidence --all: expected the old evidence-less box to be flagged")

total = len(CASES) + len(DOD_CASES) + 1
if failures:
    print("\n".join(failures))
    print(f"FAIL: {len(failures)} of {total}")
    sys.exit(1)
print(f"OK: {total} checks")
