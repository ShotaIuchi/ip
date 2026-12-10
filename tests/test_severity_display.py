"""Checks on the display rule for findings: every row carries a severity, and Could / Good are folded by default (AC-1 – AC-9).

SKILL.md files are instructions for an AI, so these tests cannot run the skills. They confirm that the rules about findings
are written once in the review plugin's shared file, that the skills point to it without copying it and only by the names
of its sections, that dev:build keeps its own definition in one place and always uses it, and that the report templates
follow the rule.
"""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FINDINGS = ROOT / "plugins" / "review" / "references" / "findings.md"
SKILLS = {
    "review": ROOT / "plugins" / "review" / "skills" / "review" / "SKILL.md",
    "review-pr": ROOT / "plugins" / "review" / "skills" / "review-pr" / "SKILL.md",
    "loop": ROOT / "plugins" / "review" / "skills" / "loop" / "SKILL.md",
    "triage": ROOT / "plugins" / "review" / "skills" / "triage" / "SKILL.md",
    "build": ROOT / "plugins" / "dev" / "skills" / "build" / "SKILL.md",
}
TEXT = {name: path.read_text(encoding="utf-8") for name, path in SKILLS.items()}
RULES = FINDINGS.read_text(encoding="utf-8")
IN_PLUGIN = ("review", "review-pr", "loop", "triage")  # skills that can read the shared file
SHARED_PATH = "`../../references/findings.md`"
FOLDED_LINE = "Could N件・Good N件は省略（`--all` で表示）"
FOLDED_COULD = "Could N件は省略（`--all` で表示）"
SEVERITY = r"\[(?:Must|Should|Could|<重要度>|<Must \| Should \| Could>)\]"


def section(text: str, heading: str) -> str:
    """Body of the Markdown section `heading` (up to the next heading of the same or a higher level)."""
    level = len(heading) - len(heading.lstrip("#"))
    m = re.search(rf"(?m)^{re.escape(heading)}\n(.*?)(?=^#{{1,{level}}} |\Z)", text, re.S)
    assert m, f"section {heading!r} missing"
    return m.group(1)


def between(text: str, start: str, end: str) -> str:
    """Text after `start` up to `end` (for sections whose Markdown templates contain headings of a higher level)."""
    head = text.index(start) + len(start)
    return text[head:text.index(end, head)]


def table_rows(body: str) -> list[list[str]]:
    """Rows of the first Markdown table in `body`, without the header and the separator."""
    lines = [line for line in body.splitlines() if line.startswith("|")]
    return [[cell.strip() for cell in line.strip("|").split("|")] for line in lines[2:]]


def bullets(body: str) -> list[str]:
    """Top-level bullets of `body`, each joined into one line."""
    found = re.findall(r"(?ms)^- (.*?)(?=^- |^\S|^$|\Z)", body)
    return [" ".join(line.strip() for line in b.splitlines()) for b in found]


def sentences(body: str) -> list[str]:
    """Sentences of `body`: paragraphs, bullets, numbered items and table rows are joined from their wrapped lines,
    then split at "。"."""
    found = []
    for unit in re.split(r"\n(?=\s*- |\s*\d+\. |\||\n)", body):
        joined = "".join(line.strip() for line in unit.splitlines())
        found += [s for s in joined.split("。") if s.strip()]
    return found


def fixes_unconfirmed(sentence: str) -> bool:
    """Whether a sentence about unconfirmed findings speaks of fixing them, or of handing them on to be fixed, without
    saying they are not fixed. Names in 「」 such as 「直さなかったもの」 are where they go, not what is done to them."""
    if "未確認" not in sentence or re.search(r"直さず|直さない|しない|除く|付いていない", sentence):
        return False
    return bool(re.search(r"直|修正|任せ|渡|戻す", re.sub(r"「[^」]*」", "", sentence)))


def argument_hint(text: str) -> str:
    return re.search(r"(?m)^argument-hint: (.*)$", text).group(1)


def template(text: str, start: str, end: str) -> str:
    """The first fenced block between `start` and `end`."""
    return re.search(r"```[a-z]*\n(.*?)```", between(text, start, end), re.S).group(1)


def clauses(text: str) -> list[str]:
    """Clauses of `text` with enough wording of their own to show a copy (short labels such as "`--all` で表示" are
    what pointers are meant to share, so they do not count)."""
    found = []
    text = re.sub(r"「[^」]*」|`[^`]*`", "", text)  # names of sections and the folded lines are shared on purpose
    for clause in re.split(r"[。、（）:|]", text):
        clause = clause.strip(" *")
        if sum(not ch.isascii() for ch in clause) >= 10:
            found.append(clause)
    return found


def rule_clauses() -> list[str]:
    """Wording of the shared rules, taken from the file so that new rules are covered. The table of the folded
    lines is left out: each place writes its own line in that form."""
    parts = [
        section(RULES, "## 表示の決まり").split("### ")[0],
        section(RULES, "### 件数・番号・控え"),
        section(RULES, "## 範囲外の問題のまとめ方"),
    ]
    found = [c for part in parts for b in bullets(part) for c in clauses(b)]
    for heading in ("## 重要度ガイド", "## 標準レビュー機能の重要度の読み替え"):
        for row in table_rows(section(RULES, heading)):
            found += [c for cell in row[1:] for c in clauses(cell)]
    return found


