#!/usr/bin/env python3
"""
standards_sync.py — compare a project with the ecosystem standards, and sync it.

    python3 tools/standards_sync.py check PROJECT_DIR [--json]
    python3 tools/standards_sync.py apply PROJECT_DIR
    python3 tools/standards_sync.py mark-synced PROJECT_DIR

The standards (morphatic/new-project-scaffold#9, #10) live in this repo's
templates/. templates/standards-manifest.json lists every synced file:

  exact        copied verbatim (coding standards, git hooks, PR and issue
               templates, labels, review configs, setup script, ...)
  head         synced above a marker line, the project's own below it
               (AGENTS.md: the shared contract, then the project section after
               `<!-- standards:project-section ... -->`). Only the part above
               the marker is compared and replaced; the project section is
               kept byte for byte. A project file with no marker yet is not
               overwritten: the standard is written beside it as
               <name>.standards<ext>, to merge by hand (#23).
  create       written only if missing (deviations.md, test-audit-log.md)
  merge-words  the template cspell `words` are merged into the project's list
  review       customized per project (ci.yml, lefthook.yml, workflows):
               never written; reported only when the STANDARD changed since
               the project last synced, with that change as a diff

The project's plinth/standards.lock records, per synced file, the hash of the
template it was last reconciled with; plinth/STANDARDS_VERSION records the
standards version. A project opts a file out with a line
`sync-skip: <project path>` in plinth/deviations.md.

Git hooks (`.github/hooks/*.sh`, `*.py`) must also be executable in git:
lefthook runs the `.sh` ones directly, so a 100644 hook fails every commit on a
Linux or macOS clone with "Permission denied". Windows ignores the bit and
hides the problem (#34).

check        changes nothing. Exit 0 = current, 1 = behind, 2 = error. An
             up-to-date `.sh` hook without the executable bit is reported as
             `not-executable` and counts as behind. The
             weekday digest runs it and files a `standards-sync` issue; it
             never changes a repo.
apply        run from a thread opened IN the project (AGENTS.md § Cross-repo
             work). Copies `exact` files — except on the project's FIRST sync
             (no STANDARDS_VERSION yet), where a file that differs is not
             overwritten: a <name>.standards<ext> copy is written beside it to
             merge by hand (a project's own coding standard may hold project
             rules that belong in plinth/deviations.md). Updates the shared
             part of `head` files (AGENTS.md) and keeps the project section.
             Creates `create` files, merges cspell words, and prints the
             `review` changes to merge. Marks every tracked hook executable
             in git, written by this run or not. Does NOT stamp the version.
mark-synced  after the hand merge: records every template hash in
             plinth/standards.lock and writes plinth/STANDARDS_VERSION. Only
             then does `check` report the project as current.
"""
# cspell:ignore morphatic tpath keepends tofile
from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / "templates"
MANIFEST = TEMPLATES / "standards-manifest.json"
LOCK = "plinth/standards.lock"
VERSION = "plinth/STANDARDS_VERSION"
# Ends the synced head of a `head` file; the rest is the project's own.
MARKER = re.compile(r"^<!-- standards:project-section\b.*$", re.M)


class SyncError(Exception):
    pass


def read(p: Path) -> str | None:
    """Text with LF line endings; None if missing. Raises on undecodable."""
    if not p.is_file():
        return None
    try:
        return p.read_text(encoding="utf-8").replace("\r\n", "\n")
    except UnicodeDecodeError as e:
        raise SyncError(f"{p}: not UTF-8 text") from e


def write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def semver(v: str) -> tuple[int, ...] | None:
    m = re.fullmatch(r"\s*v?(\d+)\.(\d+)\.(\d+)\s*", v or "")
    return tuple(int(x) for x in m.groups()) if m else None


def scaffold_commit() -> str:
    try:
        return subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"],
                              capture_output=True, encoding="utf-8", check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def load_manifest() -> list[dict]:
    try:
        manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise SyncError(f"cannot read {MANIFEST}: {e}") from e
    files = manifest.get("files")
    if not files:
        raise SyncError(f"{MANIFEST} lists no files")
    return files


