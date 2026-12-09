"""Checks on the skill documents for the `--with` option (AC-1, AC-9).

SKILL.md files are instructions for an AI, so these tests cannot run the skills. They confirm
that the commands that start another AI carry the agreed permission options, `IP_PEER=1`, the
15-minute limit and the exit-code record,
and that nothing from the dropped `peer.py` / `--implementer` design is left in the repository.
They also confirm that Claude Code's `code-review` gets commit ranges for `branch` and `since <ref>`, never a branch name
(a detached HEAD has none), and that the range for `since <ref>` reaches the same commits as `git diff <ref>`.
"""

from __future__ import annotations

import json
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # also when run as tests.test_skills
from git_env import isolated_git_env  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
REVIEW = (ROOT / "plugins" / "review" / "skills" / "review" / "SKILL.md").read_text(encoding="utf-8")

# The commands exactly as the spec's "決めた方針" fixes them.
TIME_LIMIT = "perl -e 'alarm 900; exec @ARGV' --"
EXIT_CODE = "; echo \"exit=$?\" >> '<ログのファイル>'"
CODEX_COMMAND = (
    f"IP_PEER=1 {TIME_LIMIT} codex exec --sandbox read-only --ephemeral --skip-git-repo-check --ignore-user-config "
    "--ignore-rules --disable hooks -c web_search=\"disabled\" -C '<リポジトリ>' -o '<結果のファイル>' "
    "- < '<指示のファイル>' > /dev/null 2> '<ログのファイル>'" + EXIT_CODE
)
CLAUDE_COMMAND = (
    f"( cd '<リポジトリ>' && IP_PEER=1 {TIME_LIMIT} claude -p --permission-mode plan --setting-sources \"\" "
    "--strict-mcp-config --tools Bash,Read,Glob,Grep --disallowedTools WebFetch WebSearch "
    "--settings '<サンドボックスの設定>' ) < '<指示のファイル>' > '<結果のファイル>' 2> '<ログのファイル>'" + EXIT_CODE
)
SANDBOX_SETTINGS = {
    "sandbox": {
        "enabled": True,
        "failIfUnavailable": True,
        "allowUnsandboxedCommands": False,
        "autoAllowBashIfSandboxed": False,
        "network": {"strictAllowlist": True},
    }
}


def command_lines(text: str, program: str) -> list[str]:
    """Lines inside fenced code blocks that run `program` (after `( cd … &&`, variables and the time limit)."""
    lines = []
    for block in re.findall(r"```[^\n]*\n(.*?)```", text, re.S):
        for line in block.splitlines():
            try:
                words = shlex.split(line)
            except ValueError:
                continue
            if program in words[: words.index("--") + 2 if "--" in words else 3]:
                lines.append(line.strip())
    return lines


def run_words(line: str) -> list[str]:
    """Shell words of the command that starts the AI: inside `( cd … && … )` if any, before the redirections."""
    words = shlex.split(line.split("; echo ")[0])
    if words[0] == "(":
        words = words[words.index("&&") + 1:words.index(")")]
    return words


class ReviewCommandTest(unittest.TestCase):
    def test_codex_command_is_written_as_decided(self):
        self.assertEqual(command_lines(REVIEW, "codex"), [CODEX_COMMAND])

    def test_claude_command_is_written_as_decided(self):
        self.assertEqual(command_lines(REVIEW, "claude"), [CLAUDE_COMMAND])

    def test_permission_options_and_ip_peer_are_present(self):
        [codex_line] = command_lines(REVIEW, "codex")
        [claude_line] = command_lines(REVIEW, "claude")
        codex = run_words(codex_line)
        claude = run_words(claude_line)
        for words, program, required in (
            (codex, "codex", ["exec", "--sandbox", "read-only", "--ephemeral", "--ignore-user-config",
                              "--ignore-rules", "--disable", "hooks", "-c", "web_search=disabled"]),
            (claude, "claude", ["-p", "--permission-mode", "plan", "--setting-sources", "", "--strict-mcp-config",
                                "--tools", "Bash,Read,Glob,Grep", "--disallowedTools", "WebFetch", "WebSearch",
                                "--settings"]),
        ):
            # IP_PEER=1, then the 15-minute limit, then the AI itself.
            self.assertEqual(words[:6], ["IP_PEER=1", "perl", "-e", "alarm 900; exec @ARGV", "--", program])
            for word in required:
                with self.subTest(command=program, word=word):
                    self.assertIn(word, words)

    def test_claude_runs_in_the_repository_and_both_record_the_exit_code(self):
        [codex_line] = command_lines(REVIEW, "codex")
        [claude_line] = command_lines(REVIEW, "claude")
        # `cd` comes first inside a subshell, and the redirections sit outside it so a failed `cd` reaches the log.
        claude = shlex.split(claude_line.split("; echo ")[0])
        self.assertEqual(claude[:4], ["(", "cd", "<リポジトリ>", "&&"])
        self.assertEqual(claude[claude.index(")"):claude.index(")") + 7],
                         [")", "<", "<指示のファイル>", ">", "<結果のファイル>", "2>", "<ログのファイル>"])
        # Codex writes its result with -o, so its standard output is thrown away.
        codex = shlex.split(codex_line.split("; echo ")[0])
        self.assertEqual(codex[codex.index("-") + 1:codex.index("-") + 7],
                         ["<", "<指示のファイル>", ">", "/dev/null", "2>", "<ログのファイル>"])
        for line in (codex_line, claude_line):
            with self.subTest(line=line[:40]):
                self.assertEqual(shlex.split(line)[-4:], ["echo", "exit=$?", ">>", "<ログのファイル>"])

    def test_paths_are_single_quoted(self):
        for line in command_lines(REVIEW, "codex") + command_lines(REVIEW, "claude"):
            for placeholder in re.findall(r"<[^<>]+>", line):
                with self.subTest(placeholder=placeholder):
                    self.assertNotRegex(line, rf"(?<!')({re.escape(placeholder)})|({re.escape(placeholder)})(?!')")

    def test_sandbox_settings_close_the_network(self):
        found = [json.loads(m) for m in re.findall(r'^\s*(\{"sandbox".*\})\s*$', REVIEW, re.M)]
        self.assertEqual(found, [SANDBOX_SETTINGS])
        self.assertNotIn("'", json.dumps(SANDBOX_SETTINGS))  # fits inside the single quotes as is

    def test_commands_are_used_as_written(self):
        self.assertIn("`<…>` の部分だけを置き換えて、そのまま使う", REVIEW)