class SharedFileTest(unittest.TestCase):
    def test_rule_follows_the_severity_guide(self):  # AC-1
        headings = re.findall(r"(?m)^## .*$", RULES)
        self.assertEqual(headings[headings.index("## 重要度ガイド") + 1], "## 表示の決まり")
        self.assertEqual([row[0] for row in table_rows(section(RULES, "## 重要度ガイド"))],
                         ["**Must**", "**Should**", "**Could**", "**Good**"])
        rule = section(RULES, "## 表示の決まり")
        for phrase in ("どの行にも重要度を書く", "既定では Must と Should だけを出す", f"「{FOLDED_LINE}」",
                       "`--all` を付けると全部を出す"):
            with self.subTest(phrase=phrase):
                self.assertTrue(any(phrase in b for b in bullets(rule)))

    def test_counts_numbers_and_keeping(self):  # decided: what is left out
        body = bullets(section(RULES, "### 件数・番号・控え"))
        self.assertTrue(any("件数の表" in b and "すべての重要度を数える" in b for b in body))
        # review-pr's summary table counts the severities of problems only (decided: review-pr count table)
        table = next(b for b in body if "件数の表" in b)
        self.assertRegex(table, r"`review-pr` のまとめコメントの表は[^。]*Must / Should / Could[^。]*Good[^。]*数えない")
        self.assertTrue(any("番号" in b and "省いた指摘にも振る" in b for b in body))
        self.assertTrue(any("控えて" in b and "同じ会話で頼まれたら出す" in b for b in body))

    def test_folded_line_forms(self):  # decided: the form of the folded line
        rows = table_rows(section(RULES, "### 省いた件数の1行の形"))
        place, top = next(row for row in rows if "統合レポート" in row[0])
        self.assertIn("Could と Good の節の代わり", place)
        self.assertNotIn("一番上", place)  # the line replaces those sections; it is not at the top of the report
        self.assertIn(f"「{FOLDED_LINE}」", top)
        self.assertRegex(top, r"Could は番号付きの指摘だけを数え")
        self.assertRegex(top, r"Good は Good の節で省いた分を数える")
        no_good = next(row for row in rows if "Good を並べない所" in row[0])
        for place in ("`triage`", "`loop`", "`dev:build`", "「見つけた範囲外の問題」", "投稿前の確認"):
            with self.subTest(place=place):
                self.assertIn(place, no_good[0])
        self.assertIn(f"「{FOLDED_COULD}」", no_good[1])
        self.assertIn("Good は数えない", no_good[1])
        self.assertIn("（公開される PR のコメントを除く）", no_good[0])  # the PR comment has its own row
        self.assertNotIn("重複指摘", no_good[0])
        # the duplicate table re-lists numbered findings, so its line is part of the count at the top, and says so
        self.assertRegex(top, r"重複指摘の表で省いた行も[^。]*ここに含まれる")
        duplicates = next(row[1] for row in rows if row[0] == "`review` の重複指摘の表")
        self.assertIn("「Could N件は省略（上の省略の件数に含む。`--all` で表示）」", duplicates)
        self.assertRegex(section(RULES, "### 省いた件数の1行の形").split("|")[0],
                         r"重複指摘の表の行は[^。]*統合レポートの1行の Could の件数にも含まれる")
        public = next(row[1] for row in rows if row[0].startswith("公開される PR のコメント"))
        self.assertIn("「Could N件は投稿していません」", public)
        self.assertIn("「範囲外の Could N件は投稿していません」", public)
        self.assertIn("`--all` の案内は書かない", public)
        self.assertIn("その一覧", section(RULES, "### 省いた件数の1行の形").split("|")[0])

    def test_unconfirmed_findings_are_an_exception(self):  # decided: unconfirmed findings
        exception = next(b for b in bullets(section(RULES, "## 表示の決まり")) if "未確認" in b)
        for word in ("省く対象にせず", "元の重要度", "既定でも出す"):
            with self.subTest(word=word):
                self.assertIn(word, exception)
        self.assertRegex(exception, r"未確認の Could は Could の先頭に並べ[^。]*N には数えない")
        numbers = next(b for b in bullets(section(RULES, "### 件数・番号・控え")) if b.startswith("番号"))
        self.assertIn("未確認の Could はその先頭に並ぶ", numbers)

    def test_standard_review_conversion(self):
        rows = table_rows(section(RULES, "## 標準レビュー機能の重要度の読み替え"))
        got = {row[1].split("（")[0]: row[2] for row in rows}
        self.assertTrue(got["important"].startswith("**Should**"))
        self.assertIn("**Must**", got["important"])
        self.assertEqual(got["nit"], "**Could**")
        for level, severity in (("P0", "**Must**"), ("P2", "**Should**"), ("P3", "**Could**")):
            with self.subTest(level=level):
                self.assertEqual(got[level], severity)
        self.assertRegex(got["P1"], r"\*\*Must\*\*.*\*\*Should\*\*")

    def test_lead_reviewer_rates_pre_existing(self):  # decided: out-of-scope problems
        rows = table_rows(section(RULES, "## 標準レビュー機能の重要度の読み替え"))
        pre_existing = next(row[2] for row in rows if row[1].startswith("pre_existing"))
        self.assertRegex(pre_existing, r"まとめ役が重要度ガイドで付ける")
        merging = bullets(section(RULES, "## 範囲外の問題のまとめ方"))
        self.assertTrue(any("pre_existing" in b and "まとめ役が付ける" in b for b in merging))
        self.assertTrue(any("1件にまとめる" in b and "高いほう" in b for b in merging))

    def test_skills_can_reach_the_file(self):  # the relative path written in the skills leads to the shared file
        for name in IN_PLUGIN:
            with self.subTest(skill=name):
                self.assertEqual((SKILLS[name].parent / "../../references/findings.md").resolve(), FINDINGS)


