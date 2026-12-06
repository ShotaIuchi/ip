"""Checks on the rules plugin's hook script (plugins/rules/hooks/inject.py).

The script runs as a subprocess for each hook event, with stdin JSON shaped like Claude Code's hook input.
Its state (the scout mode flag files) goes to a throwaway XDG_STATE_HOME, so the user's real state is not touched.
The tests confirm which events carry the rules, the subagent line and the scout mode text, and that the main
agent gets the scout mode once per activation while every subagent gets it.
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "plugins" / "rules"
SCRIPT = PLUGIN / "hooks" / "inject.py"
RULES = [path.read_text(encoding="utf-8").strip() for path in sorted((PLUGIN / "rules").glob("*.md"))]
SCOUT = (PLUGIN / "modes" / "scout.md").read_text(encoding="utf-8").strip()
SESSION_ID = "test-session"


def constant(name: str) -> str:
    """A module-level string constant of inject.py, read without running the script."""
    for node in ast.parse(SCRIPT.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError(f"inject.py has no {name}")


PREAMBLE = constant("PREAMBLE")
SUBAGENT_PREAMBLE = constant("SUBAGENT_PREAMBLE")

# The fields each event sends besides the common ones (code.claude.com/docs/en/hooks)
EVENT_FIELDS = {
    "SessionStart": {"source": "startup"},
    "UserPromptSubmit": {"permission_mode": "default", "prompt": "テストの依頼"},
    "SubagentStart": {"agent_id": "agent-test", "agent_type": "Explore"},
}


class RulesInjectTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Path(temp.name) / "state"
        # HOME too, so the script's fallback path would also land in the temp dir
        self.env = {**os.environ, "XDG_STATE_HOME": str(self.state), "HOME": temp.name}

    def run_hook(self, event: str) -> str | None:
        """additionalContext the hook adds for `event`, or None when it prints nothing."""
        hook_input = {
            "session_id": SESSION_ID,
            "transcript_path": "/tmp/transcript.jsonl",
            "cwd": str(ROOT),
            "hook_event_name": event,
            **EVENT_FIELDS[event],
        }
        result = subprocess.run(
            [sys.executable, str(SCRIPT), event], input=json.dumps(hook_input), env=self.env,
            capture_output=True, text=True, check=True,
        )
        if not result.stdout.strip():
            return None
        output = json.loads(result.stdout)["hookSpecificOutput"]
        self.assertEqual(output["hookEventName"], event)
        return output["additionalContext"]

    def turn_scout_on(self):
        # The same flag file `/rules:scout on` creates: an empty file named after the session id
        flag_dir = self.state / "ip-rules" / "scout"
        flag_dir.mkdir(parents=True)
        (flag_dir / SESSION_ID).touch()

    def assert_has_rules(self, text: str):
        self.assertTrue(text.startswith(PREAMBLE))
        for rule in RULES:
            with self.subTest(rule=rule.splitlines()[0]):
                self.assertIn(rule, text)

    def test_subagent_start_adds_the_subagent_line_and_the_rules(self):
        text = self.run_hook("SubagentStart")
        self.assertIn(SUBAGENT_PREAMBLE, text)
        self.assert_has_rules(text)
        self.assertNotIn(SCOUT, text)

    def test_session_start_adds_the_rules_without_the_subagent_line(self):
        text = self.run_hook("SessionStart")
        self.assert_has_rules(text)
        self.assertNotIn(SUBAGENT_PREAMBLE, text)
        self.assertNotIn(SCOUT, text)

    def test_user_prompt_submit_adds_nothing_while_scout_mode_is_off(self):
        self.assertIsNone(self.run_hook("UserPromptSubmit"))
        self.assertIsNone(self.run_hook("UserPromptSubmit"))

    def test_scout_mode_reaches_the_main_agent_once(self):
        self.turn_scout_on()
        first = self.run_hook("UserPromptSubmit")
        self.assertIn(SCOUT, first)
        self.assertNotIn(RULES[0], first)  # the rules came with SessionStart
        self.assertIsNone(self.run_hook("UserPromptSubmit"))

    def test_session_start_sends_scout_mode_again(self):  # after a resume, /clear or compaction
        self.turn_scout_on()
        self.assertIn(SCOUT, self.run_hook("UserPromptSubmit"))
        text = self.run_hook("SessionStart")
        self.assertIn(SCOUT, text)
        self.assert_has_rules(text)
        self.assertIsNone(self.run_hook("UserPromptSubmit"))

    def test_subagent_start_adds_scout_mode_every_time(self):
        self.turn_scout_on()
        self.assertIn(SCOUT, self.run_hook("SubagentStart"))
        # A subagent's copy does not reach the main agent, so its first prompt still gets the mode
        self.assertIn(SCOUT, self.run_hook("UserPromptSubmit"))
        for _ in range(2):
            text = self.run_hook("SubagentStart")
            self.assertIn(SCOUT, text)
            self.assertIn(SUBAGENT_PREAMBLE, text)


if __name__ == "__main__":
    unittest.main()
