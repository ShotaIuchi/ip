"""Checks that auto:task's documents define each rule once and point at it by name (docs/specs/2026-12-04-auto-task.md, AC-35).

The documents are the task skill's SKILL.md, every file of its references/, and the README's section on auto:task. They are
instructions for an AI, so these tests read them as text. The convention they hold the documents to:
- A rule is defined in one place, under an anchor: a heading, or a bold label at the start of a list item or paragraph
  (`**拾う条件**:`). Every other place that uses it names the anchor in 「」 and does not write its content again.
- 「X」 always names an anchor. With nothing before it, the anchor is in the same file. `<file>.md の「X」` (also
  `` `references/<file>.md` の ``, a Markdown link to the file, `SKILL.md の Step 2 の 7 の「X」`) points into that file,
  `` `tracker:issue` の ``, `` `review:loop` の `` and `` `review` の `` into that skill's SKILL.md, `運用ファイルの` into
  the tracker's tracker-format.md and `通知の` into result.md. A 「Y」 right after 「X」の, 「X」 or 「X」・ has X's file.
  Anchors are headings (also without a leading `3-3. ` or `Step 2 — `), bold labels at the start of a list item or
  paragraph, the first cell of a table row, and, inside code blocks, a line's leading `X: ` or `X = ` (the lines of the
  notice, the rules a prompt names). A literal string is written in backticks, not in 「」.
- `Step N`, `Step N の M` and `N-N` name SKILL.md's steps, the numbered items of a step and its sub-steps, which exist.

ReferenceTest checks the second and third: every 「X」 and every step number points at something that is there.
DefinitionTest checks the first for the rules where two copies have drifted apart before (the stop conditions, the
environment problem, the person's checkout mark, whether a ticket is stopped, what 「見る」 fetches, secret-like names,
the pick conditions) and for the rules of the same kind (the followed writers, bot output, hard-to-undo decisions, no
checks, push refusals, this skill's PR, the merge method, the notice for a PR waiting on a person, the dependencies).
Each rule has its anchor and a signature: the parts a copy would carry (the items of its list, its handling). Every unit
of text (a list item with its continuation lines, a paragraph, a table row, a code line) outside the definition may hold at
most the given number of them; a unit that holds more is a copy. A rule can also have a topic: then only units that
mention the topic are counted (the handling of the checkout mark is a copy only where the mark is named). It also checks
that every place that stops with one of the four stop conditions is listed in that condition's definition.
"""

from __future__ import annotations

import re
import unittest
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TASK = ROOT / "plugins" / "auto" / "skills" / "task"
REFERENCES = TASK / "references"
README_PATH = ROOT / "README.md"
AUTO_HEADING = "## 無人でチケットを PR にしてマージまで進める（`auto:task`）"

DOCS = {"SKILL.md": TASK / "SKILL.md", **{path.name: path for path in sorted(REFERENCES.glob("*.md"))}}
TEXTS = {name: path.read_text(encoding="utf-8") for name, path in DOCS.items()}
README = README_PATH.read_text(encoding="utf-8")
TEXTS["README"] = AUTO_HEADING + README.split(AUTO_HEADING, 1)[1].split("\n## ", 1)[0]
OFFSETS = {"README": README[:README.index(AUTO_HEADING)].count("\n")}  # the README's lines are counted from its section
SKILL = TEXTS["SKILL.md"]


def at(name: str, number: int) -> str:
    """A place for the messages: the document and its line number in the file."""
    return f"{name}:{number + OFFSETS.get(name, 0)}"

# where a qualifier points, besides the auto documents themselves
OTHER_FILES = {
    "`tracker:issue`": ROOT / "plugins" / "tracker" / "skills" / "issue" / "SKILL.md",
    "`review:loop`": ROOT / "plugins" / "review" / "skills" / "loop" / "SKILL.md",
    "`review`": ROOT / "plugins" / "review" / "skills" / "review" / "SKILL.md",
    "tracker-format.md": ROOT / "plugins" / "tracker" / "skills" / "setup" / "references" / "tracker-format.md",
    "unattended.md": ROOT / "plugins" / "tracker" / "skills" / "issue" / "references" / "unattended.md",
    "github-rest.md": ROOT / "plugins" / "tracker" / "skills" / "issue" / "references" / "github-rest.md",
    "README.md": README_PATH,
}
ALIASES = {"運用ファイル": "tracker-format.md", "通知": "result.md"}