class PointerTest(unittest.TestCase):
    def test_every_skill_takes_all(self):  # AC-2
        for name, text in TEXT.items():
            with self.subTest(skill=name):
                self.assertIn("[--all]", argument_hint(text))

    def test_skills_in_the_plugin_point_to_the_shared_file(self):  # AC-2
        for name in IN_PLUGIN:
            with self.subTest(skill=name):
                body = section(TEXT[name], "## 指摘の決まり")
                self.assertIn(SHARED_PATH, body)
                self.assertIn("書き写さない", body)

    def test_each_place_points_to_the_display_rule(self):  # AC-2: the line that applies the rule, not any mention
        places = {
            "review": (between(TEXT["review"], "### Step 3 — レポートを統合する", "```markdown"),
                       r"レポートは共通ファイルの「表示の決まり」に従って出す"),
            "review-pr": (section(TEXT["review-pr"], "## 守ること"),
                          r"(?m)^- 投稿する行コメントとまとめコメント、投稿前の確認は、共通ファイルの「表示の決まり」に従う"),
            "loop": (section(TEXT["loop"], "## 守ること"), r"(?m)^- 報告（Step 3）は共通ファイルの「表示の決まり」に従う"),
            "build": (section(TEXT["build"], "## 守ること").split("### ")[0],
                      r"(?m)^- 報告（Step 5）は[^。\n]*「指摘の決まり」の報告の表示に従う"),
            "triage": (between(TEXT["triage"], "**変更の種類を決める。**", "```"), r"一覧も共通ファイルの「表示の決まり」に従う"),
        }
        for name, (body, pattern) in places.items():
            with self.subTest(skill=name):
                self.assertRegex(body, pattern)

    def test_out_of_scope_merging_points_to_the_shared_file(self):
        places = {
            "review": between(TEXT["review"], "### Step 3 — レポートを統合する", "```markdown"),
            "review-pr": section(TEXT["review-pr"], "## Step 2 — 初回レビュー"),
            "loop": section(TEXT["loop"], "## 見つけた範囲外の問題"),
            "build": section(TEXT["build"], "## 見つけた範囲外の問題"),
        }
        for name, body in places.items():
            with self.subTest(skill=name):
                self.assertRegex(body, r"「?範囲外の問題のまとめ方」?のとおりに")

    def test_pointed_sections_exist(self):  # a pointer to a renamed or missing section would lead nowhere
        headings = {line.lstrip("#").strip() for line in RULES.splitlines() if re.match(r"#{2,3} ", line)}
        pointed = set()
        for name in IN_PLUGIN + ("build",):
            names = re.findall(r"共通ファイルの「([^」]+)」", TEXT[name])
            if name in IN_PLUGIN:
                # the list of rules each skill says the shared file holds
                listed = re.search(r"(?m)^(.*?)は、このプラグインの共通ファイル", section(TEXT[name], "## 指摘の決まり"))
                names += listed.group(1).split("・")
            for found in names:
                with self.subTest(skill=name, section=found):
                    self.assertIn(found, headings)
            pointed.update(names)
        # the extraction found the pointers (so a pointer dropped from every skill also shows up here)
        for expected in ("重要度ガイド", "表示の決まり", "標準レビュー機能の重要度の読み替え", "範囲外の問題のまとめ方",
                         "件数・番号・控え", "省いた件数の1行の形"):
            with self.subTest(expected=expected):
                self.assertIn(expected, pointed)

    def test_review_pr_points_to_how_the_table_counts(self):  # the counting rule lives in the shared file only
        rule = section(TEXT["review-pr"], "## 表示の決まりの当て方")
        self.assertRegex(rule, r"まとめコメントの件数の表は、共通ファイルの「件数・番号・控え」のとおりに数える")
        self.assertNotRegex(TEXT["review-pr"], r"Good は問題ではない")

    def test_skills_do_not_copy_the_rules(self):  # AC-2
        phrases = rule_clauses()
        self.assertGreaterEqual(len(phrases), 15)  # the extraction found the rules
        required = {("review", "すべての重要度を数える")}  # AC-3 asks review's report template to say this itself
        for name in IN_PLUGIN:
            for phrase in phrases:
                if (name, phrase) in required:
                    continue
                with self.subTest(skill=name, phrase=phrase):
                    self.assertNotIn(phrase, TEXT[name])
        # build may hold its stand-in, but nowhere outside that section
        outside = TEXT["build"].replace(section(TEXT["build"], "### 指摘の決まり"), "")
        for phrase in phrases:
            with self.subTest(skill="build", phrase=phrase):
                self.assertNotIn(phrase, outside)

    def test_no_short_copies_of_the_guide_or_the_conversion(self):  # the shapes the copies used to take
        for name in IN_PLUGIN:
            for pattern in (r"直さないと壊れる", r"important → ", r"P0 → ", r"nit → ", r"致命的なら Must", r"(?m)^#+ 重要度ガイド"):
                with self.subTest(skill=name, pattern=pattern):
                    self.assertNotRegex(TEXT[name], pattern)

    def test_build_keeps_its_own_definition(self):  # decided: where the rules live, build's meaning for its agents
        stand_in = section(TEXT["build"], "### 指摘の決まり")
        self.assertRegex(stand_in, r"`review` が入っているかどうかに関わらず、いつもこの節の定義を使う")
        self.assertRegex(stand_in, r"共通ファイル[^。]*は読まない")
        self.assertRegex(stand_in, r"`review`（4-3）のレポートは、`review` 自身の決まりに従って")
        # build never sends its agents (or itself) to the review plugin's file
        self.assertNotIn(SHARED_PATH, TEXT["build"])
        self.assertNotIn("共通ファイルの「", TEXT["build"])
        self.assertNotRegex(TEXT["build"], r"`review` があれば")
        labels = [b.split(":")[0] for b in bullets(stand_in)]
        for label in ("重要度の意味", "報告の表示", "標準レビュー機能の重要度の読み替え", "範囲外の問題のまとめ方"):
            with self.subTest(label=label):
                self.assertTrue(any(lab.startswith(label) for lab in labels))
        report = next(b for b in bullets(stand_in) if b.startswith("報告の表示"))
        for pattern in (r"どの行にも重要度を書く", r"Could の行は `--all` のときだけ", r"Good は数えない",
                        r"未確認の指摘[^。]*省かず", r"未確認の Could は Could の先頭に並べ、N には数えない"):
            with self.subTest(pattern=pattern):
                self.assertRegex(report, pattern)
        merging = next(b for b in bullets(stand_in) if b.startswith("範囲外の問題のまとめ方"))
        self.assertRegex(merging, r"1件にまとめる。[^。]*重要度が分かれたら、高いほう")
        # the out-of-scope template points at this definition
        self.assertRegex(section(TEXT["build"], "## 見つけた範囲外の問題"), r"「指摘の決まり」の範囲外の問題のまとめ方のとおりに")
        for phrase in ("直さないと壊れる", "important → Should", "nit → Could", "pre_existing →", "P0 → Must", FOLDED_COULD):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, stand_in)
        for phrase in ("直さないと壊れる", "important → ", "P0 → ", "nit → "):
            with self.subTest(phrase=phrase, where="whole file"):
                self.assertEqual(TEXT["build"].count(phrase), 1)
        self.assertEqual(len(re.findall(r"(?m)^#+ .*(`review` が無いとき|重要度ガイド)", TEXT["build"])), 0)

    def test_build_means_the_same_as_the_shared_file(self):  # build's stand-in follows the shared file's tables
        stand_in = section(TEXT["build"], "### 指摘の決まり")
        meaning = next(b for b in bullets(stand_in) if b.startswith("重要度の意味"))
        for row in table_rows(section(RULES, "## 重要度ガイド")):
            severity, means, examples = row[0].strip("*"), row[1], row[2]
            if severity == "Good":  # build's agents and report never rate or list Good
                continue
            with self.subTest(severity=severity):
                found = re.search(rf"{severity} は{re.escape(means)}（([^）]*)）", meaning)
                self.assertTrue(found, f"{severity} is not described as {means!r} in build")
                self.assertEqual(found.group(1).split("、"), examples.split("、"))
        conversion = next(b for b in bullets(stand_in) if b.startswith("標準レビュー機能の重要度の読み替え"))
        tool = ""
        rows = table_rows(section(RULES, "## 標準レビュー機能の重要度の読み替え"))
        for row in rows:
            tool = row[0] or tool
            level, rule = row[1].split("（")[0], row[2]
            with self.subTest(tool=tool, level=level):
                severities = re.findall(r"\*\*(Must|Should|Could)\*\*", rule)
                if level == "important":  # Should, and Must when it leads straight to a crash, data loss or security
                    condition = re.search(r"。(.*?)に直結するものは \*\*Must\*\*", rule).group(1)
                    self.assertEqual(severities, ["Should", "Must"])
                    self.assertIn(f"important → Should（{condition}に直結するなら Must）", conversion)
                elif level == "P1":  # Must (with its condition) or Should
                    condition = re.search(r"\*\*Must\*\*（([^）]*)）", rule).group(1)
                    self.assertEqual(severities, ["Must", "Should"])
                    self.assertIn(f"P1 → Must（{condition}）か Should", conversion)
                elif level.startswith("pre_existing"):
                    self.assertIn("「見つけた範囲外の問題」に載せる", rule)
                    self.assertIn("pre_existing → 「見つけた範囲外の問題」", conversion)
                elif "Copilot" in tool:
                    self.assertIn("付け直す", rule)
                    self.assertRegex(conversion, r"Copilot の `code-review` は、上の意味で付け直す")
                else:
                    self.assertEqual(len(severities), 1)
                    self.assertIn(f"{level} → {severities[0]}", conversion)
        self.assertEqual(len(rows), 8)  # a row added to the shared table needs a branch here and a line in build
        # what is left out: the order of unconfirmed Could and keeping what was left out
        report = next(b for b in bullets(stand_in) if b.startswith("報告の表示"))
        keeping = next(b for b in bullets(section(RULES, "### 件数・番号・控え")) if "控えて" in b)
        self.assertIn(keeping, report)
        self.assertRegex(report, r"省いた指摘にも番号を振る。省いた Could は未確認の Could の後ろに並ぶので、表示した番号は変わらない")

    def test_agents_get_the_guide_from_the_one_place(self):  # prompts carry a placeholder instead of a copy
        for name, prompts in (("review", 2), ("loop", 1)):  # review: viewpoints and peer AIs; loop: the fixer
            with self.subTest(skill=name):
                self.assertEqual(TEXT[name].count("<共通ファイルの「重要度ガイド」の表をそのまま入れる>"), prompts)
        stand_in = section(TEXT["build"], "### 指摘の決まり")
        meaning = next(b for b in bullets(stand_in) if b.startswith("重要度の意味"))
        self.assertRegex(meaning, r"`<重要度の意味>` に、いつもこの「重要度の意味」を入れる")
        self.assertEqual(TEXT["build"].replace(stand_in, "").count("\n<重要度の意味>\n"), 3)  # implementer, checker, fixer
        for heading in ("## Step 3 — 実装する（実装係）", "### 4-2. 仕様と照合する", "### 4-5. 直す（修正係かまとめ役）"):
            with self.subTest(prompt=heading):
                prompt = re.search(r"```\n(.*?)```", section(TEXT["build"], heading), re.S).group(1)
                self.assertRegex(prompt, r"次の重要度の意味で重要度を付ける:\n<重要度の意味>\n$")


