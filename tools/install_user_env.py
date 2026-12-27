#!/usr/bin/env python3
"""
install_user_env.py — the JSON-merging half of install.sh.

    python3 tools/install_user_env.py settings [--dry-run]
    python3 tools/install_user_env.py mcp      [--dry-run]
    python3 tools/install_user_env.py retire   [--dry-run]
    python3 tools/install_user_env.py schedule [--dry-run]

settings
    Merges user/settings.json (the managed fragment) into
    ~/.claude/settings.json. Every top-level key in the fragment is owned by
    this repo and replaced wholesale, except `env`, whose keys are merged so a
    variable added by hand survives. Keys in REMOVED_KEYS are deleted. Keys the
    fragment doesn't mention (plugins, status line, UI choices, ...) are left
    alone: Claude Code writes those itself.
    Placeholders: {{CLAUDE_DIR}} becomes the ~/.claude path in the form hook
    commands need on this machine; {{LEFTHOOK_BIN}} becomes the lefthook shim
    on PATH (the variable is dropped if lefthook isn't installed).
    The previous file is backed up next to it before any write.

mcp
    Pins the user-scope MCP servers listed in user/mcp-servers.json. Only the
    fields given there (command, args) are changed; every other field of the
    live entry (env, headers, ...) is carried over, so keys stored in it are
    kept. The JSON is passed to `claude mcp add-json` on stdin, never on the
    command line, and never printed. A server that isn't configured yet is
    skipped: adding one needs its secrets, which is a manual step.
    `claude mcp` can only replace a server by removing it first, so the
    config file (holding the stored secrets) is backed up before the first
    removal, and a failed add is rolled back by re-adding the old entry.

retire
    Deletes the ~/.claude files listed in user/retired.txt.

schedule
    Registers tools/prune_cargo_targets.py as a weekly Windows scheduled task
    for the current user (no admin rights). It runs from this checkout, so
    editing the script needs no reinstall. Skipped on other systems, and in a
    sandboxed run (CLAUDE_CONFIG_DIR set), because a task is machine-wide.

Never prints a value from env, headers or any other field it does not own.
"""
# cspell:ignore pythonw
from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
USER = REPO / "user"
CLAUDE_DIR = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
# `claude` keeps .claude.json in $CLAUDE_CONFIG_DIR when that is set, else in
# the home directory. Follow the same rule, so a sandboxed run
# (CLAUDE_CONFIG_DIR=<tmp>) never touches the real file.
CLAUDE_JSON = (
    Path(os.environ["CLAUDE_CONFIG_DIR"]) / ".claude.json"
    if os.environ.get("CLAUDE_CONFIG_DIR")
    else Path.home() / ".claude.json"
)

# Top-level settings keys this repo deletes (ignored or retired upstream).
# effortLevel: ignored in user settings for Opus/Sonnet/Haiku 5.5 and Fable 5.2+;
# per-model effort lives in modelSettings instead.
REMOVED_KEYS = ["effortLevel"]


def bash_path(p: Path) -> str:
    """C:\\Users\\x -> /c/Users/x on Windows (hook commands run under bash)."""
    s = str(p).replace("\\", "/")
    if len(s) >= 2 and s[1] == ":":
        s = "/" + s[0].lower() + s[2:]
    return s


def find_lefthook() -> str | None:
    found = shutil.which("lefthook")
    if not found:
        return None
    path = Path(found)
    # On Windows `which` resolves via PATHEXT to lefthook.CMD, but the git
    # hooks run under sh and need pnpm's extensionless shell shim beside it.
    shim = path.with_suffix("")
    if path.suffix.lower() in (".cmd", ".ps1", ".bat") and shim.exists():
        path = shim
    return bash_path(path)


def render(obj, subs: dict[str, str | None]):
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            r = render(v, subs)
            if r is not _DROP:
                out[k] = r
        return out
    if isinstance(obj, list):
        return [r for r in (render(v, subs) for v in obj) if r is not _DROP]
    if isinstance(obj, str):
        for key, val in subs.items():
            token = "{{" + key + "}}"
            if token in obj:
                if val is None:
                    return _DROP
                obj = obj.replace(token, val)
        return obj
    return obj


