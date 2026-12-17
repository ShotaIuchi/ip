"""Checks on the skill documents for the `--with` option (AC-1, AC-9).

SKILL.md files are instructions for an AI, so these tests cannot run the skills. They confirm
that the commands that start another AI carry the agreed permission options, `IP_PEER` set to 1 and the
15-minute limit (both by perl, which also changes to the repository for Claude) and the exit-code record,
and that nothing from the dropped `peer.py` / `--implementer` design is left in the repository.
They also confirm that Claude Code's `code-review` gets commit ranges for `branch` and `since <ref>`, never a branch name
(a detached HEAD has none), that the range for `since <ref>` reaches the same commits as `git diff <ref>`, that an empty
target hands over the diff Step 1 chose, and that only findings on this skill's own diff are taken from a standard reviewer
(what it is handed can be wider: `code-review` with no target also reads the commits ahead of the upstream).
And that a caller's names to take out and time limit's form reach every reviewer that may run the repository's code, while a
reviewer that cannot be told them gets no review to do, and a time-out is a line of the report, never a finding.
"""

from __future__ import annotations

import json
import os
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

# The commands exactly as the spec's "決めた方針" fixes them. perl sets IP_PEER, then the 15-minute limit, and for Claude first
# changes to the repository (`chdir`): an unattended run under permission rules refuses `IP_PEER=1 perl …`, a subshell and `cd`
# before a redirection to a file (found with Claude Code 2.1.349), and a failed change still reaches the log.
PEER = "$ENV{IP_PEER}=1; alarm 900; exec @ARGV"
IN_REPOSITORY = "chdir shift or die \"cd: $!\\n\"; "
EXIT_CODE = "; echo \"exit=$?\" >> '<ログのファイル>'"
CODEX_COMMAND = (
    f"perl -e '{PEER}' -- codex exec --sandbox read-only --ephemeral --skip-git-repo-check --ignore-user-config "
    "--ignore-rules --disable hooks -c web_search=\"disabled\" -C '<リポジトリ>' -o '<結果のファイル>' "
    "- < '<指示のファイル>' > /dev/null 2> '<ログのファイル>'" + EXIT_CODE
)
CLAUDE_COMMAND = (
    f"perl -e '{IN_REPOSITORY}{PEER}' -- '<リポジトリ>' claude -p --permission-mode plan --setting-sources \"\" "
    "--strict-mcp-config --tools Bash,Read,Glob,Grep --disallowedTools WebFetch WebSearch "
    "--settings '<サンドボックスの設定>' < '<指示のファイル>' > '<結果のファイル>' 2> '<ログのファイル>'" + EXIT_CODE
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
    """Lines inside fenced code blocks that run `program` (after perl's program, `--` and the repository it changes to)."""
    lines = []
    for block in re.findall(r"```[^\n]*\n(.*?)```", text, re.S):
        for line in block.splitlines():
            try:
                words = shlex.split(line)
            except ValueError:
                continue
            if program in words[: words.index("--") + 3 if "--" in words else 3]:
                lines.append(line.strip())
    return lines


def run_words(line: str) -> list[str]:
    """Shell words of the command that starts the AI, before the exit code's record."""
    return shlex.split(line.split("; echo ")[0])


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
        for words, program, lead, required in (
            (codex, "codex", ["perl", "-e", PEER, "--", "codex"],
             ["exec", "--sandbox", "read-only", "--ephemeral", "--ignore-user-config", "--ignore-rules", "--disable", "hooks", "-c",
              "web_search=disabled"]),
            (claude, "claude", ["perl", "-e", IN_REPOSITORY + PEER, "--", "<リポジトリ>", "claude"],
             ["-p", "--permission-mode", "plan", "--setting-sources", "", "--strict-mcp-config", "--tools", "Bash,Read,Glob,Grep",
              "--disallowedTools", "WebFetch", "WebSearch", "--settings"]),
        ):
            # perl sets IP_PEER to 1, then the 15-minute limit (Claude's after changing to the repository), then the AI itself.
            self.assertEqual(words[:len(lead)], lead)
            for word in required:
                with self.subTest(command=program, word=word):
                    self.assertIn(word, words)

    def test_claude_runs_in_the_repository_and_both_record_the_exit_code(self):
        [codex_line] = command_lines(REVIEW, "codex")
        [claude_line] = command_lines(REVIEW, "claude")
        # perl changes to the repository before it starts Claude, and the redirections are the shell's, so a failed change
        # (perl's `cd: …` and its exit code) reaches the log
        claude = shlex.split(claude_line.split("; echo ")[0])
        self.assertEqual(claude[:6], ["perl", "-e", IN_REPOSITORY + PEER, "--", "<リポジトリ>", "claude"])
        self.assertEqual(claude[-6:], ["<", "<指示のファイル>", ">", "<結果のファイル>", "2>", "<ログのファイル>"])
        self.assertNotIn("cd", claude, "no shell `cd`: the permission rules refuse a redirection to a file after it")
        # Codex writes its result with -o, so its standard output is thrown away.
        codex = shlex.split(codex_line.split("; echo ")[0])
        self.assertEqual(codex[codex.index("-") + 1:codex.index("-") + 7],
                         ["<", "<指示のファイル>", ">", "/dev/null", "2>", "<ログのファイル>"])
        for line in (codex_line, claude_line):
            with self.subTest(line=line[:40]):
                self.assertEqual(shlex.split(line)[-4:], ["echo", "exit=$?", ">>", "<ログのファイル>"])

    def test_the_program_changes_to_the_repository_and_sets_ip_peer(self):  # run as written, with sh in the AI's place
        program = IN_REPOSITORY + PEER
        with tempfile.TemporaryDirectory() as root:
            ran = subprocess.run(["perl", "-e", program, "--", root, "sh", "-c", 'pwd -P; printf "%s\\n" "$IP_PEER"'],
                                 capture_output=True, text=True, timeout=30)
            self.assertEqual((ran.returncode, ran.stdout), (0, f"{os.path.realpath(root)}\n1\n"), ran.stderr)
            gone = subprocess.run(["perl", "-e", program, "--", os.path.join(root, "gone"), "sh", "-c", "echo ran"],
                                  capture_output=True, text=True, timeout=30)
            self.assertNotEqual(gone.returncode, 0)
            self.assertEqual(gone.stdout, "", "the AI does not start elsewhere")
            self.assertTrue(gone.stderr.startswith("cd: "), gone.stderr)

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

    def rows(self, heading: str = "**Claude Code: `code-review` スキル**") -> dict[str, str]:
        """The first `| このスキルの対象 |` table after `heading`: this skill's target -> what the standard reviewer gets."""
        table = next(block for block in REVIEW.split(heading, 1)[1].split("\n\n") if block.startswith("| このスキルの対象 |"))
        return {cells[0]: cells[1] for cells in (row.strip("| ").split(" | ") for row in table.splitlines()[2:])}

    def standard(self) -> str:
        return REVIEW.split("#### 正確性: 標準レビュー機能に任せる（使える場合）", 1)[1].split("\n#### ", 1)[0]

    def test_only_findings_on_this_diff_are_taken(self):
        lead = self.standard().split("**Claude Code: `code-review` スキル**", 1)[0]
        rule = next(paragraph for paragraph in lead.split("\n\n") if paragraph.startswith("任せた先が返した指摘のうち採用するのは"))
        for word in ("このスキルの対象の差分（「レビュー対象の特定」の表で取ったもの。Step 1 で外したパスは入らない）で変わった行にかかるものだけ",
                     "何も指定しないと、上流より先にあるこのブランチのコミットと未コミットの変更をまとめて見る",
                     "pre_existing）は、この絞り込みをせず"):
            with self.subTest(word=word):
                self.assertIn(word, rule)
        # defined once: the rows and Step 1 point at it instead of holding their own narrowing
        self.assertEqual(REVIEW.count("変わった行にかかる"), 1)
        self.assertNotIn("現在の差分", REVIEW)
        self.assertIn("外したパスへの指摘は「正確性: 標準レビュー機能に任せる」の採用の決まりで外れる", REVIEW)

    def test_empty_target_hands_over_the_chosen_diff(self):
        claude = self.rows()
        self.assertIn("ブランチの差分なら、コミットの範囲 `<ベースブランチ>...HEAD`", claude["空"])
        codex = self.rows("**Codex: `review-agent` システムスキル**")
        self.assertIn("ブランチの差分なら、ベースブランチ `<ベースブランチ>` との差分", codex["空"])
        # base-branch mode reviews the current HEAD, so another HEAD goes as its own diff
        self.assertIn("違えば `<外す> git diff '<BASE>..<HEAD>'` の差分（独自のレビュー指示として渡す）", codex["`branch BASE..HEAD`"])

    def test_ranges_not_branch_names(self):
        rows = self.rows()
        self.assertIn("`<BASE>..<HEAD>`", rows["`branch BASE..HEAD`"])
        self.assertIn("`<ref の sha>..HEAD`（sha は `<外す> git rev-parse --verify '<ref>^{commit}'` の出力）", rows["`since <ref>`"])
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


class NamesToTakeOutTest(unittest.TestCase):
    """review's Step 1 「外す環境変数」 (auto:task's 決めた方針「レビュアーにも外させる」): every reviewer that runs the repository's
    code gets the line, and one that cannot be told it gets no review to do."""

    LINE = "<Step 1 の「外す環境変数」の1行（名前が伝えられたときだけ）>"

    def test_every_reviewer_gets_the_line(self):
        standard = REVIEW.split("#### 正確性: 標準レビュー機能に任せる（使える場合）", 1)[1].split("\n#### ", 1)[0]
        head = standard.split("\n\n", 2)[1]  # the section's first paragraph: the exception and where the line goes
        for word in ("Step 1 の「外す環境変数」の名前が伝えられたら", "指示を渡せない Claude Code の `code-review`", "サブエージェントに任せられないときの `review-agent`",
                     "正確性も自前の観点として回し", "`自前（外す環境変数のため）`", "Copilot の `code-review` とサブエージェント経由の `review-agent` に渡す指示には"):
            with self.subTest(word=word):
                self.assertIn(word, head)
        agent = standard.split("サブエージェントに `$review-agent` でのレビューを任せる", 1)[1].split("\n", 1)[0]
        self.assertIn(self.LINE, agent, "the subagent that runs review-agent")
        copilot = standard.split("**GitHub Copilot CLI: `code-review` サブエージェント**", 1)[1]
        self.assertIn(f"リポジトリのパスと、{self.LINE}", copilot)
        # the prompts written out in full: the other AI's and the experts', once each
        other = REVIEW.split("### 別の AI に渡す指示", 1)[1].split("\n### ", 1)[0]
        experts = REVIEW.split("#### 自前の観点", 1)[1].split("\n### ", 1)[0]
        for name, prompt in (("other AI", other), ("experts", experts)):
            with self.subTest(prompt=name):
                self.assertEqual(sum(block.count(self.LINE) for block in re.findall(r"```[^\n]*\n(.*?)```", prompt, re.S)), 1)
        self.assertEqual(REVIEW.count(self.LINE), 4, "those four places, nowhere else")
        # the report says why correctness was its own
        report = next(line for line in REVIEW.splitlines() if line.startswith("**観点**: "))
        self.assertIn("| 自前（外す環境変数のため） ", report)


class CutOffCommandTest(unittest.TestCase):
    """review's Step 1 「打ち切られたコマンド」 (docs/specs/2026-12-11-auto-team.md AC-44, 決めた方針「呼んだスキルの中のコマンドの時間」
    after the respec of 2026-12-17): a command cut off is no finding but a line of the report, and no caller gives a time limit's
    form any more."""

    LINE = "<Step 1 の「打ち切られたコマンド」の1行>"

    def setUp(self):
        step1 = REVIEW.split("\n### Step 1 — ", 1)[1].split("\n### Step 2 — ", 1)[0]
        found = re.search(r"(?ms)^\*\*打ち切られたコマンド\*\*: (.*?)```\n(.*?)\n```", step1)
        self.assertIsNotNone(found, "review's Step 1 has the rule")
        self.rule, self.line = re.sub(r"\n\s*", "", found.group(1)), found.group(2)

    def test_the_rule(self):
        for word in ("打ち切られて終わらなかったコマンド（シェルのツールの打ち切り。バックグラウンドに移ったものも）は、指摘にせずに時間切れとして",
                     "レポートの `## 時間切れ` に走らせたコマンドとどこで走らせたかを書いて返す", "出力が途中で切れて中身の誤りと分けられないため",
                     "自前の観点と、指示を渡せる任せる先への指示には、次の1行を入れる"):
            with self.subTest(word=word):
                self.assertIn(word, self.rule)
        self.assertEqual(len(self.line.splitlines()), 1, "one line")
        self.assertEqual(REVIEW.count("**打ち切られたコマンド**"), 1, "written once")
        # the line the reviewers get: how a command cut off comes back
        for word in ("打ち切られて終わらなかったコマンド", "指摘にせず", "返す結果の `timed_out`"):
            with self.subTest(line=word):
                self.assertIn(word, self.line)
        # AC-44: no rule takes a time limit's form from a caller
        for word in ("時間の上限の形", "TaskStop", "自前（時間の上限"):
            with self.subTest(gone=word):
                self.assertNotIn(word, REVIEW)

    def test_who_gets_the_line(self):  # the experts and the reviewers that can be told; not the other AI
        standard = REVIEW.split("#### 正確性: 標準レビュー機能に任せる（使える場合）", 1)[1].split("\n#### ", 1)[0]
        head = standard.split("\n\n", 2)[1]
        self.assertIn("Step 1 の「外す環境変数」の1行と「打ち切られたコマンド」の1行を入れる", head)
        agent = standard.split("サブエージェントに `$review-agent` でのレビューを任せる", 1)[1].split("\n", 1)[0]
        self.assertIn(self.LINE, agent, "the subagent that runs review-agent")
        copilot = standard.split("**GitHub Copilot CLI: `code-review` サブエージェント**", 1)[1]
        self.assertIn(f"と {self.LINE} を渡す", copilot)
        experts = REVIEW.split("#### 自前の観点", 1)[1].split("\n### ", 1)[0]
        self.assertEqual(sum(block.count(self.LINE) for block in re.findall(r"```[^\n]*\n(.*?)```", experts, re.S)), 1)
        # the other AI runs read-only under its own 15 minutes, as before: its prompt and its commands carry no such line
        other = REVIEW.split("### 別の AI に渡す指示", 1)[1].split("\n### ", 1)[0]
        self.assertNotIn("打ち切られたコマンド", other)
        self.assertEqual(command_lines(REVIEW, "codex"), [CODEX_COMMAND])
        self.assertEqual(REVIEW.count(self.LINE), 3, "those three places, nowhere else")

    def test_the_report_has_a_place(self):
        step3 = REVIEW.split("### Step 3 — レポートを統合する", 1)[1]
        self.assertIn("観点の係と任せる先が `timed_out` で返したものも）は、指摘に入れず（番号も振らない）、レポートの `## 時間切れ` に並べる", step3)
        template = re.search(r"```markdown\n(.*?)```", step3, re.S).group(1)
        lines = template.splitlines()
        place = lines.index("## 時間切れ")
        self.assertIn("Step 1 の「打ち切られたコマンド」で時間切れにしたコマンドがあるときだけ", lines[place - 1])
        self.assertIn("無ければ書かない", lines[place - 1])
        self.assertTrue(lines[place + 1].startswith("- `<走らせたコマンド>` — <まとめ役 | <観点>の係 | <任せる先>>"))
        self.assertLess(place, lines.index("## Must"), "before the findings, where a caller reads it first")
        report = next(line for line in lines if line.startswith("**観点**: "))
        self.assertIn("| 自前（外す環境変数のため） ／", report)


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