class ReviewReportTest(unittest.TestCase):
    def setUp(self):
        self.step3 = between(TEXT["review"], "### Step 3 — レポートを統合する", "最後に1行で次の手を示す")
        self.template = re.search(r"```markdown\n(.*?)```", self.step3, re.S).group(1)

    def test_could_and_good_only_with_all(self):  # AC-3
        lines = self.template.splitlines()
        could = lines.index("## Could")
        self.assertIn("`--all` のときだけ", lines[could - 1])
        good = lines.index("## Good")
        folded = next(i for i, line in enumerate(lines) if line == FOLDED_LINE)
        self.assertGreater(folded, good)
        self.assertIn("`--all` が無いとき", lines[folded - 1])
        self.assertRegex(lines[folded - 1], r"番号付きの指摘のうち省いた Could と、省いた Good だけ")
        self.assertRegex(lines[folded - 1], r"未確認の Could があれば、先に `## Could` の節にそれだけを出す")
        self.assertIn("未確認の Could は数えない", lines[folded - 1])

    def test_numbered_rows_carry_a_severity(self):  # the rule: every row carries a severity
        numbered = [line for line in self.template.splitlines() if re.match(r"\d+\. ", line)]
        self.assertGreaterEqual(len(numbered), 3)
        for line in numbered:
            with self.subTest(line=line):
                self.assertRegex(line, r"^\d+\. \[(Must|Should|Could)\] \[[^\]]+\] ")
        for line in section(self.template, "## Good").splitlines():
            if line.startswith("- "):
                self.assertRegex(line, r"^- \[Good\] \[")
        self.assertRegex(section(TEXT["review"], "### 結果の扱い"), rf"`{SEVERITY} \[正確性/codex\] 未確認:")

    def test_duplicate_table_folds_could_rows(self):  # AC-3
        duplicates = section(self.template, "## 重複指摘")
        self.assertRegex(duplicates, r"Could の行は `--all` のときだけ出す[^\n]*「Could N件は省略（上の省略の件数に含む。`--all` で表示）」")

    def test_step3_folds_every_could_place(self):  # AC-3
        sentence = next(s for s in self.step3.split("。") if "`--all` が無ければ" in s)
        for place in ("Could と Good の節", "重複指摘の表の Could の行", "「見つけた範囲外の問題」の Could の行"):
            with self.subTest(place=place):
                self.assertIn(place, sentence)

    def test_by_expert_folds_once(self):  # AC-3 with --by-expert: one count line for the whole report
        # where the line goes is written once, in the shared file
        rows = table_rows(section(RULES, "### 省いた件数の1行の形"))
        place = next(row[0] for row in rows if "統合レポート" in row[0])
        self.assertRegex(place, r"`--by-expert`[^。]*各観点の節から Could と Good の行を省き、省いた分をまとめて数え、"
                                r"観点ごとの節の後（重複指摘の表の前）にレポートで1つだけ置く")
        self.assertIn("観点ごとには置かない", place)
        # review only points to that row
        sentence = next(s for s in sentences(self.step3) if "`--all` が無いときの省き方" in s)
        self.assertIn("共通ファイルの「省いた件数の1行の形」の統合レポートの行のとおり", sentence)
        self.assertLess(self.step3.index("`--by-expert`"), self.step3.index(sentence[:20]))
        for wording in ("観点ごとには置", "重複指摘の表の前", "1つだけ置", "観点ごとの節の後"):
            with self.subTest(wording=wording):
                self.assertNotIn(wording, TEXT["review"])

    def test_count_table_counts_every_severity(self):  # AC-3
        rows = table_rows(self.template.split("## Must")[0])
        self.assertEqual([row[0] for row in rows], ["Must", "Should", "Could", "Good"])
        self.assertIn("件数の表は、すべての重要度を数える", self.step3)