_DROP = object()


def write_atomic(path: Path, text: str) -> None:
    """Write via a temp file and rename, so a crash never leaves half a file."""
    tmp = path.with_name(path.name + ".tmp-install")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)


def backup(path: Path) -> Path:
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = path.with_name(f"{path.name}.bak-install-{stamp}")
    shutil.copy2(path, dest)
    return dest


def cmd_settings(dry_run: bool) -> int:
    live_path = CLAUDE_DIR / "settings.json"
    live = json.loads(live_path.read_text(encoding="utf-8")) if live_path.exists() else {}
    fragment = json.loads((USER / "settings.json").read_text(encoding="utf-8"))
    lefthook = find_lefthook()
    if lefthook is None:
        print("  ! lefthook not on PATH: LEFTHOOK_BIN left unset")
    fragment = render(fragment, {"CLAUDE_DIR": bash_path(CLAUDE_DIR), "LEFTHOOK_BIN": lefthook})

    merged = dict(live)
    changes: list[str] = []
    for key, value in fragment.items():
        if key == "env":
            env = dict(live.get("env") or {})
            for ek, ev in value.items():
                if env.get(ek) != ev:
                    changes.append(f"env.{ek}")  # name only, never the value
                env[ek] = ev
            merged["env"] = env
        else:
            if live.get(key) != value:
                changes.append(key)
            merged[key] = value
    for key in REMOVED_KEYS:
        if key in merged:
            del merged[key]
            changes.append(f"-{key}")

    if not changes:
        print("  = settings.json (unchanged)")
        return 0
    print(f"  ~ settings.json: {', '.join(changes)}")
    if dry_run:
        return 0
    if live_path.exists():
        print(f"    backup: {backup(live_path)}")
    write_atomic(live_path, json.dumps(merged, indent=2, ensure_ascii=False) + "\n")
    return 0


def cmd_mcp(dry_run: bool) -> int:
    pins = json.loads((USER / "mcp-servers.json").read_text(encoding="utf-8"))
    config = json.loads(CLAUDE_JSON.read_text(encoding="utf-8")) if CLAUDE_JSON.exists() else {}
    servers = config.get("mcpServers") or {}
    claude = shutil.which("claude")
    status = 0
    backed_up: Path | None = None
    # Inside a Claude Code session, `claude mcp add-json -` refuses stdin on
    # purpose: its permission prompt could not show the server. Passing the
    # JSON in argv instead would dodge that check (and expose the secrets),
    # so skip here and let Morgan run this step from his own terminal.
    in_session = os.environ.get("CLAUDECODE") == "1"
    for name, pin in pins.items():
        current = servers.get(name)
        if current is None:
            print(f"  ! mcp {name}: not configured at user scope; add it by hand (it needs its secrets)")
            continue
        desired = {**current, **pin}
        if desired == current:
            print(f"  = mcp {name} (unchanged)")
            continue
        print(f"  ~ mcp {name}: {' '.join([pin.get('command', current.get('command', ''))] + pin.get('args', []))}")
        if dry_run:
            continue
        if in_session:
            print("    ! inside a Claude Code session: not changed. From your own terminal, run:")
            print(f"        python3 {Path(__file__).resolve().as_posix()} mcp")
            status = 1
            continue
        if claude is None:
            print("    ! `claude` CLI not on PATH; skipped")
            status = 1
            continue
        if backed_up is None:
            backed_up = backup(CLAUDE_JSON)
            print(f"    backup: {backed_up}")

        def add(entry: dict) -> int:
            # Stdin, never argv: the entry may hold secrets. Output is
            # captured and never shown, for the same reason.
            return subprocess.run(
                [claude, "mcp", "add-json", "-s", "user", name, "-"],
                input=json.dumps(entry),
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            ).returncode

        removed = subprocess.run(
            [claude, "mcp", "remove", "-s", "user", name], capture_output=True, check=False
        ).returncode
        if removed != 0:
            print(f"    ! remove failed (exit {removed}); {name} left as it was")
            status = 1
            continue
        rc = add(desired)
        if rc != 0:
            restored = add(current)
            if restored == 0:
                print(f"    ! add-json failed (exit {rc}); the previous {name} entry was restored")
            else:
                print(f"    ! add-json failed (exit {rc}) and restoring failed; recover {name} from {backed_up}")
            status = 1
    return status


