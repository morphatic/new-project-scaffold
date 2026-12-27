#!/usr/bin/env bash
#
# install.sh — sync the user-level pieces of this repo into ~/.claude/.
#
# The versioned sources in user/ are the single source of truth for the
# user-level Claude Code environment. Edit them HERE, then run this script —
# never hand-edit the live copies in ~/.claude/.
#
# What it does:
#   - Copies user/hooks/*     -> ~/.claude/hooks/
#   - Copies user/commands/*  -> ~/.claude/commands/
#   - Copies user/agents/*    -> ~/.claude/agents/
#   - Copies user/CLAUDE.md   -> ~/.claude/CLAUDE.md (old copy backed up)
#   - Merges user/settings.json into ~/.claude/settings.json: the keys it
#     names are owned here and replaced; everything else Claude Code wrote
#     (plugins, status line, UI choices) is kept. Backed up before writing.
#   - Deletes retired files listed in user/retired.txt.
#   - Registers the weekly Cargo cleanup (tools/prune_cargo_targets.py) as a
#     Windows scheduled task. Skipped on other systems.
#   - Pins the user-scope MCP servers listed in user/mcp-servers.json,
#     keeping each server's stored env/headers. Claude Code refuses this
#     step inside one of its own sessions (by design), so when an agent
#     runs install.sh it is skipped with the command to run yourself.
#
# Restart Claude Code (or start a new thread) afterwards: settings, hooks and
# agents are read at session start.
#
# Usage:  bash install.sh [--dry-run]

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
CLAUDE_DIR="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
DRY_RUN=0
DRY_FLAG=()

for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=1; DRY_FLAG=(--dry-run) ;;
    -h|--help)
      sed -n '2,/^$/p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *) echo "install.sh: unknown arg: $arg" >&2; exit 2 ;;
  esac
done

PYTHON="$(command -v python3 || command -v python || true)"
if [[ -z "$PYTHON" ]]; then
  echo "install.sh: python3 is required" >&2
  exit 1
fi

copy_file() {
  local f="$1" dest="$2"
  local base
  base="$(basename "$dest")"
  if [[ -f "$dest" ]] && cmp -s "$f" "$dest"; then
    echo "  = $base (unchanged)"
    return
  fi
  if [[ $DRY_RUN -eq 1 ]]; then
    echo "  ~ $base (would copy)"
  else
    cp "$f" "$dest"
    echo "  + $base"
  fi
}

sync_dir() {
  local src="$1" dest="$2"
  [[ $DRY_RUN -eq 1 ]] || mkdir -p "$dest"
  local f
  for f in "$src"/*; do
    [[ -f "$f" ]] || continue
    copy_file "$f" "$dest/$(basename "$f")"
  done
}

echo "Syncing hooks -> $CLAUDE_DIR/hooks/"
sync_dir "$SCRIPT_DIR/user/hooks" "$CLAUDE_DIR/hooks"

echo "Syncing commands -> $CLAUDE_DIR/commands/"
sync_dir "$SCRIPT_DIR/user/commands" "$CLAUDE_DIR/commands"

echo "Syncing agents -> $CLAUDE_DIR/agents/"
sync_dir "$SCRIPT_DIR/user/agents" "$CLAUDE_DIR/agents"

echo "Syncing CLAUDE.md -> $CLAUDE_DIR/CLAUDE.md"
if [[ $DRY_RUN -eq 0 && -f "$CLAUDE_DIR/CLAUDE.md" ]] \
  && ! cmp -s "$SCRIPT_DIR/user/CLAUDE.md" "$CLAUDE_DIR/CLAUDE.md"; then
  cp "$CLAUDE_DIR/CLAUDE.md" "$CLAUDE_DIR/CLAUDE.md.bak-install-$(date +%Y%m%d-%H%M%S)"
fi
copy_file "$SCRIPT_DIR/user/CLAUDE.md" "$CLAUDE_DIR/CLAUDE.md"

# ${arr[@]+...}: expands to nothing for an empty array under `set -u`, even
# on bash < 4.4 (macOS /bin/bash).
echo "Merging settings -> $CLAUDE_DIR/settings.json"
"$PYTHON" "$SCRIPT_DIR/tools/install_user_env.py" settings ${DRY_FLAG[@]+"${DRY_FLAG[@]}"}

echo "Removing retired files"
"$PYTHON" "$SCRIPT_DIR/tools/install_user_env.py" retire ${DRY_FLAG[@]+"${DRY_FLAG[@]}"}

# Not fatal: the rest of the install doesn't depend on it.
echo "Scheduling the weekly Cargo cleanup"
TASK_STATUS=0
"$PYTHON" "$SCRIPT_DIR/tools/install_user_env.py" schedule ${DRY_FLAG[@]+"${DRY_FLAG[@]}"} || TASK_STATUS=$?

# Last, and not fatal: a skipped or failed MCP pin must not stop the rest.
echo "Pinning MCP servers (via 'claude mcp')"
MCP_STATUS=0
"$PYTHON" "$SCRIPT_DIR/tools/install_user_env.py" mcp ${DRY_FLAG[@]+"${DRY_FLAG[@]}"} || MCP_STATUS=$?

echo ""
if [[ $DRY_RUN -eq 1 ]]; then
  echo "Dry run: nothing was changed."
else
  echo "Done. Start a new Claude Code thread to pick up settings, hooks and agents."
fi
if [[ $MCP_STATUS -ne 0 ]]; then
  echo "Note: the MCP step did not complete (see above)."
fi
if [[ $TASK_STATUS -ne 0 ]]; then
  echo "Note: the weekly Cargo cleanup was not scheduled (see above)."
fi
exit $(( MCP_STATUS > TASK_STATUS ? MCP_STATUS : TASK_STATUS ))