class OutOfScopeTest(unittest.TestCase):
    def test_report_rows_carry_a_severity(self):  # AC-4
        for name in ("review", "review-pr", "loop", "build"):
            body = section(TEXT[name], "## 見つけた範囲外の問題")
            items = [line for line in body.splitlines() if line.startswith("- ")]
            with self.subTest(skill=name):
                self.assertTrue(items)
                for line in items:
                    self.assertRegex(line, rf"^- {SEVERITY} ")

    def test_unconfirmed_rows_are_not_folded(self):  # the exception holds in every report that merges review's findings
        for name in ("review", "loop", "build"):
            with self.subTest(skill=name):
                self.assertRegex(section(TEXT[name], "## 見つけた範囲外の問題"),
                                 r"Could の行は `--all` のときだけ出す（未確認のものは省かない）")

    def test_viewpoints_and_peer_ais_return_a_severity(self):  # AC-4
        review = TEXT["review"]
        self.assertIn('"out_of_scope": ["[Must | Should | Could] path:line', review)
        peer = section(review, "## 範囲外")
        self.assertRegex(peer, r"(?m)^- \[<Must \| Should \| Could>\] <場所")
        self.assertIn("out_of_scope に返し、上の重要度（Must / Should / Could）を付ける", review)
        self.assertIn("「範囲外」に書き、上の重要度（Must / Should / Could）を付ける", review)

    def test_agents_return_a_severity(self):  # AC-4
        for name, key in (("loop", "outside"), ("loop", "unrelated"), ("build", "unrelated"), ("build", "outside")):
            with self.subTest(skill=name, key=key):
                self.assertRegex(TEXT[name], rf'"{key}": \["\[Must \| Should \| Could\] path:line')


class FoldedSectionsTest(unittest.TestCase):
    """Each report section that can hold Could rows shows them only with --all, and otherwise prints the count line."""

    SECTIONS = (
        ("review", "## 見つけた範囲外の問題", FOLDED_COULD),
        ("loop", "## 直さなかったもの", FOLDED_COULD),
        ("loop", "## 見つけた範囲外の問題", FOLDED_COULD),
        ("build", "## 直さなかったもの", FOLDED_COULD),
        ("build", "## 見つけた範囲外の問題", FOLDED_COULD),
        ("triage", "## 見つけた範囲外の問題", FOLDED_COULD),
        ("review-pr", "## 見つけた範囲外の問題", "範囲外の Could N件は投稿していません"),
    )

    def test_could_rows_only_with_all_and_a_count_line(self):
        for name, heading, folded in self.SECTIONS:
            body = section(TEXT[name], heading)
            with self.subTest(skill=name, section=heading):
                self.assertRegex(body, r"Could の(行|指摘)[^\n]*`--all` のときだけ")
                self.assertIn(folded, body)

    def test_unfixed_could_rows_are_marked(self):
        for name in ("loop", "build"):
            for row in table_rows(section(TEXT[name], "## 直さなかったもの")):
                if row[0] == "Could":
                    with self.subTest(skill=name, row=row[1]):
                        self.assertIn("`--all` のときだけ", row[2])

    def test_reports_without_good_do_not_count_it(self):  # loop, build and triage never list Good
        for name, heading in (("loop", "## 直さなかったもの"), ("loop", "## 見つけた範囲外の問題"),
                              ("build", "## 直さなかったもの"), ("build", "## 見つけた範囲外の問題"),
                              ("triage", "## 見つけた範囲外の問題")):
            with self.subTest(skill=name, section=heading):
                self.assertIn("Good は数えない", section(TEXT[name], heading))
        listing = template(TEXT["triage"], "一覧を表示する", "## Step 2")
        self.assertIn(FOLDED_COULD, listing)
        self.assertIn("数えない", listing)