QUALIFIER = re.compile(
    r"(?:\[(?P<link>[\w.-]+)\]\([^)]*\)"                      # [SKILL.md](plugins/auto/skills/task/SKILL.md)
    r"|`?(?:references/)?(?P<file>[\w-]+\.md)`?"               # git.md, `references/state.md`
    r"|(?P<skill>`[a-z]+(?::[a-z-]+)?`)"                       # `tracker:issue`, `review:loop`, `review`
    r"|(?P<alias>運用ファイル|通知))"
    r"(?: の (?:Step \d+|\d+-\d+)(?: の \d+)?)?"               # SKILL.md の Step 2 の 7
    r" ?の$")
CHAIN = re.compile(r"」(?:の|・)?$")
BRACKET = re.compile(r"「([^「」]+)」")
INLINE_CODE = re.compile(r"`[^`\n]*`")


def anchors(text: str) -> set[str]:
    """The anchors of a document: headings (also without a leading step number), bold labels at the start of a list item
    or paragraph, first cells of table rows, and leading `X: ` / `X = ` of lines inside code blocks."""
    found, fenced = set(), False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        heading = re.match(r"\s*#{1,6}\s+(.+?)\s*$", line)
        if heading:
            found.add(heading.group(1))
            found.add(re.sub(r"^(?:\d+-\d+\.\s*|Step \d+ — )", "", heading.group(1)))
        label = re.match(r"\s*(?:- |\d+\. )?\*\*(.+?)\*\*", line)
        if label:
            found.add(label.group(1).rstrip("。"))
        cell = re.match(r"\|\s*([^|]+?)\s*\|", line)
        if cell:
            found.add(cell.group(1))
        if fenced:
            name = re.match(r"\s*([^\s:=<>`][^:=<>`]*?)(?:: | = )", line)
            if name:
                found.add(name.group(1))
    return found


ANCHORS = {name: anchors(text) for name, text in TEXTS.items()}
ANCHORS.update({key: anchors(path.read_text(encoding="utf-8")) for key, path in OTHER_FILES.items()})
ANCHORS["SKILL"] = ANCHORS["SKILL.md"]


def target_of(match: re.Match) -> str:
    if match.group("link"):
        return match.group("link")
    if match.group("file"):
        return match.group("file")
    if match.group("skill"):
        return match.group("skill")
    return ALIASES[match.group("alias")]


def references(name: str, text: str):
    """Each 「X」 of a document with the document it points into: (line number, target, X)."""
    for number, line in enumerate(text.splitlines(), 1):
        bare = INLINE_CODE.sub(lambda m: "\0" * len(m.group(0)), line)  # 「」 inside inline code is not a reference
        previous = None
        for match in BRACKET.finditer(bare):
            before = line[:match.start()]
            qualified = QUALIFIER.search(before)
            if qualified:
                target = target_of(qualified)
            elif previous and CHAIN.search(before):
                target = previous
            else:
                target = name
            previous = target
            yield number, target, match.group(1)


def units(text: str) -> list[tuple[int, str]]:
    """The text cut into units: a list item with its indented continuation lines, a paragraph, a heading, a table row, a
    code line. Returns (first line number, text)."""
    found, current, start, fenced = [], [], 0, False

    def close():
        if current:
            found.append((start, "\n".join(current)))
        current.clear()

    for number, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("```"):
            close()
            fenced = not fenced
            continue
        if fenced:
            close()
            found.append((number, line))
            continue
        if not line.strip():
            close()
            continue
        if re.match(r"(?:- |\d+\. |\||#)", line) or not current:
            close()
            start = number
        current.append(line)
    close()
    return found