class CodeReviewTargetTest(unittest.TestCase):
    """What review hands Claude Code's `code-review` (docs: code.claude.com/docs/en/code-review-local.md — a target is a pull
    request number, a branch name, a file path or a Git revision range)."""

    def rows(self) -> dict[str, str]:
        standard = REVIEW.split("**Claude Code: `code-review` スキル**", 1)[1].split("\n\n", 2)[1]
        return {cells[0]: cells[1] for cells in (row.strip("| ").split(" | ") for row in standard.splitlines()[2:])}

    def test_ranges_not_branch_names(self):
        rows = self.rows()
        self.assertIn("`<BASE>..<HEAD>`", rows["`branch BASE..HEAD`"])
        self.assertIn("`<ref の sha>..HEAD`（sha は `git rev-parse --verify '<ref>^{commit}'` の出力）", rows["`since <ref>`"])
        for target, given in rows.items():
            with self.subTest(target=target):
                self.assertNotIn("そのブランチ", given, "a detached HEAD has no branch to name")
        self.assertIn("渡せる対象（指定なし・PR・ブランチ・パス・コミットの範囲）", REVIEW)

    def test_since_range_on_a_detached_head(self):
        """The two commands of the `since <ref>` row, run on a detached HEAD: the sha resolves, and the range's diff plus the
        uncommitted changes is `git diff <ref>`."""
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as repo:
            env = isolated_git_env(home)

            def git(*args: str) -> str:
                return subprocess.run(["git", "-C", repo, *args], env=env, capture_output=True, text=True, check=True).stdout

            git("init", "-q", "-b", "main")
            Path(repo, "a.txt").write_text("1\n", encoding="utf-8")
            git("add", "a.txt")
            git("commit", "-q", "-m", "base")
            git("tag", "base")
            Path(repo, "a.txt").write_text("1\n2\n", encoding="utf-8")
            git("commit", "-q", "-am", "work")
            git("switch", "-q", "--detach", "HEAD")
            Path(repo, "a.txt").write_text("1\n2\n3\n", encoding="utf-8")
            self.assertEqual(git("branch", "--show-current"), "")
            sha = git("rev-parse", "--verify", "base^{commit}").strip()
            self.assertNotEqual(sha, git("rev-parse", "HEAD").strip())
            committed = git("diff", f"{sha}..HEAD")
            self.assertIn("+2", committed)
            self.assertNotIn("+3", committed)
            self.assertIn("+3", git("diff"))
            self.assertEqual(git("diff", "base"), git("diff", sha))


def repository_files() -> list[str]:
    """The repository's files, relative to ROOT.

    In a git checkout of ROOT: the tracked and the untracked files, without the ignored ones, listed by a git that reads
    none of the person's or the system's git settings and no GIT_* variable (a global excludes file there would hide
    files from the check). Without git metadata for ROOT (an unpacked archive, or no git installed): every file under
    ROOT except `.git` and `__pycache__`, since an archive holds only the repository's own files.
    """
    with tempfile.TemporaryDirectory() as home:
        env = isolated_git_env(home)
        try:
            top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=ROOT, env=env, capture_output=True, text=True)
        except FileNotFoundError:
            top = None
        if top is not None and top.returncode == 0 and Path(top.stdout.strip()).resolve() == ROOT:
            listed = subprocess.run(
                ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                cwd=ROOT, env=env, capture_output=True, text=True, check=True,
            ).stdout.split("\0")
            return [name for name in listed if name]
    return sorted(path.relative_to(ROOT).as_posix() for path in ROOT.rglob("*")
                  if path.is_file() and not {".git", "__pycache__"} & set(path.relative_to(ROOT).parts))


class LeftoverTest(unittest.TestCase):
    def test_no_peer_script_or_implementer_remains(self):  # AC-9
        this_file = Path(__file__).resolve().relative_to(ROOT).as_posix()
        for name in repository_files():
            path = ROOT / name
            if not name or name == this_file or name.startswith("docs/specs/") or not path.is_file():
                continue
            with self.subTest(path=name):
                self.assertNotIn("peer.py", Path(name).name)
                text = path.read_text(encoding="utf-8", errors="replace")
                self.assertNotIn("peer.py", text)
                self.assertNotIn("--implementer", text)


if __name__ == "__main__":
    unittest.main()
