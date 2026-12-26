#!/usr/bin/env python3
"""
openbrain-sweep.py — Claude Code UserPromptSubmit hook.

Replaces a PreCompact hook that never worked: PreCompact has no
`additionalContext` channel, so it could not deliver anything to the
assistant. UserPromptSubmit can, and it fires while context is still
intact.

Since standards v1 (morphatic/new-project-scaffold#9, #11) the primary
sweep point is the task boundary: `/handoff` writes the handoff note, runs
the Open Brain sweep and hands over to a fresh thread. Compaction is only
the fallback. This hook covers the two cases where that ritual is skipped:

  1. The submitted prompt is `/compact` — a manual compaction is about
     to discard context, so sweep now. Deterministic.
  2. Context has grown past OPENBRAIN_SWEEP_THRESHOLD tokens — a thread
     this long has almost certainly crossed a task boundary without a
     handoff, and an auto compaction is plausible. Sweeps and nudges
     toward `/handoff`. Damped: re-fires only after another
     OPENBRAIN_SWEEP_STEP tokens of growth, tracked per session.

The threshold no longer assumes a pinned 1M window (the old default was 50%
of it). Claude Code now picks a per-model auto-compaction window, so the
threshold is a fixed "this thread is long" marker rather than a fraction.

Context fill is read from the last assistant message's `usage` in the
transcript (input + cache_read + cache_creation), which already accounts
for prior compactions. Only the tail of the transcript is read — these
files reach hundreds of MB and this hook blocks the prompt.

Never blocks: any failure exits 0 silently.

Log: ~/.claude/hooks/openbrain-sweep.log (decisions only, so it stays small).
"""

from __future__ import annotations

import json
import os
import sys

HOOKS_DIR = os.path.expanduser("~/.claude/hooks")
LOG_PATH = os.path.join(HOOKS_DIR, "openbrain-sweep.log")
STATE_PATH = os.path.join(HOOKS_DIR, "openbrain-sweep-state.json")

# Fire once context passes this many tokens, then again every STEP tokens.
THRESHOLD = int(os.environ.get("OPENBRAIN_SWEEP_THRESHOLD", "300000"))
STEP = int(os.environ.get("OPENBRAIN_SWEEP_STEP", "150000"))

# How much of the transcript tail to scan for the latest usage record.
TAIL_BYTES = 2_000_000

COMPACT_REMINDER = (
    "OPEN BRAIN SWEEP (per ~/.claude/CLAUDE.md): context is at risk of being "
    "compacted away. Sweep the conversation for items not yet captured to Open "
    "Brain — (1) Claude Code working agreements with Morgan, (2) cross-project "
    "decisions or resources, (3) future project ideas — and capture each with "
    "mcp__open-brain__capture_thought before continuing. If a compaction is "
    "already underway, also preserve them in the summary under a heading "
    "'Open Brain candidates'. If there are none, state that explicitly and "
    "move on."
)

LONG_THREAD_REMINDER = (
    COMPACT_REMINDER
    + " This thread is long enough that it has probably crossed a task "
    "boundary. Once the current step is done, suggest that Morgan run "
    "/handoff (handoff note + sweep) and continue in a fresh thread."
)


def log(msg: str) -> None:
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(msg + "\n")
    except OSError:
        pass


def context_tokens(transcript_path: str) -> int | None:
    """Sum the last assistant message's usage fields. None if unreadable."""
    try:
        size = os.path.getsize(transcript_path)
        with open(transcript_path, "rb") as f:
            if size > TAIL_BYTES:
                f.seek(size - TAIL_BYTES)
                f.readline()  # discard the partial line
            chunk = f.read()
    except OSError as e:
        log(f"transcript unreadable: {e}")
        return None

    latest = None
    for raw in chunk.split(b"\n"):
        if not raw.strip():
            continue
        try:
            obj = json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError:
            continue
        if obj.get("type") != "assistant":
            continue
        usage = (obj.get("message") or {}).get("usage")
        if isinstance(usage, dict):
            latest = usage

    if latest is None:
        return None
    return (
        int(latest.get("input_tokens") or 0)
        + int(latest.get("cache_read_input_tokens") or 0)
        + int(latest.get("cache_creation_input_tokens") or 0)
    )


def read_state() -> dict:
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_state(state: dict) -> None:
    try:
        with open(STATE_PATH, "w", encoding="utf-8") as f:
            json.dump(state, f)
    except OSError:
        pass


def emit(reason: str, reminder: str) -> None:
    log(f"fired ({reason})")
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "UserPromptSubmit",
                    "additionalContext": reminder,
                }
            }
        )
    )
    sys.exit(0)


def main() -> None:
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        sys.exit(0)

    prompt = (payload.get("prompt") or "").strip()
    session_id = payload.get("session_id") or "unknown"

    # Trigger 1 — manual compaction.
    if prompt.split(" ")[0].lower() in ("/compact", "compact"):
        log(f"session={session_id} saw manual compact prompt")
        emit("manual /compact", COMPACT_REMINDER)

    # Trigger 2 — context approaching an auto compaction.
    transcript_path = payload.get("transcript_path")
    if not transcript_path or not os.path.exists(transcript_path):
        sys.exit(0)

    used = context_tokens(transcript_path)
    if used is None or used < THRESHOLD:
        sys.exit(0)

    state = read_state()
    last = state.get(session_id)
    if isinstance(last, int) and used < last + STEP:
        sys.exit(0)

    state[session_id] = used
    # Keep the state file from growing without bound across sessions.
    if len(state) > 50:
        state = dict(list(state.items())[-50:])
    write_state(state)
    emit(f"context {used} tokens >= {THRESHOLD}", LONG_THREAD_REMINDER)


if __name__ == "__main__":
    main()