@dataclass
class Rule:
    name: str          # the rule, for the messages
    where: str         # the document that defines it
    anchor: str        # its heading or label there
    signature: tuple   # regular expressions: the parts a copy would carry
    limit: int = 1     # how many of them a unit elsewhere may hold
    topic: str = ""    # if set, only units that match it are counted
    homonyms: tuple = ()  # other documents with an anchor of the same name for another rule (pointed at with their file)


RULES = (
    Rule("拾う条件", "SKILL.md", "拾う条件",
         (r"担当が自分|自分の担当", r"未着手", r"`auto-stopped` (?:が|の)無", r"`origin` の Issue", r"止まったままでない", r"拾う基準の文に合う")),
    Rule("止める条件の一覧", "SKILL.md", "止める条件",
         (r"人の判断が要る", r"何を直すかが決まらない", r"直しても収まらない", r"PR とチケットが無人では続けられない"), limit=2),
    Rule("人の判断が要る", "SKILL.md", "人の判断が要る",
         (r"チケットの解釈・設計・実装", r"指摘どうしの食い違い", r"追跡に加えなかったファイルがある")),
    Rule("何を直すかが決まらない", "SKILL.md", "何を直すかが決まらない",
         (r"受け入れの基準が取れ", r"推奨案も立てられない", r"原因の箇所が見つからない", r"再現できない")),
    Rule("直しても収まらない", "SKILL.md", "直しても収まらない",
         (r"また失敗した", r"「push の回数」が3つ|3回 push", r"中身を理由に断られ", r"呼び直しが3回", r"直し方が行き来", r"同じ判断でまた止ま")),
    Rule("PR とチケットが無人では続けられない", "SKILL.md", "PR とチケットが無人では続けられない",
         (r"コンフリクト", r"マージせずに閉じ", r"作者が[^。]{0,30}食い違", r"ロックされている", r"読み返せない"), limit=2),
    Rule("環境の問題の扱い", "SKILL.md", "環境の問題",
         (r"止め方をせず", r"その操作に頼る処理", r"次の実行で続きから")),
    Rule("手元のチェックアウトの印が違ったとき", "prepare.md", "手元のチェックアウトの印",
         (r"その実行を終え", r"push しない|push せず", r"環境の問題として"), limit=0, topic=r"手元のチェックアウトの印"),
    Rule("止まっているかの判定", "SKILL.md", "再開",
         (r"最後に外した", r"従う書き手"), topic=r"外した記録|外した人"),
    Rule("「見る」で取るもの", "SKILL.md", "見る",
         (r"最後のページ", r"書き手ごと|accountType", r"状態・担当", r"編集した時刻", r"付けた・外した記録", r"`renamed`"), topic=r"「見る」"),
    Rule("秘密らしい名前の確かめとその例外", "git.md", "秘密らしい名前",
         (r"名前を挙げ", r"で止め|止める", r"`\.env`"), limit=0, topic=r"秘密らしい(?:もの|ファイル|として)|秘密らしい名前(?!」)"),
    Rule("従う書き手", "SKILL.md", "従う書き手",
         (r"書き込み権限", r"`--trusted-bots`", r"`atlassian`", r"報告者", r"1人でも従う書き手でなければ", r"顧客・アプリ|`customer`")),
    Rule("bot の出力に従うか", "state.md", "bot の出力に従うか",
         (r"呼びかけ", r"push (?:で|では)区切らない", r"引用", r"出力より前")),
    Rule("戻しにくい判断", "SKILL.md", "戻しにくい判断",
         (r"公開 API", r"保存するデータの形", r"共有の部品", r"周辺の(?:コード|設計)", r"データの移行", r"呼び出し側")),
    Rule("チェック無し", "checks.md", "チェックが無い",
         (r"1時間", r"head の1つ前", r"ベースの今の先頭", r"PR で走るチェックの定義")),
    Rule("push を断られたとき", "git.md", "断られたとき",
         (r"`fetch first`|先に進んでいた|新しいコミットがあれば", r"秘密らしい文字列", r"workflow を変える権限", r"pre-receive", r"大きさの上限"),
         homonyms=("github-pr.md",)),  # github-pr.md's is about the API's refusals; SKILL.md points at both with their files
    Rule("このスキルの PR", "SKILL.md", "このスキルの PR",
         (r"作者が自分", r"`claude/` で始まる", r"本文に印")),
    Rule("マージの方法", "SKILL.md", "マージの方法",
         (r"許されている方法が1つ", r"`squash` が許されている", r"`rebase` の順")),
    Rule("人の操作を待つ PR の知らせ", "SKILL.md", "人の操作を待つ PR の知らせ",
         (r"最後の push", r"印付きの PR のコメントで1回"), limit=0, topic=r"人の操作を待つ"),
    Rule("依存を入れる", "git.md", "依存を入れる",
         (r"clone の側", r"作業場所の中だけで", r"失敗したら環境の問題")),
)
STOP_NAMES = ("人の判断が要る", "何を直すかが決まらない", "直しても収まらない", "PR とチケットが無人では続けられない")


