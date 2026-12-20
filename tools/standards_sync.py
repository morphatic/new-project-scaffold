#!/usr/bin/env python3
"""
standards_sync.py — compare a project with the ecosystem standards, and sync it.

    python3 tools/standards_sync.py --check PROJECT_DIR [--json]
    python3 tools/standards_sync.py --apply PROJECT_DIR

The standards (morphatic/new-project-scaffold#9, #10) live in this repo's
templates/. Each project carries copies; templates/standards-manifest.json
lists them and how each one syncs:

  exact   copied verbatim (AGENTS.md, coding standards, git hooks, PR
          template, labels, review configs, setup-github.sh)
  create  written only if missing (deviations.md, test-audit-log.md)
  review  customized per project (ci.yml, lefthook.yml, other workflows):
          never overwritten; --check reports the diff, a person or agent
          merges what applies

An entry with "when" applies only if that path already exists in the
project (a Rust standard only in Rust projects). A project opts a file out
with a line `sync-skip: <project path>` in plinth/deviations.md, which is
also where it records why.

--check   changes nothing. Prints drift and exits 1 if any `exact` or
          `create` file is behind (the weekday digest runs this and files a
          `standards-sync` issue; it never changes a repo).
--apply   run from a thread opened IN that project (AGENTS.md § Cross-repo
          work): copies `exact` files, creates `create` files, writes the
          standards version, and prints the `review` diffs still to merge.
          Commit the result on a `chore/standards-sync` branch and open a PR.
"""
# cspell:ignore morphatic tpath ppath keepends tofile coderabbit greptile
from __future__ import annotations

import difflib
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / "templates"
MANIFEST = TEMPLATES / "standards-manifest.json"


def read(p: Path) -> str | None:
    try:
        return p.read_text(encoding="utf-8").replace("\r\n", "\n")
    except (OSError, UnicodeDecodeError):
        return None


def skipped_paths(project: Path) -> set[str]:
    text = read(project / "plinth" / "deviations.md") or ""
    return {m.group(1).strip().strip("`") for m in re.finditer(r"(?im)^\W*sync-skip:\s*(\S+)", text)}


def standards_version() -> str:
    return (read(TEMPLATES / "plinth" / "STANDARDS_VERSION") or "unknown").strip()


def evaluate(project: Path) -> list[dict]:
    manifest = json.loads(read(MANIFEST) or "{}")
    skips = skipped_paths(project)
    results = []
    for entry in manifest.get("files", []):
        tpath = TEMPLATES / entry["template"]
        ppath = project / entry["project"]
        rel = entry["project"]
        mode = entry["mode"]
        if "when" in entry and not (project / entry["when"]).exists():
            continue
        if rel in skips:
            results.append({"path": rel, "mode": mode, "state": "skipped (deviations.md)"})
            continue
        want = read(tpath)
        if want is None:
            results.append({"path": rel, "mode": mode, "state": "template missing"})
            continue
        have = read(ppath)
        if have is None:
            state = "missing"
        elif have == want:
            state = "current"
        elif mode == "create":
            state = "current"  # project-owned once created
        else:
            state = "differs"
        diff = ""
        if state == "differs" and mode == "review":
            diff = "".join(difflib.unified_diff(
                have.splitlines(keepends=True), want.splitlines(keepends=True),
                fromfile=f"project/{rel}", tofile=f"standard/{rel}", n=2))
        results.append({"path": rel, "mode": mode, "state": state, "diff": diff, "template": str(tpath)})
    return results


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[0] not in ("--check", "--apply"):
        print(__doc__)
        return 2
    action, project = argv[0], Path(argv[1]).resolve()
    as_json = "--json" in argv
    if not (project / ".git").exists():
        print(f"standards_sync: {project} is not a git repository", file=sys.stderr)
        return 2
    results = evaluate(project)
    version = standards_version()
    have_version = (read(project / "plinth" / "STANDARDS_VERSION") or "none").strip()
    behind = [r for r in results if r["mode"] in ("exact", "create") and r["state"] in ("missing", "differs")]
    to_review = [r for r in results if r["mode"] == "review" and r["state"] in ("missing", "differs")]

    if action == "--check":
        if as_json:
            print(json.dumps({
                "project": str(project), "standards": version, "project_standards": have_version,
                "behind": [r["path"] for r in behind], "review": [r["path"] for r in to_review],
            }, indent=2))
        else:
            print(f"{project.name}: standards {have_version} (current: {version})")
            for r in results:
                if r["state"] != "current":
                    print(f"  {r['state']:<24} {r['mode']:<7} {r['path']}")
            if not behind and not to_review and have_version == version:
                print("  up to date")
        return 1 if (behind or have_version != version) else 0

    # --apply
    if version == "unknown":
        print("standards_sync: templates/plinth/STANDARDS_VERSION is missing; refusing to apply.", file=sys.stderr)
        return 2
    for r in behind:
        dest = project / r["path"]
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(r["template"], dest)
        if dest.suffix in (".sh", ".py"):
            dest.chmod(dest.stat().st_mode | 0o111)
        print(f"  {'created' if r['state'] == 'missing' else 'updated'}  {r['path']}")
    vfile = project / "plinth" / "STANDARDS_VERSION"
    vfile.parent.mkdir(parents=True, exist_ok=True)
    vfile.write_text(version + "\n", encoding="utf-8", newline="\n")
    print(f"  version  plinth/STANDARDS_VERSION -> {version}")
    if to_review:
        print("\nReview by hand (customized per project; merge what applies, record any")
        print("deliberate difference in plinth/deviations.md):\n")
        for r in to_review:
            print(f"--- {r['path']} ({r['state']})")
            print(r["diff"] or f"  (missing: template at {r['template']})")
    print("\nNext: commit on a chore/standards-sync branch and open a PR (CLAUDE.md "
          "must import @AGENTS.md; see the README's manual-port steps).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
