#!/usr/bin/env python3
"""Inject the plugin's rules as additionalContext for SessionStart / SubagentStart / UserPromptSubmit hooks.

- SessionStart / SubagentStart: rules/*.md, plus modes/scout.md while scout mode is on.
- UserPromptSubmit: modes/scout.md only, while scout mode is on. The main agent got its
  SessionStart context before the mode may have been turned on, so this is what reaches it.

Scout mode is on for a session while a flag file named after the session id exists in
$XDG_STATE_HOME/ip-rules/scout (skills/scout creates and removes it). Subagent hooks receive the
parent's session id, so subagents follow the mode of the session that started them.
"""
import json
import os
import pathlib
import sys
import time

FLAG_MAX_AGE_SECONDS = 14 * 24 * 60 * 60

event = sys.argv[1] if len(sys.argv) > 1 else "SessionStart"
root = pathlib.Path(__file__).resolve().parent.parent

try:
    data = json.load(sys.stdin)
except (json.JSONDecodeError, ValueError):
    data = {}
session_id = str(data.get("session_id") or "")

state_home = os.environ.get("XDG_STATE_HOME") or str(pathlib.Path.home() / ".local" / "state")
flag_dir = pathlib.Path(state_home) / "ip-rules" / "scout"


def scout_on():
    # A session id is a single path component; anything else cannot name a flag file
    if not session_id or "/" in session_id or session_id in (".", ".."):
        return False
    return (flag_dir / session_id).is_file()


def remove_stale_flags():
    # Flags of sessions that ended without "/rules:scout off" would otherwise pile up
    if not flag_dir.is_dir():
        return
    now = time.time()
    for flag in flag_dir.iterdir():
        try:
            if flag.is_file() and now - flag.stat().st_mtime > FLAG_MAX_AGE_SECONDS:
                flag.unlink()
        except OSError:
            pass


parts = []
if event in ("SessionStart", "SubagentStart"):
    if event == "SessionStart":
        remove_stale_flags()
    parts = [p.read_text(encoding="utf-8").strip() for p in sorted((root / "rules").glob("*.md"))]
if scout_on():
    parts.append((root / "modes" / "scout.md").read_text(encoding="utf-8").strip())

if parts:
    text = "以下は、ユーザーが常に守ってほしいルールです（rules プラグイン）。\n\n" + "\n\n---\n\n".join(parts)
    print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}, ensure_ascii=False))