def region(where: str, anchor: str) -> tuple[int, int]:
    """The lines (first, last) of a rule's definition: the unit its label starts, or the section under its heading."""
    lines = TEXTS[where].splitlines()
    for number, line in enumerate(lines, 1):
        heading = re.match(r"(#{1,6})\s+(.+?)\s*$", line)
        if heading and anchor in (heading.group(2), re.sub(r"^(?:\d+-\d+\.\s*|Step \d+ — )", "", heading.group(2))):
            level = len(heading.group(1))
            end = next((n for n in range(number + 1, len(lines) + 1)
                        if re.match(rf"#{{1,{level}}}\s", lines[n - 1])), len(lines) + 1)
            return number, end - 1
    for start, text in units(TEXTS[where]):
        if re.match(rf"\s*(?:- |\d+\. )?\*\*{re.escape(anchor)}\*\*", text):
            return start, start + text.count("\n")
    raise AssertionError(f"{where} has no heading or label {anchor}")


def located(name: str, number: int) -> set[str]:
    """How a place in the documents is named: a reference file by its name; in SKILL.md by its sub-step (`3-3`), by its
    numbered item in a step (`Step 2 の 7`) and by its headings."""
    if name != "SKILL.md":
        return {name}
    lines, names, step, item, label = SKILL.splitlines(), set(), None, None, None
    for line in lines[:number]:
        heading = re.match(r"(#{2,3})\s+(.+?)\s*$", line)
        if heading:
            title, item, label = heading.group(2), None, None
            if heading.group(1) == "##":
                names = {title}
                found = re.match(r"Step (\d+)", title)
                step = found.group(1) if found else None
            else:
                names = {n for n in names if not re.match(r"\d+-\d+", n)} | {title}
                sub = re.match(r"(\d+-\d+)\.", title)
                if sub:
                    names.add(sub.group(1))
            continue
        numbered = re.match(r"(\d+)\. ", line)
        if numbered:
            item = numbered.group(1)
        elif line and not line.startswith(" "):
            item = None  # a paragraph or a list after the numbered items
        bold = re.match(r"(?:- )?\*\*(.+?)\*\*", line)
        if bold:
            label = bold.group(1)
        elif line and not line.startswith(" "):
            label = None
    places = set(names) | ({label} if label else set())
    if step and item:
        places.add(f"Step {step} の {item}")
    return places