def skipped_paths(project: Path, manifest_paths: set[str]) -> tuple[set[str], list[str]]:
    text = read(project / "plinth" / "deviations.md") or ""
    skips, warnings = set(), []
    # The path must start with a path character, so prose that documents the
    # syntax ("a `sync-skip:` line", "sync-skip: <project path>") isn't
    # mistaken for an entry.
    for m in re.finditer(r"(?im)sync-skip:[ \t]*[`'\"]?([\w.][^\s|]*)", text):
        # Tolerate Markdown around the path: backticks, quotes, trailing
        # punctuation (but not a leading dot: `.github/...`).
        path = m.group(1).strip("`'\"").rstrip(",.;:|").strip("`'\"").removeprefix("./")
        if path in manifest_paths:
            skips.add(path)
        else:
            warnings.append(f"deviations.md: sync-skip names '{path}', which isn't a synced file")
    return skips, warnings


def load_lock(project: Path) -> dict[str, str]:
    text = read(project / LOCK)
    if not text:
        return {}
    try:
        return json.loads(text).get("templates", {})
    except ValueError:
        return {}


def template_at_lock(rel_template: str, locked_hash: str) -> str | None:
    """The template content the project last synced with, found in this repo's history."""
    try:
        revs = subprocess.run(
            ["git", "-C", str(ROOT), "log", "--format=%H", "--", f"templates/{rel_template}"],
            capture_output=True, encoding="utf-8", check=True).stdout.split()
    except (OSError, subprocess.CalledProcessError):
        return None
    for rev in revs:
        try:
            text = subprocess.run(
                ["git", "-C", str(ROOT), "show", f"{rev}:templates/{rel_template}"],
                capture_output=True, encoding="utf-8", errors="replace", check=True).stdout
        except subprocess.CalledProcessError:
            continue
        if digest(text.replace("\r\n", "\n")) == locked_hash:
            return text.replace("\r\n", "\n")
    return None


def split_head(text: str) -> tuple[str, str] | None:
    """(head through the marker line, project section) or None without a marker."""
    m = MARKER.search(text)
    return (text[: m.end()], text[m.end():]) if m else None


def is_hook(rel: str) -> bool:
    return "/hooks/" in "/" + rel and rel.endswith((".sh", ".py"))


def index_modes(project: Path, paths: list[str]) -> dict[str, str]:
    """{path: git index mode} for the tracked ones among `paths`."""
    if not paths:
        return {}
    out = subprocess.run(["git", "-C", str(project), "ls-files", "-s", "-z", "--", *paths],
                         capture_output=True, encoding="utf-8", check=True).stdout
    return {path: meta.split()[0] for meta, path in (line.split("\t", 1) for line in out.split("\0") if line)}


def mark_executable(project: Path, results: list[dict], written: list[str]) -> None:
    """Set the executable bit, on disk and in git, on every hook that needs it."""
    hooks = [r["path"] for r in results if is_hook(r["path"]) and r["state"] != "skipped" and (project / r["path"]).is_file()]
    modes = index_modes(project, hooks)
    todo = [p for p in hooks if p in written or modes.get(p) == "100644"]
    if not todo:
        return
    for p in todo:  # no effect on Windows; elsewhere a later `git add` would undo the index bit without it
        (project / p).chmod((project / p).stat().st_mode | 0o111)
    done = subprocess.run(["git", "-C", str(project), "update-index", "--add", "--chmod=+x", "--", *todo],
                          capture_output=True, encoding="utf-8", errors="replace")
    if done.returncode:
        raise SyncError(f"couldn't mark the hooks executable in git: {done.stderr.strip()}")
    for p in todo:
        if p not in written:
            print(f"  chmod +x {p}")


