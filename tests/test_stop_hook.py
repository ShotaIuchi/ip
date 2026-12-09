"""Checks on the repository's Stop hook (.claude/settings.json and .claude/hooks/stop_tests.py).

The hook runs this repository's own tests, so these tests run it in a throwaway checkout that holds a copy of the script
and one small test of its own (running it here would start this suite again from inside itself). The small test counts
its runs in a file outside the checkout. They confirm that the tests run only when the working tree changed, that a
failure keeps Claude working (exit code 2, the failing test named) once per state of the tree, that stopping again with
nothing changed tells the person and lets the turn end, and that a directory outside such a checkout is left alone.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # also when run as tests.test_stop_hook
from git_env import isolated_git_env  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / ".claude" / "hooks" / "stop_tests.py"
SETTINGS = ROOT / ".claude" / "settings.json"

SAMPLE = """import os
import unittest


class SampleTest(unittest.TestCase):
    def test_sample(self):
        with open(os.environ["SAMPLE_RUNS"], "a", encoding="utf-8") as runs:
            runs.write("run\\n")
        self.assertEqual(1, {value})
"""


class SettingsTest(unittest.TestCase):
    def test_stop_runs_the_script(self):
        stop = json.loads(SETTINGS.read_text(encoding="utf-8"))["hooks"]["Stop"]
        self.assertEqual(len(stop), 1)
        [hook] = stop[0]["hooks"]
        self.assertEqual(hook["type"], "command")
        self.assertEqual(hook["command"], 'python3 "$CLAUDE_PROJECT_DIR/.claude/hooks/stop_tests.py"')
        # the script stops a hanging run itself and reports it; the hook's own timeout would drop the output silently
        limit = next(line for line in SCRIPT.read_text(encoding="utf-8").splitlines() if line.startswith("TIME_LIMIT = "))
        self.assertLess(int(limit.split("=")[1].split("#")[0]), hook["timeout"])


class StopHookTest(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.repo = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        self.addCleanup(self.repo.cleanup)
        self.root = Path(self.repo.name)
        self.runs = Path(self.home.name) / "runs.txt"
        self.env = dict(isolated_git_env(self.home.name), SAMPLE_RUNS=str(self.runs))
        subprocess.run(["git", "init", "-q", str(self.root)], env=self.env, check=True)
        (self.root / ".claude" / "hooks").mkdir(parents=True)
        (self.root / ".claude" / "hooks" / "stop_tests.py").write_bytes(SCRIPT.read_bytes())
        (self.root / "tests").mkdir()
        self.write_sample(1)

    def write_sample(self, value: int) -> None:
        (self.root / "tests" / "test_sample.py").write_text(SAMPLE.format(value=value), encoding="utf-8")

    def stop(self, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
        """The hook as Claude Code runs it: in the session's directory, with the Stop input on stdin."""
        return subprocess.run([sys.executable, str(self.root / ".claude" / "hooks" / "stop_tests.py")], cwd=cwd or self.root,
                              input=json.dumps({"hook_event_name": "Stop", "stop_hook_active": False}),
                              env=self.env, capture_output=True, text=True, timeout=120)

    def run_count(self) -> int:
        return len(self.runs.read_text(encoding="utf-8").splitlines()) if self.runs.exists() else 0

    def test_passing_tests_run_once_per_state(self):
        first = self.stop()
        self.assertEqual((first.returncode, first.stdout, first.stderr), (0, "", ""))
        self.assertEqual(self.run_count(), 1)
        again = self.stop()
        self.assertEqual((again.returncode, again.stdout, again.stderr), (0, "", ""))
        self.assertEqual(self.run_count(), 1, "nothing changed, so the tests are not run again")
        (self.root / "notes.md").write_text("new untracked file\n", encoding="utf-8")
        self.assertEqual(self.stop().returncode, 0)
        self.assertEqual(self.run_count(), 2, "an untracked file changes the working tree")

    def test_failure_keeps_claude_working_once_per_state(self):
        self.write_sample(2)
        failed = self.stop()
        self.assertEqual(failed.returncode, 2)
        self.assertIn("FAIL: test_sample", failed.stderr)
        self.assertIn("PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests", failed.stderr)
        self.assertIn("その理由と失敗しているテストをユーザーに伝えて終える", failed.stderr)
        self.assertEqual(self.run_count(), 1)

        unchanged = self.stop()
        self.assertEqual(unchanged.returncode, 0, "the same failure is not reported twice, so it never loops")
        self.assertIn("テストは失敗したままです", json.loads(unchanged.stdout)["systemMessage"])
        self.assertEqual(self.run_count(), 1)

        self.write_sample(1)
        fixed = self.stop()
        self.assertEqual((fixed.returncode, fixed.stdout, fixed.stderr), (0, "", ""))
        self.assertEqual(self.run_count(), 2)

    def test_state_stays_out_of_the_tree(self):
        self.stop()
        listed = subprocess.run(["git", "-C", str(self.root), "status", "--porcelain", "--untracked-files=all"],
                                env=self.env, capture_output=True, text=True, check=True).stdout
        self.assertNotIn("claude-stop-tests", listed)
        self.assertTrue((self.root / ".git" / "claude-stop-tests.json").is_file())

    def test_other_directories_are_left_alone(self):
        with tempfile.TemporaryDirectory() as elsewhere:
            outside = self.stop(Path(elsewhere))
            self.assertEqual((outside.returncode, outside.stdout, outside.stderr), (0, "", ""))
            other = Path(elsewhere) / "other"
            subprocess.run(["git", "init", "-q", str(other)], env=self.env, check=True)
            (other / "tests").mkdir()
            in_other = self.stop(other)
            self.assertEqual((in_other.returncode, in_other.stdout, in_other.stderr), (0, "", ""))
        self.assertEqual(self.run_count(), 0)


if __name__ == "__main__":
    unittest.main()