class ReferenceTest(unittest.TestCase):
    def test_every_reference_has_its_target(self):
        missing = []
        for name, text in TEXTS.items():
            for number, target, anchor in references(name, text):
                if anchor not in ANCHORS.get(target, set()):
                    missing.append(f"{at(name, number)} 「{anchor}」 → {target}")
        self.assertEqual(missing, [], "references whose anchor is not there")

    def test_step_numbers_exist(self):
        steps = {m.group(1): m.group(0) for m in re.finditer(r"(?m)^## Step (\d+) — .+$", SKILL)}
        subs = set(re.findall(r"(?m)^### (\d+-\d+)\. ", SKILL))
        missing = []
        for name, text in TEXTS.items():
            fenced = False
            for number, line in enumerate(text.splitlines(), 1):
                if line.lstrip().startswith("```"):
                    fenced = not fenced
                if fenced:
                    continue  # commands and prompts: `[a-z0-9]` is not a step
                bare = INLINE_CODE.sub("", line)
                for match in re.finditer(r"Step (\d+)(?: の (\d+(?:・\d+)*))?", bare):
                    if match.group(1) not in steps:
                        missing.append(f"{at(name, number)} Step {match.group(1)}")
                        continue
                    if match.group(2):
                        body = SKILL.split(steps[match.group(1)], 1)[1].split("\n## ", 1)[0]
                        items = set(re.findall(r"(?m)^(\d+)\. ", body))
                        for item in match.group(2).split("・"):
                            if item not in items:
                                missing.append(f"{at(name, number)} Step {match.group(1)} の {item}")
                for match in re.finditer(r"(?<![\d-])(\d+-\d+)(?![\d-])", bare):
                    if match.group(1) not in subs and not re.match(r"\d+-\d+-", bare[match.start():]):
                        missing.append(f"{at(name, number)} {match.group(1)}")
        self.assertEqual(missing, [], "step numbers that are not there")


class DefinitionTest(unittest.TestCase):
    def test_each_rule_has_one_anchor(self):
        for rule in RULES:
            with self.subTest(rule=rule.name):
                region(rule.where, rule.anchor)  # it is there
                labels = [name for name, text in TEXTS.items()
                          for line in text.splitlines()
                          if re.match(rf"\s*(?:- |\d+\. )?\*\*{re.escape(rule.anchor)}\*\*", line)
                          or re.match(rf"#{{1,6}}\s+(?:\d+-\d+\.\s*|Step \d+ — )?{re.escape(rule.anchor)}\s*$", line)]
                self.assertEqual([name for name in labels if name not in rule.homonyms], [rule.where], "defined once, in its document")

    def test_no_copy_of_a_rule(self):
        for rule in RULES:
            try:
                first, last = region(rule.where, rule.anchor)
            except AssertionError:
                continue  # test_each_rule_has_one_anchor names it
            copies = []
            for name, text in TEXTS.items():
                for start, unit in units(text):
                    end = start + unit.count("\n")
                    if name == rule.where and first <= start and end <= last:
                        continue
                    if rule.topic and not re.search(rule.topic, unit):
                        continue
                    hits = [pattern for pattern in rule.signature if re.search(pattern, unit)]
                    if len(hits) > rule.limit:
                        copies.append(f"{at(name, start)} ({' / '.join(hits)})")
            with self.subTest(rule=rule.name):
                self.assertEqual(copies, [], f"{rule.name} is written again outside {rule.where} 「{rule.anchor}」")

    def test_every_stop_is_in_its_condition(self):
        definitions = {}
        for name in STOP_NAMES:
            first, last = region("SKILL.md", name)
            definitions[name] = SKILL.splitlines()[first - 1:last]
        names = "|".join(map(re.escape, STOP_NAMES))
        stop = re.compile(rf"「({names})」(?:で止め|として「止め方」|で止まる|に当たれば止め)|止め(?:る)?（(?:SKILL\.md の)?「({names})」")
        missing = []
        for name, text in TEXTS.items():
            if name == "README":
                continue
            for number, line in enumerate(text.splitlines(), 1):
                for match in stop.finditer(line):
                    condition = match.group(1) or match.group(2)
                    first, last = region("SKILL.md", condition)
                    if name == "SKILL.md" and first <= number <= last:
                        continue
                    definition = "\n".join(definitions[condition])
                    if not any(place in definition for place in located(name, number)):
                        missing.append(f"{at(name, number)} 「{condition}」 ({' / '.join(sorted(located(name, number)))})")
        self.assertEqual(missing, [], "places that stop with a condition its definition does not list")


if __name__ == "__main__":
    unittest.main()
