#!/usr/bin/env python3
"""
install_user_env.py — the JSON-merging half of install.sh.

    python3 tools/install_user_env.py settings [--dry-run]
    python3 tools/install_user_env.py mcp      [--dry-run]
    python3 tools/install_user_env.py retire   [--dry-run]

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

retire
    Deletes the ~/.claude files listed in user/retired.txt.

Never prints a value from env, headers or any other field it does not own.
"""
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
CLAUDE_JSON = Path.home() / ".claude.json"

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
        return [render(v, subs) for v in obj]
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
    live_path.write_text(json.dumps(merged, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


def cmd_mcp(dry_run: bool) -> int:
    pins = json.loads((USER / "mcp-servers.json").read_text(encoding="utf-8"))
    config = json.loads(CLAUDE_JSON.read_text(encoding="utf-8")) if CLAUDE_JSON.exists() else {}
    servers = config.get("mcpServers") or {}
    claude = shutil.which("claude")
    status = 0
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
        if claude is None:
            print("    ! `claude` CLI not on PATH; skipped")
            status = 1
            continue
        subprocess.run([claude, "mcp", "remove", "-s", "user", name], capture_output=True, check=False)
        proc = subprocess.run(
            [claude, "mcp", "add-json", "-s", "user", name, "-"],
            input=json.dumps(desired),
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            # The JSON may hold secrets, so report only the exit status.
            print(f"    ! add-json failed (exit {proc.returncode}); re-add {name} by hand")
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


def main() -> int:
    args = sys.argv[1:]
    dry_run = "--dry-run" in args
    args = [a for a in args if a != "--dry-run"]
    commands = {"settings": cmd_settings, "mcp": cmd_mcp, "retire": cmd_retire}
    if len(args) != 1 or args[0] not in commands:
        print(__doc__)
        return 2
    return commands[args[0]](dry_run)


if __name__ == "__main__":
    sys.exit(main())