class FixReportTest(unittest.TestCase):
    def test_fixed_and_unfixed_tables(self):  # AC-5
        for name in ("loop", "build"):
            with self.subTest(skill=name):
                fixed = table_rows(section(TEXT[name], "## 直したもの"))
                self.assertTrue(fixed)
                for row in fixed:
                    self.assertRegex(row[1], r"^\[(Must|Should|Could)\] \[[^\]]+\]$")
                unfixed = section(TEXT[name], "## 直さなかったもの")
                header = next(line for line in unfixed.splitlines() if line.startswith("|"))
                self.assertEqual(header, "| 重要度 | 内容 | 理由 |")
                for row in table_rows(unfixed):
                    self.assertIn(row[0], ("Must", "Should", "Could"))
        self.assertIn("`[<重要度>] [<観点 | チェック | 仕様>]`", TEXT["build"])
        self.assertIn("`[<重要度>] [<観点 | チェック>]`", TEXT["loop"])

    def test_unconfirmed_findings_are_not_fixed(self):  # decided: unconfirmed findings
        paragraphs = {
            "loop": next(p for p in section(TEXT["loop"], "### 2-3. 直すものを決める").split("\n\n")
                         if p.startswith("`review` が「未確認」を付けた指摘")),
            "build": next(b for b in bullets(section(TEXT["build"], "### 4-4. 直すものを決める"))
                          if b.startswith("`review` が「未確認」を付けた指摘")),
        }
        for name, paragraph in paragraphs.items():
            with self.subTest(skill=name):
                self.assertIn("重要度に関わらず直さず", paragraph)
                self.assertNotRegex(paragraph, r"だけは直|直す対象にし[、。]|直す対象にする")
        self.assertIn("まとめ役が確かめ直して、直す対象に戻すことはしない", paragraphs["build"])
        # the findings build cannot confirm itself are not fixed either
        own = next(b for b in bullets(section(TEXT["build"], "### 4-4. 直すものを決める"))
                   if b.startswith("「未確認」が付いていない指摘"))
        self.assertRegex(own, r"確かめられないものは[^。]*「未確認」を付け、[^。]*直さずに「直さなかったもの」に載せる")
        # the table of what to fix leaves them out by pointing to the paragraph, and nothing else fixes them:
        # a sentence about unconfirmed findings either says they are not fixed, or does not speak of fixing at all
        for name, deciding, fixing in (("build", "### 4-4. 直すものを決める", "### 4-5. 直す（修正係かまとめ役）"),
                                       ("loop", "### 2-3. 直すものを決める", "### 2-4. 直す（修正係かまとめ役）")):
            review_row = next(row for row in table_rows(section(TEXT[name], deciding)) if row[0] == "レビュー")
            with self.subTest(skill=name, row="レビュー"):
                self.assertIn("Must と Should（未確認を除く。下を参照）", review_row[1])
            for heading in (deciding, fixing):
                for sentence in sentences(section(TEXT[name], heading)):
                    with self.subTest(skill=name, sentence=sentence):
                        self.assertFalse(fixes_unconfirmed(sentence))
        # the check catches the ways an unconfirmed finding could slip back into fixing
        for sentence in ("未確認の Must は、まとめ役が場所を読めたら修正係に任せる",
                         "未確認の Must / Should も修正係に渡して直す",
                         "未確認の指摘は、確かめ直して直す対象に戻す"):
            with self.subTest(caught=sentence):
                self.assertTrue(fixes_unconfirmed(sentence))
        handling = section(TEXT["review"], "### 結果の扱い")
        self.assertNotIn("**Could** にする", handling)
        self.assertIn("返ってきた重要度のまま", handling)
        for name in ("build", "loop"):
            with self.subTest(skill=name):
                self.assertNotIn("**Could**", TEXT[name])
                self.assertRegex(TEXT[name], r"元の重要度のまま[^。]*「直さなかったもの」")
                self.assertRegex(TEXT[name], {"loop": r"共通ファイルの「表示の決まり」の例外",
                                              "build": r"「指摘の決まり」の報告の表示の例外"}[name])
                unfixed = section(TEXT[name], "## 直さなかったもの")
                row = next(row for row in table_rows(unfixed) if "未確認" in row[1])
                self.assertNotEqual(row[0], "Could")
                self.assertIn("`--all` が無くても出す", row[2])

    def test_checks_and_spec_mismatches_get_a_severity(self):  # AC-5, decided: severity of the comparison results
        self.assertIn("チェックの失敗は Must（今壊れているため）", TEXT["loop"])
        header = "| 出どころ | 重要度 |"
        rows = {row[0]: row[1] for row in table_rows(header + between(TEXT["build"], header, "\n\n"))}
        self.assertTrue(rows["チェックの失敗"].startswith("Must"))
        self.assertTrue(next(v for k, v in rows.items() if "`not_met`" in k and "`missing`" in k).startswith("Must"))
        out_of_scope = next(v for k, v in rows.items() if "`out_of_scope`" in k)
        self.assertIn("Must", out_of_scope)
        self.assertIn("Should", out_of_scope)
        policy = next(v for k, v in rows.items() if "`policy_mismatch`" in k)
        self.assertRegex(policy, r"振る舞い.*Must.*書き方.*Should")
        questions = next(v for k, v in rows.items() if "`spec_questions`" in k)
        self.assertIn("付けない", questions)

    def test_done_with_unconfirmed_findings_says_so(self):  # decided: state when unconfirmed findings remain
        state = "「完了（未確認の Must/Should が N件）」"
        for name, judging in (("loop", "### 2-3. 直すものを決める"), ("build", "### 4-4. 直すものを決める")):
            with self.subTest(skill=name, where="judging"):
                done = next(b for b in re.findall(r"(?ms)^\d+\. (\*\*完了\*\*.*?)(?=^\d+\. |\Z)", section(TEXT[name], judging)))
                self.assertRegex(done, r"直す対象が0件")
                self.assertRegex(done, rf"未確認の Must / Should が残っていれば[^。]*{state}")
            with self.subTest(skill=name, where="template"):
                lines = TEXT[name].splitlines()
                at = next(i for i, line in enumerate(lines) if line.startswith("**状態**:"))
                self.assertIn("| 完了（未確認の Must/Should が N件） |", lines[at])
            with self.subTest(skill=name, where="other states"):
                note = between(TEXT[name], lines[at], "**一緒に動かした AI**")
                self.assertRegex(note, r"完了以外の状態でも、未確認の Must / Should が残っていれば、同じ書き方で状態に件数を添える")
                self.assertIn("「上限に達したため停止（未確認の Must/Should が N件）」", note)

    def test_unconfirmed_findings_merge_across_rounds(self):  # decided: unconfirmed findings across rounds
        for name, heading in (("loop", "### 2-3. 直すものを決める"), ("build", "### 4-4. 直すものを決める")):
            with self.subTest(skill=name, where="deciding"):
                merging = [s for s in sentences(section(TEXT[name], heading)) if "周をまたいで" in s and "未確認" in s]
                self.assertEqual(len(merging), 1, merging)
                self.assertRegex(merging[0], r"同じ場所・同じ内容の未確認の指摘がまた出たら、「直さなかったもの」では1行にまとめる"
                                             r"（重要度が分かれたら高いほうにする）")
            with self.subTest(skill=name, where="state"):
                line = next(line for line in TEXT[name].splitlines() if line.startswith("（N は「直さなかったもの」"))
                self.assertIn("未確認の Must / Should の行数（周をまたいで同じ指摘を1行にまとめた後の数）", line)
                self.assertNotIn("件数", line.split("。")[0])

    def test_build_needs_review_0_8(self):  # decided: build's meaning for its agents (dev 0.7.0 needs review 0.8.0)
        body = section(TEXT["build"], "### 4-3. レビューする")
        self.assertRegex(body, r"`--all` も付けて呼ぶ[^\n]*\n[^\n]*`review` 0\.8\.0 以上を前提にする")
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertRegex(readme, r"`dev` 0\.7\.0 は `review` 0\.8\.0 以上を前提にします")

    def test_review_is_required_in_claude_code(self):  # decided: review as a dependency in Claude Code
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertRegex(readme, r"`review` を無効にしたり 0\.8\.0 より古いままにしたりすると、`dev` 全体（`spec`・`decompose` を含む）が読み込まれません"
                                 r"（理由は `claude plugin list` に出ます）")
        self.assertNotRegex(readme, r"`dev:build` は、`review:review` が入っていればそれを使って")
        self.assertRegex(readme, r"Claude Code では、マーケットプレイスから入れれば[^。]*`dev:build` はいつも `review:review` を使います")
        self.assertRegex(readme, r"Codex などでは、`review:review` が入っていればそれを使い、入っていなければ標準レビュー機能だけで")
        # build's path without review says it is for Codex and the like
        note = "Claude Code では、マーケットプレイスから入れれば依存により起きない。Codex などで `review` が入っていない"
        step1 = section(TEXT["build"], "## Step 1 — 仕様書を確認する")
        for where, body in (("Step 1", step1), ("4-3", section(TEXT["build"], "### 4-3. レビューする")),
                            ("report", between(TEXT["build"], "build だけが使う追加の値", "\n"))):
            with self.subTest(where=where):
                self.assertIn(note, "".join(line.strip() for line in body.splitlines()))
        self.assertRegex(section(TEXT["build"], "### 4-3. レビューする"),
                         r"`review` スキルが無い場合（Claude Code では、マーケットプレイスから入れれば依存により起きない。"
                         r"Codex などで `review` が入っていないとき）は")
        # --plugin-dir is not checked by Claude Code, so no sentence says the path never happens there
        self.assertNotIn("Claude Code では依存により起きない", TEXT["build"])
        self.assertNotIn("入っていないときだけ当たる", TEXT["build"])

    def test_build_checks_the_review_version(self):  # decided: the review version build needs
        claude = json.loads((ROOT / "plugins" / "dev" / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        self.assertIn({"name": "review", "version": ">=0.8.0"}, claude.get("dependencies", []))
        review = json.loads((ROOT / "plugins" / "review" / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(tuple(int(n) for n in review["version"].split(".")), (0, 8, 0))  # the range is met
        # Codex has no field for dependencies, so build checks the version there itself
        codex = json.loads((ROOT / "plugins" / "dev" / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8"))
        self.assertNotIn("dependencies", codex)
        step1 = section(TEXT["build"], "## Step 1 — 仕様書を確認する")
        check = next(b for b in bullets(step1) if b.startswith("`review` スキルの版を確かめる"))
        for pattern in (r"`review` スキルが無ければ確かめない",
                        r"SKILL\.md の場所を、スキルの一覧から得る",
                        r"SKILL\.md があるディレクトリの2つ上（`<ルート>/skills/review/SKILL\.md` の `<ルート>`）",
                        r"`\.codex-plugin/plugin\.json`[^。]*`\.claude-plugin/plugin\.json`[^。]*の `version` を読む",
                        r"`dependencies`（`review` の `>=0\.8\.0`）",
                        r"それ以外（`--plugin-dir`[^）]*）は、3 のとおりに聞く"):
            with self.subTest(pattern=pattern):
                self.assertRegex(check, pattern)
        raw = between(step1, "- `review` スキルの版を確かめる", "\n- ")
        items = dict(re.findall(r"(?ms)^  (\d)\. (.*?)(?=^  \S|\Z)", raw))
        self.assertEqual(sorted(items), ["1", "2", "3"])
        # 2: an older review stops the build
        self.assertRegex(items["2"], r"0\.8\.0 より古ければ、始める前に止めて")
        self.assertIn("終わる", items["2"])
        self.assertNotIn("続ける", items["2"])
        self.assertNotRegex(items["2"], r"進め|ただし|渡さずに")
        # 3: ask before starting; one recommendation, on going on after checking, with how to check
        self.assertRegex(items["3"], r"版を確かめられない[^。]*ときは、始める前に聞く")
        options = re.findall(r"「([^「」]*)」", items["3"])
        self.assertEqual(len(options), 2)
        self.assertEqual(items["3"].count("（推奨）"), 1)
        recommended = next(o for o in options if "（推奨）" in o)
        self.assertIn("確かめてから続ける", recommended)
        self.assertNotIn("中断", recommended)
        self.assertRegex(recommended, r"確かめ方: Claude Code は `claude plugin list`[^/]*Codex は[^/]*`review` の `\.codex-plugin/plugin\.json` の `version`")
        self.assertTrue(any(o.startswith("中断する") for o in options))
        # skipping 1–3 has one condition only: build's root is under the plugin location, which the cache variable can move
        skipping = [s for s in sentences(raw) if "省" in s]
        self.assertEqual(len(skipping), 1, skipping)
        self.assertRegex(skipping[0], r"`\$\{CLAUDE_PLUGIN_ROOT\}`）が、プラグインの置き場所（環境変数 `CLAUDE_CODE_PLUGIN_CACHE_DIR` "
                                      r"が設定されていればそこ、未設定なら `~/\.claude/plugins`）の下の`cache/` の中にある[^。]*"
                                      r"ときだけ、1〜3 を省く$")
        self.assertIn('`echo "$CLAUDE_CODE_PLUGIN_CACHE_DIR"` で確かめる', raw)
        self.assertNotIn("CLAUDE_CONFIG_DIR", TEXT["build"])  # the plugin location moves with the cache variable only
        self.assertRegex(section(TEXT["build"], "### 4-3. レビューする"), r"版は Step 1 で確かめる")

    def test_inner_review_runs_with_all(self):  # AC-6
        for name, heading in (("loop", "### 2-2. レビューする"), ("build", "### 4-3. レビューする")):
            with self.subTest(skill=name):
                self.assertIn("`--all` も付けて呼ぶ", section(TEXT[name], heading))
                self.assertNotRegex(section(TEXT[name], heading), r"`--all` は付けず|付けない")
                self.assertIn("Could の行は、このスキルに `--all` が付いたときだけ出す", TEXT[name])


class ReviewPrTest(unittest.TestCase):
    def test_review_pr_follows_the_rule(self):  # AC-7
        text = TEXT["review-pr"]
        for phrase in (
            "既定では、Could を行コメントにもまとめコメントにも投稿しない",
            "承認のときに Could をコメントとして付けるのも、Good をまとめコメントに書くのも、`--all` のときだけ",
            "前回投稿したスレッドを、重要度に関わらず",
            "投稿前の確認（Step 5）にも、省いた件数の1行を出す",
            "`--all` のときだけ、Could もコメントとして一緒に付ける",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)
        self.assertIn("解決済みでない各スレッドについて、重要度に関わらずすべて", section(text, "### 3-1. 前回の指摘が直ったか確認する"))

    def test_confirmation_lists_severities_and_folds_new_could(self):  # AC-7, decided: the form of the folded line
        confirm = template(TEXT["review-pr"], "## Step 5 — 投稿内容を見せて確認を取る", "## Step 6")
        new = confirm[confirm.index("[新しい指摘]"):confirm.index("[まとめコメント]")]
        self.assertNotRegex(new, r"\[Could\] ")
        folded = next(line for line in new.splitlines() if "省いたら" in line)
        self.assertIn(f"「{FOLDED_COULD}」", folded)
        self.assertRegex(folded, r"Good は[^。]*数えない")
        for line in new.splitlines():
            if re.match(r"\s+\d+\. ", line):
                with self.subTest(line=line):
                    self.assertRegex(line, r"^\s+\d+\. \[(Must|Should|Could)\] \[[^\]]+\] ")
        # the count covers the Could that are not posted, so it matches the count table rather than the listed lines
        self.assertRegex(new.splitlines()[0], r"\[新しい指摘\] \d+件（Must \d+・Should \d+・Could \d+")
        previous = confirm[confirm.index("[前回の指摘の確認]"):confirm.index("[新しい指摘]")]
        verdicts = [line for line in previous.splitlines() if re.match(r"\s+[✓△✗] ", line)]
        self.assertTrue(verdicts)
        for line in verdicts:
            with self.subTest(line=line):
                self.assertRegex(line, rf"[✓△✗] {SEVERITY} ")
        self.assertTrue(any("[Could]" in line for line in verdicts))  # previous threads are listed without --all too
        rule = section(TEXT["review-pr"], "## 表示の決まりの当て方")
        self.assertRegex(rule, r"(?m)^- 投稿前の確認（Step 5）にも、省いた件数の1行を出す$")
        self.assertNotRegex(rule, r"Could だけを数える")

    def test_summary_comment_follows_the_rule(self):  # AC-7, decided: review-pr count table and the folded line
        summary = template(TEXT["review-pr"], "まとめコメントのテンプレート", "### 前回の指摘への返信")
        header = next(line for line in summary.splitlines() if line.startswith("|"))
        self.assertEqual([c.strip() for c in header.strip("|").split("|")], ["Must", "Should", "Could"])
        good = next(line for line in summary.splitlines() if "Good" in line)
        self.assertIn("`--all` のときだけ", good)
        numbered, out_of_scope = summary.split("## 見つけた範囲外の問題")
        self.assertRegex(numbered, r"「Could N件は投稿していません」")
        self.assertNotIn("範囲外の Could", numbered)
        self.assertIn("「範囲外の Could N件は投稿していません」", out_of_scope)
        self.assertNotIn("（`--all` で表示）", summary)  # people reading the PR cannot pass --all
        self.assertNotRegex(summary, r"どれを直すか")  # the question is for the user, not for the PR's readers
        self.assertRegex(section(TEXT["review-pr"], "## Step 7 — 結果を伝える"), r"「見つけた範囲外の問題」[^。]*どれを直すかを聞く")
        unresolved = next(line for line in summary.splitlines() if "一部だけ・直っていない" in line)
        self.assertIn("[<重要度>]", unresolved)
        rule = section(TEXT["review-pr"], "## 表示の決まりの当て方")
        self.assertRegex(rule, r"判定の行[^。]*`--all` が無くても Could を含めてすべて出し")

    def test_step6_posts_only_must_and_should_by_default(self):  # AC-7
        post = section(TEXT["review-pr"], "### 行コメント付きのレビューを投稿する")
        self.assertIn("`--all` が無ければ Must と Should だけ", post)


class TriageTest(unittest.TestCase):
    def setUp(self):
        self.step1 = section(TEXT["triage"], "## Step 1 — 指摘を一覧化する")
        self.selection = bullets(between(self.step1, "**選び方の対象。**", "`review` のレポートの「見つけた範囲外の問題」"))

    def test_triage_targets_only_what_was_shown(self):  # AC-8, decided: how triage selects
        target = next(b for b in self.selection if b.startswith('空・"all"'))
        for word in ("重要度での選び方", "一覧", "に出ている指摘のうち、未確認でないものだけ"):
            with self.subTest(word=word):
                self.assertIn(word, target)
        self.assertIn("Step 3 で選ぶときも", between(self.step1, "**選び方の対象。**", "- 空"))
        step3 = between(TEXT["triage"], "## Step 3 — 調査結果を提示して選んでもらう", "## Step 4")
        self.assertRegex(step3, r'"all" や "Mustだけ"[^。]*「選び方の対象」')

    def test_unconfirmed_findings_only_by_number(self):  # decided: triage and unconfirmed findings
        self.assertTrue(any("未確認の指摘" in b and "番号で指したときだけ直す" in b for b in self.selection))
        listing = template(TEXT["triage"], "一覧を表示する", "## Step 2")
        self.assertRegex(listing, r"未確認:[^\n]*番号で指したときだけ")

    def test_one_rule_for_left_out_could(self):  # Should 4: one rule, so "Couldだけ" cannot get two answers
        omitted = [b for b in self.selection if "省いた Could" in b and "番号" in b and "選び方" in b]
        self.assertEqual(len(omitted), 1)
        self.assertIn("対象にならない", omitted[0])
        self.assertIn('"Couldだけ"', omitted[0])
        self.assertIn("直さずに", omitted[0])
        self.assertEqual(len([b for b in self.selection if '"Couldだけ"' in b]), 2)  # the target rule and this one
        self.assertNotRegex(self.step1, r"Could も含める")

    def test_saved_or_pasted_reports_need_a_new_review(self):  # AC-8
        self.assertRegex(self.step1, r"同じ会話[^。]*だけ")
        self.assertRegex(self.step1, r"貼り付けたレポート[^。]*`review --all`")

    def test_out_of_scope_paragraph_is_not_part_of_the_list(self):  # Markdown: a blank line ends the list
        self.assertRegex(self.step1, r"\n\n`review` のレポートの「見つけた範囲外の問題」")

    def test_triage_rows_carry_a_severity(self):  # AC-8 (the triage list follows the rule)
        listing = template(TEXT["triage"], "一覧を表示する", "## Step 2")
        rows = [line for line in listing.splitlines() if re.match(r"\s+\d+\. ", line)]
        self.assertTrue(rows)
        for line in rows:
            with self.subTest(line=line):
                self.assertRegex(line, r"^\s+\d+\. \[(Must|Should|Could)\] ")
        for heading in ("## 直した指摘", "## 直さなかった指摘"):
            with self.subTest(table=heading):
                body = section(TEXT["triage"], heading)
                self.assertEqual(next(line for line in body.splitlines() if line.startswith("|")).split("|")[2].strip(), "重要度")


class VersionTest(unittest.TestCase):
    def test_versions_are_bumped(self):  # AC-9 (test_repo checks that both manifests and the README agree)
        for plugin, minimum in (("review", (0, 8, 0)), ("dev", (0, 7, 0))):
            for manifest in (".claude-plugin", ".codex-plugin"):
                with self.subTest(plugin=plugin, manifest=manifest):
                    data = json.loads((ROOT / "plugins" / plugin / manifest / "plugin.json").read_text(encoding="utf-8"))
                    self.assertGreaterEqual(tuple(int(n) for n in data["version"].split(".")), minimum)

    def test_readme_describes_all(self):  # AC-9
        descriptions = {}
        plugin = None
        for line in (ROOT / "README.md").read_text(encoding="utf-8").splitlines():
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if not line.startswith("|") or len(cells) < 4 or not re.fullmatch(r"`[\w-]+`", cells[2]):
                continue
            named = re.fullmatch(r"\[([\w-]+)\]\(plugins/[\w-]+\)", cells[0])
            plugin = named.group(1) if named else plugin
            descriptions[(plugin, cells[2].strip("`"))] = "|".join(cells[3:])
        for key in (("review", "review"), ("review", "review-pr"), ("review", "loop"), ("review", "triage"),
                    ("dev", "build")):
            with self.subTest(skill=key):
                self.assertIn("`--all`", descriptions[key])
        self.assertIn("`plugins/review/references/findings.md`", descriptions[("review", "review")])


if __name__ == "__main__":
    unittest.main()
