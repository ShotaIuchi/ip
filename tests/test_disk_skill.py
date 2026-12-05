"""Checks on the disk:clean skill document and its reference file.

SKILL.md is instructions for an AI, so these tests cannot run the skill. They confirm the frontmatter, that the
document stays at the level of instructions and points to its reference file, that the worktree check looks for
everything `git worktree remove` deletes without refusing, and that no code block runs a command the skill rules out.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL_DIR = ROOT / "plugins" / "disk" / "skills" / "clean"
SKILL = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
PLACES = (SKILL_DIR / "references" / "places.md").read_text(encoding="utf-8")


def frontmatter(text: str) -> str:
    match = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if match is None:
        raise AssertionError("SKILL.md has no frontmatter")
    return match.group(1)


def code(text: str) -> list[str]:
    """Commands in fenced blocks and in inline code spans.

    The "絶対に守ること" section is left out: it names the commands the skill rules out.
    """
    text = re.sub(r"(?ms)^## 絶対に守ること\n.*?(?=^## )", "", text)
    blocks = [line.strip() for block in re.findall(r"```[^\n]*\n(.*?)```", text, re.S) for line in block.splitlines()]
    spans = re.findall(r"`([^`\n]+)`", re.sub(r"```.*?```", "", text, flags=re.S))
    return blocks + spans


class DiskSkillTest(unittest.TestCase):
    def test_frontmatter(self):
        front = frontmatter(SKILL)
        self.assertRegex(front, r"(?m)^name: clean$")
        self.assertRegex(front, r"(?m)^argument-hint: \S")
        description = re.search(r"(?ms)^description: >\n(.*?)(?=^\S)", front).group(1)
        for phrase in ("「ディスクを空けたい」", "「worktree を片付けたい」"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, description)

    def test_stays_at_the_level_of_instructions(self):
        self.assertLessEqual(len(SKILL.splitlines()), 200)
        self.assertLessEqual(len(PLACES.splitlines()), 250)
        self.assertFalse((SKILL_DIR / "scripts").exists(), "the skill is instructions only")

    def test_points_to_its_reference_file(self):
        self.assertIn("`references/places.md`", SKILL)

    def test_worktree_check_looks_for_what_git_removes_without_refusing(self):
        lines = "\n".join(code(SKILL))
        for what, pattern in {
            "ignored files (.env)": r"status [^\n]*--ignored",
            "skip-worktree / assume-unchanged": r"ls-files -v",
            "commits of a detached HEAD": r"rev-list --count HEAD --not --branches --remotes --tags",
            "files inside submodules": r"submodule foreach --recursive",
            "commits and stash of submodules, deinitialized ones too": r'"\$gd/modules"',
        }.items():
            with self.subTest(what=what):
                self.assertRegex(lines, pattern)

    def test_worktree_check_reports_failures_and_processes(self):
        lines = code(SKILL)
        for marker in ("失敗: git のディレクトリ", "失敗: status", "失敗: rev-list", "失敗: submodule"):
            with self.subTest(marker=marker):
                self.assertTrue(any(marker in line for line in lines))
        self.assertTrue(any(line.startswith("lsof -d cwd") for line in lines))
        state = next(line for line in lines if line.startswith("for f in MERGE_HEAD"))
        for name in ("rebase-merge", "rebase-apply", "CHERRY_PICK_HEAD", "sequencer"):
            with self.subTest(state=name):
                self.assertIn(name, state)

    def test_measuring_keeps_errors(self):  # an unreadable place must not drop out of the list silently
        line = next(line for line in code(PLACES) if "xargs -0" in line)
        self.assertNotIn("2>/dev/null", line)

    def test_docker_build_check_skips_the_resident_process(self):
        pattern = re.search(r"pgrep -fl '(docker[^']*)'", PLACES).group(1)
        self.assertIsNone(re.search(pattern, "/Applications/Docker.app/Contents/MacOS/com.docker.build --log-no-timestamp"))
        for command in ("/usr/local/bin/docker buildx build .", "docker compose build", "docker build -t app .", "docker buildx bake"):
            with self.subTest(command=command):
                self.assertIsNotNone(re.search(pattern, command))

    def test_commands_avoid_the_users_aliases_and_functions(self):  # find may be bfs, rm may move to the Trash
        self.assertIn("`command`", PLACES)
        for line in code(PLACES):
            with self.subTest(line=line[:60]):
                self.assertNotRegex(line, r"(?<!builtin )\bcd ~")
        block = re.search(r"```sh\n(.*?)```", SKILL, re.S).group(1)
        self.assertTrue(block.startswith("sh -s -- '<worktree>' <<'EOF'\nwt=$1\n") and block.rstrip().endswith("EOF"))

    def test_stopped_containers_count_the_images_only_they_use(self):
        self.assertIn("docker container inspect -f '{{.Image}}' '<ID>'", code(PLACES))

    def test_in_use_check_matches_whole_path_components(self):  # 2.1.33 must not match 2.1.330
        self.assertIn("lsof -Fpcn 2>/dev/null > '<一時ファイル>'", code(PLACES))
        check = next(line for line in code(PLACES) if line.startswith("awk -v p='<パス>'"))
        self.assertIn('n==p || index(n,p"/")==1', check)

    def test_virtualenvs_are_not_safe(self):  # uv puts CACHEDIR.TAG in .venv, but it is not a cache
        row = next(line for line in PLACES.splitlines() if line.startswith("| `.venv`"))
        self.assertIn("| 注意 |", row)

    def test_brew_cleanup_keeps_dependencies(self):
        for line in code(PLACES):
            if "brew cleanup" in line:
                with self.subTest(line=line[:60]):
                    self.assertIn("HOMEBREW_NO_AUTOREMOVE=1", line)

    def test_no_code_runs_a_ruled_out_command(self):
        ruled_out = re.compile(r"\bsudo\b|docker (system|volume|container) prune|worktree remove --force|"
                               r"\bgit clean\b|simctl erase|brew autoremove|rm -rf [^\n]*\*|--force\b.*\buv\b|\buv\b.*--force")
        for doc, text in (("SKILL.md", SKILL), ("places.md", PLACES)):
            for line in code(text):
                with self.subTest(doc=doc, line=line[:60]):
                    self.assertIsNone(ruled_out.search(line))


if __name__ == "__main__":
    unittest.main()
