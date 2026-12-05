#!/usr/bin/env python3
"""Inject the plugin's rules as additionalContext for SessionStart / SubagentStart / UserPromptSubmit hooks.

- SessionStart / SubagentStart: rules/*.md, plus modes/scout.md while scout mode is on. The rules are
  written for the main agent talking to the user, so at SubagentStart the preamble adds a line: follow the
  caller's reply format, and put what the rules would ask the user into the reply to the caller.
- UserPromptSubmit: modes/scout.md only, once after scout mode is turned on. The main agent got its
  SessionStart context before the mode may have been turned on, so this is what reaches it. Injected text
  stays in the transcript, so later prompts need no copy; SessionStart sends the mode again after a
  resume, /clear or compaction.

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

PREAMBLE = "以下は、ユーザーが常に守ってほしいルールです（rules プラグイン）。"
SUBAGENT_PREAMBLE = (
    "サブエージェントとして動いているときは、返答の形は呼び出し元の指定に従う。"
    "ユーザーへの質問は呼び出し元に任せ、ルールがユーザーに聞くとしているところでは、ユーザーに聞かずに、"
    "案や一覧を呼び出し元への返答に入れる（返答の形が決まっていれば、その形の中に入れる）。"
)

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


def scout_sent():
    # The flag file holds "sent" once the main agent has the mode in its context
    try:
        return (flag_dir / session_id).read_text(encoding="utf-8") == "sent"
    except (OSError, ValueError):
        return False


def mark_scout_sent():
    try:
        (flag_dir / session_id).write_text("sent", encoding="utf-8")
    except OSError:
        pass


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
if scout_on() and not (event == "UserPromptSubmit" and scout_sent()):
    parts.append((root / "modes" / "scout.md").read_text(encoding="utf-8").strip())
    if event != "SubagentStart":  # a subagent's copy does not reach the main agent
        mark_scout_sent()

if parts:
    preamble = PREAMBLE + ("\n" + SUBAGENT_PREAMBLE if event == "SubagentStart" else "")
    text = preamble + "\n\n" + "\n\n---\n\n".join(parts)
    print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}, ensure_ascii=False))
