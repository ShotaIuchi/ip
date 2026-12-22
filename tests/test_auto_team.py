"""auto:team, auto:team-setup and auto:team-pick (docs/specs/2026-12-11-auto-team.md): short skills that hold the rules and leave
the way of working to the environment. The tests keep the few rules, and that nothing of the former machinery comes back."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILLS = ROOT / "plugins" / "auto" / "skills"
TEXTS = {name: (SKILLS / name / "SKILL.md").read_text(encoding="utf-8") for name in ("team", "team-setup", "team-pick")}
TEAM = TEXTS["team"]
UNATTENDED = (ROOT / "plugins" / "tracker" / "skills" / "issue" / "references" / "unattended.md").read_text(encoding="utf-8")
LINES = 100  # each skill stays one short file


def section(text: str, start: str) -> str:
    """The body of the `## ` section whose heading starts so."""
    found = re.findall(rf"(?ms)^## {re.escape(start)}.*?\n(.*?)(?=^## |\Z)", text)
    if len(found) != 1:
        raise AssertionError(f"{len(found)} sections start with {start}")
    return found[0]


class ShapeTest(unittest.TestCase):
    def test_frontmatter_and_length(self):
        for name, text in TEXTS.items():
            with self.subTest(skill=name):
                head = text.split("---\n", 2)[1]
                self.assertIn(f"name: {name}\n", head)
                self.assertNotIn("disable-model-invocation", head)  # the scheduled turns of /loop run only skills the AI may start
                self.assertLessEqual(len(text.splitlines()), LINES)

    def test_one_file(self):  # AC-1
        self.assertEqual(sorted(str(p.relative_to(SKILLS / "team")) for p in (SKILLS / "team").rglob("*") if p.is_file()),
                         ["SKILL.md", "agents/openai.yaml"])


class TeamTest(unittest.TestCase):
    def test_the_steps_in_order(self):
        steps = re.findall(r"(?m)^## (\d)\. (.+)$", TEAM)
        self.assertEqual(steps, [("1", "探す"), ("2", "ロックする"), ("3", "質問が出るまで進める"), ("4", "受け箱で聞く"), ("5", "ロックを外す")])

    def test_the_entry(self):  # tracker, dev and review act unattended only in a turn that starts so
        rules = section(TEAM, "守ること")
        self.assertRegex(rules, r"`/auto:team` か `/loop <間隔> /auto:team` で始まるときだけ")
        self.assertIn("| `/auto:team`・`/loop <間隔> /auto:team …`", UNATTENDED)

    def test_never_merges_or_asks_directly(self):  # AC-4
        rules = section(TEAM, "守ること")
        self.assertIn("マージはしない", rules)
        self.assertIn("ユーザーに直接聞かない", rules)

    def test_goes_on_until_a_question(self):  # AC-2
        body = section(TEAM, "3. ")
        self.assertIn("次の段階へ進む", body)
        self.assertIn("質問は自分で聞かずに返す", body)

    def test_the_answer_is_kept_before_the_question_is_closed(self):
        body = section(TEAM, "3. ")
        self.assertLess(body.index("inbox:check"), body.index("[auto:team] 回答:"))
        self.assertLess(body.index("[auto:team] 回答:"), body.index("inbox:close"))

    def test_the_lock_is_always_released(self):  # AC-3
        body = section(TEAM, "5. ")
        self.assertIn("進んだ・質問した・失敗したのどれでも", body)
        self.assertIn("`auto-team-running` を外す", body)
        self.assertIn("自動では外さない", section(TEAM, "2. "))

    def test_what_the_tracker_allows(self):  # AC-8
        row = next(line for line in UNATTENDED.splitlines() if line.strip().startswith("| `auto:team` | "))
        self.assertIn("探す・見る・コメント・ラベル `auto-team-running` の付け外し", row)
        for word in ("子を作る", "依存を付ける", "状態を進める"):
            self.assertNotIn(word, row)


class SetupAndPickTest(unittest.TestCase):
    def test_setup_prepares_three_things(self):  # AC-5
        self.assertEqual(re.findall(r"(?m)^## \d\. (.+)$", TEXTS["team-setup"]), ["受け箱と通知先", "トラッカーの接続", "ラベル"])
        self.assertIn("`inbox:setup`", TEXTS["team-setup"])

    def test_pick_shows_how_hard_a_ticket_is(self):  # AC-6
        self.assertIn("難しさの目安", section(TEXTS["team-pick"], "Step 3"))


class SeparationTest(unittest.TestCase):
    def test_auto_task_holds_nothing_for_auto_team(self):  # AC-7: only the conditions that keep it off auto:team's tickets
        for path in sorted((SKILLS / "task").rglob("*")):
            if path.is_file() and path != SKILLS / "task" / "SKILL.md":
                with self.subTest(path=path.name):
                    self.assertNotRegex(path.read_text(encoding="utf-8"), r"auto:team|auto-team|AUTO_TEAM")
        self.assertIn("`auto-team` で始まるラベルが無い", (SKILLS / "task" / "SKILL.md").read_text(encoding="utf-8"))

    def test_the_former_machinery_is_gone(self):
        for name, text in TEXTS.items():
            with self.subTest(skill=name):
                self.assertNotRegex(text, r"ip-auto-team|auto-team\.md|--max-|settings\.sh|forms\.md|units\.md")


if __name__ == "__main__":
    unittest.main()