def evaluate(project: Path) -> tuple[list[dict], list[str]]:
    entries = load_manifest()
    lock = load_lock(project)
    skips, warnings = skipped_paths(project, {e["project"] for e in entries})
    results = []
    for e in entries:
        rel, mode = e["project"], e["mode"]
        if "when" in e and not (project / e["when"]).exists():
            continue
        r = {"path": rel, "mode": mode, "template": e["template"]}
        if rel in skips:
            results.append({**r, "state": "skipped"})
            continue
        try:
            want = read(TEMPLATES / e["template"])
        except SyncError:
            want = None
        if want is None:
            results.append({**r, "state": "template-missing"})
            continue
        r["want"], r["hash"] = want, digest(want)
        if mode == "head":
            parts = split_head(want)
            if parts is None:
                results.append({**r, "state": "template-missing"})
                continue
            r["want_head"], r["hash"] = parts[0], digest(parts[0])
        try:
            have = read(project / rel)
        except SyncError:
            results.append({**r, "state": "unreadable"})
            continue
        if mode == "merge-words":
            missing_words = []
            if have is not None:
                try:
                    have_words = {w.lower() for w in json.loads(have).get("words", [])}
                    missing_words = [w for w in json.loads(want).get("words", []) if w.lower() not in have_words]
                except ValueError:
                    results.append({**r, "state": "unreadable"})
                    continue
            r["missing_words"] = missing_words
            state = "missing" if have is None else ("behind" if missing_words else "current")
        elif have is None:
            state = "missing"
        elif mode == "head":
            parts = split_head(have)
            if parts is None:
                r["no_marker"] = True
                state = "behind"
            else:
                r["have_tail"] = parts[1]
                state = "current" if parts[0] == r["want_head"] else "behind"
        elif mode == "create" or have == want:
            state = "current"
        elif mode == "exact":
            state = "behind"
        else:  # review: report only when the standard changed since the last sync
            locked = lock.get(rel)
            if locked == r["hash"]:
                state = "current"
            else:
                base = template_at_lock(e["template"], locked) if locked else None
                r["diff"] = "".join(difflib.unified_diff(
                    (base if base is not None else have).splitlines(keepends=True),
                    want.splitlines(keepends=True),
                    fromfile=f"{'standard at last sync' if base is not None else 'project'}/{rel}",
                    tofile=f"standard now/{rel}", n=2))
                state = "review" if r["diff"] else "current"
        results.append({**r, "state": state})
    # .py hooks run through python3, so a missing bit there breaks nothing: apply
    # sets it, but it isn't worth reporting a project as behind for.
    shell_hooks = [r for r in results if r["state"] == "current" and is_hook(r["path"]) and r["path"].endswith(".sh")]
    modes = index_modes(project, [r["path"] for r in shell_hooks])
    for r in shell_hooks:
        if modes.get(r["path"]) == "100644":
            r["state"] = "not-executable"
    return results, warnings


def project_state(project: Path) -> tuple[str, str]:
    current = (read(TEMPLATES / "plinth" / "STANDARDS_VERSION") or "").strip()
    have = (read(project / VERSION) or "").strip()
    return current, have


def cmd_check(project: Path, as_json: bool) -> int:
    results, warnings = evaluate(project)
    current, have = project_state(project)
    behind = [r for r in results if r["state"] in ("missing", "behind", "review", "not-executable")]
    is_current = not behind and have == current
    if as_json:
        print(json.dumps({
            "project": str(project), "standards": current, "project_standards": have or None,
            "scaffold_commit": scaffold_commit(), "current": is_current, "warnings": warnings,
            "files": [{k: r[k] for k in ("path", "mode", "state")} for r in results],
        }, indent=2))
    else:
        print(f"{project.name}: standards {have or 'none'} (current: {current or 'unknown'}, scaffold {scaffold_commit()})")
        for w in warnings:
            print(f"  ! {w}")
        for r in results:
            if r["state"] != "current":
                print(f"  {r['state']:<17} {r['mode']:<12} {r['path']}")
        if is_current:
            print("  up to date")
    return 0 if is_current else 1


