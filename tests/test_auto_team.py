"""auto:team, a fixed request in one command, and auto:team-setup, which readies its inbox, and
auto:team-pickup, which picks its tickets. The tests keep the lines of the request, and that nothing of the former machinery
(labels, lock, /loop, unattended rules in the other plugins) comes back."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILLS = ROOT / "plugins" / "auto" / "skills"
TEXTS = {name: (SKILLS / name / "SKILL.md").read_text(encoding="utf-8") for name in ("team", "team-setup", "team-pickup")}
TEAM = TEXTS["team"]
LINES = 100  # each skill stays one short file


class ShapeTest(unittest.TestCase):
    def test_frontmatter_and_length(self):
        for name, text in TEXTS.items():
            with self.subTest(skill=name):
                head = text.split("---\n", 2)[1]
                self.assertIn(f"name: {name}\n", head)
                self.assertEqual("disable-model-invocation: true\n" in head, name == "team")  # it writes outside without asking
                self.assertLessEqual(len(text.splitlines()), LINES)

    def test_one_file(self):  # AC-1
        self.assertEqual(sorted(str(p.relative_to(SKILLS / "team")) for p in (SKILLS / "team").rglob("*") if p.is_file()),
                         ["SKILL.md", "agents/openai.yaml"])


class TeamTest(unittest.TestCase):
    def test_the_request(self):
        rules = dict(re.findall(r"(?ms)^- \*\*(.+?)\*\*: (.+?)(?=^- |\Z)", TEAM))
        for name, words in {"始める前": ("引数に無ければ、最初に1回だけ聞く", "マージまで（推奨）", "承認まで", "自動マージ: ", "⚠️ 承認された PR は、最後の確認なしでマージします"),
                            "自動マージ": ("選んだときだけ", "マージの許可ではない", "人に承認され", "確かめられなければマージしない", "依存先の PR から順に",
                                           "ブランチの保護を回避しない"),
                            "進め方": ("ソースコード単位の依存", "並行", "親（エピックなど）が同じ: 1つのブランチ（PR）にまとめる",
                                    "親が違う（親が無いものも）: 別の PR にする", "依存先のブランチから切り"),
                            "判断": ("推奨の案", "`inbox:ask`", "回答待ち"),
                            "止めない": ("全体を止めない", "`inbox:check`"),
                            "PR": ("最初から Open", "レビューを依頼する", "マージは人が行う"),
                            "PR の見守り": ("選んだ所まで監視", "CI の失敗・指摘・コンフリクトを直す", "再レビューを依頼"),
                            "チケット": ("担当・状態",),
                            "確認": ("都度聞かずに進める",)}.items():
            for word in words:
                with self.subTest(rule=name, word=word):
                    self.assertIn(word, rules[name])

    def test_no_loop_label_or_lock(self):
        self.assertNotRegex(TEAM, r"/loop|auto-team|ロック|ラベル")


class SetupTest(unittest.TestCase):
    def test_the_inbox_is_chosen_connected_or_created(self):
        text = TEXTS["team-setup"]
        for word in ("今の既定を使う", "設定にある別の受け箱を既定にする", "既にある受け箱につなぐ", "新しく作る", "設定は読むだけにし", "`inbox:setup` に頼む"):
            with self.subTest(word=word):
                self.assertIn(word, text)


class PickupTest(unittest.TestCase):
    def test_it_only_reads_and_ends_with_the_command(self):
        text = TEXTS["team-pickup"]
        for word in ("チケットは変えない", "難しさの目安", "依存", "`auto:task` が進めている", "自分では始めない", "/auto:team <チケットの URL かキー…>"):
            with self.subTest(word=word):
                self.assertIn(word, text)


class SeparationTest(unittest.TestCase):
    def test_auto_task_holds_nothing_for_auto_team(self):  # AC-7: only the conditions that keep it off tickets the former auto:team marked
        for path in sorted((SKILLS / "task").rglob("*")):
            if path.is_file() and path != SKILLS / "task" / "SKILL.md":
                with self.subTest(path=path.name):
                    self.assertNotRegex(path.read_text(encoding="utf-8"), r"auto:team|auto-team|AUTO_TEAM")
        self.assertIn("`auto-team` で始まるラベルが無い", (SKILLS / "task" / "SKILL.md").read_text(encoding="utf-8"))

    def test_the_former_machinery_is_gone(self):
        plugins = ROOT / "plugins"
        self.assertEqual(sorted(p.name for p in SKILLS.glob("team*")), ["team", "team-pickup", "team-setup"])
        for name in ("team-setup", "team-pickup"):
            self.assertNotRegex(TEXTS[name], r"auto-team|ラベル|(?<!ブ)ロック|/loop")
        for path in sorted(p for name in ("tracker", "review", "dev") for p in (plugins / name).rglob("*.md")):
            with self.subTest(path=path.relative_to(ROOT).as_posix()):
                self.assertNotRegex(path.read_text(encoding="utf-8"), r"auto:team|auto-team")
        for path in sorted((plugins / "dev").rglob("*.md")):  # only the former auto:team called dev unattended
            with self.subTest(path=path.relative_to(ROOT).as_posix()):
                self.assertNotIn("--unattended", path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