def cmd_retire(dry_run: bool) -> int:
    for line in (USER / "retired.txt").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        target = CLAUDE_DIR / line
        if target.exists():
            print(f"  - {line}" + (" (would remove)" if dry_run else ""))
            if not dry_run:
                target.unlink()
    return 0


TASK_NAME = "Prune Cargo targets"
# Part of the task's description, so a change here re-registers the task.
TASK_WHEN = "Sundays at 04:00, or at the next chance if the PC was off"

# Values arrive as TASK_* variables, so no path is ever quoted into PowerShell.
# Prints "same" if the task already matches; registers it only if TASK_WRITE=1.
TASK_SCRIPT = """
$ErrorActionPreference = 'Stop'
$old = Get-ScheduledTask -TaskName $env:TASK_NAME -TaskPath '\\' -ErrorAction SilentlyContinue
if ($old -and $old.Description -eq $env:TASK_DESC -and $old.Actions[0].Execute -eq $env:TASK_EXE `
    -and $old.Actions[0].Arguments -eq $env:TASK_ARGS) { 'same'; exit 0 }
if ($env:TASK_WRITE -ne '1') { 'different'; exit 0 }
$action = New-ScheduledTaskAction -Execute $env:TASK_EXE -Argument $env:TASK_ARGS
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Sunday -At '04:00'
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 2)
Register-ScheduledTask -TaskName $env:TASK_NAME -TaskPath '\\' -Description $env:TASK_DESC `
    -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
'registered'
"""


def cmd_schedule(dry_run: bool) -> int:
    if sys.platform != "win32":
        print("  = not Windows: skipped")
        return 0
    if os.environ.get("CLAUDE_CONFIG_DIR"):
        print("  = CLAUDE_CONFIG_DIR is set: skipped")
        return 0
    # pythonw runs without a console window.
    exe = Path(sys.executable).with_name("pythonw.exe")
    if not exe.is_file():
        print(f"  ! {exe} not found; task not registered")
        return 1
    script = str(REPO / "tools" / "prune_cargo_targets.py").replace("/", "\\")
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", TASK_SCRIPT],
        env={
            **os.environ,
            "TASK_NAME": TASK_NAME,
            "TASK_DESC": f"Clears oversized Cargo dev builds under ~/dev. {TASK_WHEN}. From new-project-scaffold.",
            "TASK_EXE": str(exe).replace("/", "\\"),
            "TASK_ARGS": f'"{script}"',
            "TASK_WRITE": "0" if dry_run else "1",
        },
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    result = proc.stdout.strip()
    if proc.returncode != 0 or result not in ("same", "different", "registered"):
        print(f"  ! task not registered: {' '.join(proc.stderr.split())[:300]}")
        return 1
    if result == "same":
        print(f"  = task '{TASK_NAME}' (unchanged)")
    else:
        print(f"  {'~' if dry_run else '+'} task '{TASK_NAME}': {TASK_WHEN}" + (" (would register)" if dry_run else ""))
    return 0


def main() -> int:
    args = sys.argv[1:]
    dry_run = "--dry-run" in args
    args = [a for a in args if a != "--dry-run"]
    commands = {"settings": cmd_settings, "mcp": cmd_mcp, "retire": cmd_retire, "schedule": cmd_schedule}
    if len(args) != 1 or args[0] not in commands:
        print(__doc__)
        return 2
    return commands[args[0]](dry_run)


if __name__ == "__main__":
    sys.exit(main())