def cmd_apply(project: Path) -> int:
    current, have = project_state(project)
    if not semver(current):
        raise SyncError("templates/plinth/STANDARDS_VERSION is missing or not semver")
    if have and semver(have) and semver(have) > semver(current):
        raise SyncError(f"the project is on standards {have}, newer than this scaffold checkout ({current}). "
                        "Update ~/dev/new-project-scaffold (git switch main && git pull --ff-only) first.")
    first_sync = not have
    results, warnings = evaluate(project)
    for w in warnings:
        print(f"  ! {w}")
    print(f"Syncing {project.name} to standards {current} (scaffold {scaffold_commit()})"
          + (" — FIRST SYNC: differing files are not overwritten" if first_sync else ""))
    written: list[str] = []
    to_merge: list[str] = []
    for r in results:
        dest = project / r["path"]
        if r["state"] == "missing" and r["mode"] in ("exact", "head", "create", "merge-words"):
            write(dest, r["want"])
            print(f"  created  {r['path']}")
        elif r["state"] == "behind" and r["mode"] == "exact":
            if first_sync:
                side = dest.with_name(dest.stem + ".standards" + dest.suffix)
                write(side, r["want"])
                to_merge.append(f"{r['path']}  ←  {side.relative_to(project).as_posix()}")
                print(f"  kept     {r['path']} (differs; standard written to {side.name})")
                continue
            write(dest, r["want"])
            print(f"  updated  {r['path']}")
        elif r["state"] == "behind" and r["mode"] == "head":
            if r.get("no_marker"):
                side = dest.with_name(dest.stem + ".standards" + dest.suffix)
                write(side, r["want"])
                to_merge.append(f"{r['path']}  ←  {side.relative_to(project).as_posix()}  (add the project-section marker)")
                print(f"  kept     {r['path']} (no project-section marker; standard written to {side.name})")
                continue
            write(dest, r["want_head"] + r["have_tail"])
            print(f"  updated  {r['path']} (shared part; project section kept)")
        elif r["state"] == "behind" and r["mode"] == "merge-words":
            data = json.loads(read(dest) or "{}")
            # A list, not a set: words that differ only in case tie, and a set
            # would put them in a different order on every run (#72).
            data["words"] = sorted([*data.get("words", []), *r["missing_words"]], key=str.lower)
            write(dest, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
            print(f"  merged   {r['path']}: +{len(r['missing_words'])} words")
        else:
            continue
        written.append(r["path"])
    mark_executable(project, results, written)
    reviews = [r for r in results if r["state"] == "review"]
    if to_merge:
        print("\nMerge by hand. Shared rules come from the standard. In AGENTS.md, the project's")
        print("own content goes below the project-section marker (start from the .standards")
        print("copy and move it there); only true exceptions to the shared contract go to")
        print("plinth/deviations.md. Then delete the .standards copy:")
        for line in to_merge:
            print(f"  {line}")
    if reviews:
        print("\nReview files: merge what the standard changed (keep the project's own")
        print("customizations; record deliberate differences in plinth/deviations.md):\n")
        for r in reviews:
            print(f"--- {r['path']}")
            print(r.get("diff") or "")
    print("\nWhen everything above is merged and checks pass, run:")
    print(f"  python3 {Path(__file__).resolve().as_posix()} mark-synced .")
    return 0


def cmd_mark_synced(project: Path) -> int:
    current, _ = project_state(project)
    if not semver(current):
        raise SyncError("templates/plinth/STANDARDS_VERSION is missing or not semver")
    results, _ = evaluate(project)
    leftovers = [r["path"] for r in results if r["state"] in ("missing", "behind")]
    pending = [p for p in project.rglob("*.standards*") if ".git" not in p.parts]
    if leftovers or pending:
        for p in leftovers:
            print(f"  still behind: {p}")
        for p in pending:
            print(f"  not yet merged: {p.relative_to(project).as_posix()}")
        raise SyncError("not marking synced: finish the items above first")
    mark_executable(project, results, [])  # a hook merged by hand may lack the bit
    lock = {r["path"]: r["hash"] for r in results if "hash" in r}
    write(project / LOCK, json.dumps({"standards": current, "scaffold_commit": scaffold_commit(),
                                      "templates": lock}, indent=2, sort_keys=True) + "\n")
    write(project / VERSION, current + "\n")
    print(f"  marked synced: standards {current}; {len(lock)} files recorded in {LOCK}")
    return 0


def main(argv: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["check", "apply", "mark-synced"])
    ap.add_argument("project", type=Path)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    project = args.project.resolve()
    try:
        top = subprocess.run(["git", "-C", str(project), "rev-parse", "--show-toplevel"],
                             capture_output=True, encoding="utf-8", check=True).stdout.strip()
        if Path(top).resolve() != project:
            raise SyncError(f"{project} is not the top of a git repository")
        if args.action == "check":
            return cmd_check(project, args.json)
        if args.action == "apply":
            return cmd_apply(project)
        return cmd_mark_synced(project)
    except (OSError, subprocess.CalledProcessError):
        print(f"standards_sync: {project} is not a git repository", file=sys.stderr)
        return 2
    except SyncError as e:
        print(f"standards_sync: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
