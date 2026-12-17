"""Checks that auto:task's documents define each rule once and point at it by name (docs/specs/2026-12-04-auto-task.md, AC-35;
docs/specs/2026-12-10-auto-setup.md, AC-2 and AC-13 for the settings and the notice's ways of sending).

The documents are the task skill's SKILL.md, every file of its references/, the setup skill's SKILL.md (which points into
the task skill's references for the settings' rules), and the README's section on auto:task. They are instructions for an
AI, so these tests read them as text. The convention they hold the documents to:
- A rule is defined in one place, under an anchor: a heading, or a bold label at the start of a list item or paragraph
  (`**拾う条件**:`). Every other place that uses it names the anchor in 「」 and does not write its content again.
- 「X」 always names an anchor (outside a skill's frontmatter). With nothing before it, the anchor is in the same file. `<file>.md の「X」` (also
  `` `references/<file>.md` の ``, a Markdown link to the file, `SKILL.md の Step 2 の 7 の「X」`) points into that file,
  `` `tracker:issue` の ``, `` `review:loop` の ``, `` `review` の `` and `` `auto:task` の `` into that skill's SKILL.md, `運用ファイルの` into
  the tracker's tracker-format.md and `通知の` into result.md. A 「Y」 right after 「X」の, 「X」 or 「X」・ has X's file.
  Anchors are headings (also without a leading `3-3. ` or `Step 2 — `), bold labels at the start of a list item or
  paragraph, the first cell of a table row, and, inside code blocks, a line's leading `X: ` or `X = ` (the lines of the
  notice, the rules a prompt names). A literal string is written in backticks, not in 「」.
- `Step N`, `Step N の M` and `N-N` name SKILL.md's steps, the numbered items of a step and its sub-steps, which exist (in the
  setup skill, its own steps).
- The references auto:team uses too put what changes by skill (values, and names of places in the other documents) in
  `<…>` placeholders, with a table of the cells of each skill at their top. These tests read them as auto:task (and auto:setup)
  read them: each placeholder with its auto:task cell (`skill_reading`). The tables' auto:team cells are checked as they are.

ReferenceTest checks the second and third: every 「X」 and every step number points at something that is there.
DefinitionTest checks the first for the rules where two copies have drifted apart before (the stop conditions, the
environment problem, the person's checkout mark, whether a ticket is stopped, what 「見る」 fetches, secret-like names,
the pick conditions) and for the rules of the same kind (the followed writers, bot output, hard-to-undo decisions, no
checks, push refusals, this skill's PR, the merge method, the notice for a PR waiting on a person, the dependencies, the
temporary files, and the settings' place, form, order and checks, the account the run acts as, the Webhook, the connector
and the text from outside in a notice). The README tells people three of them (2026-12-10-auto-setup.md AC-2, AC-12: the
settings' place, their order and the connector's check), so those three do not count it; for the rest it counts too.
Each rule has its anchor and a signature: the parts a copy would carry (the items of its list, its handling). Every unit
of text (a list item with its continuation lines, a paragraph, a table row, a code line) outside the definition may hold at
most the given number of them; a unit that holds more is a copy. A rule can also have a topic: then only units that
mention the topic are counted (the handling of the checkout mark is a copy only where the mark is named). It also checks
that every place that stops with one of the four stop conditions is listed in that condition's definition.
"""

from __future__ import annotations

import functools
import re
import unittest
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TASK = ROOT / "plugins" / "auto" / "skills" / "task"
REFERENCES = TASK / "references"
README_PATH = ROOT / "README.md"
AUTO_HEADING = "## 無人でチケットを PR にしてマージまで進める（`auto:task`）"

SETUP = ROOT / "plugins" / "auto" / "skills" / "setup" / "SKILL.md"
DOCS = {"SKILL.md": TASK / "SKILL.md", **{path.name: path for path in sorted(REFERENCES.glob("*.md"))}, "setup/SKILL.md": SETUP}
SKILL_VALUES_HEAD = "| 値 | `auto:task` | `auto:team` |"


def skill_table(text: str) -> tuple[str, str, str]:
    """A shared reference split around its table of the cells of each skill (at its top, before its first `##`):
    (the text before the table, the table, the text after it)."""
    preamble = text.split("\n## ", 1)[0]
    if SKILL_VALUES_HEAD not in preamble:
        raise AssertionError("no table of the values that change by skill at the top")
    before, rest = text.split(SKILL_VALUES_HEAD + "\n", 1)
    table, after = rest.split("\n\n", 1)
    return before, SKILL_VALUES_HEAD + "\n" + table + "\n\n", after


def skill_rows(text: str) -> dict[str, tuple[str, str]]:
    """The rows of the table, one per placeholder (docs/specs/2026-12-11-auto-team.md 決めた方針「共有する参照ファイル」):
    the `<…>` at the start of the first cell -> its `auto:task` and `auto:team` cells."""
    rows = {}
    for line in skill_table(text)[1].strip().splitlines()[2:]:
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        key = re.match(r"`(<[^`<>]+>)`", cells[0])
        if key is None or len(cells) != 3:
            raise AssertionError(f"a row that is not one placeholder and its two cells: {line}")
        rows[key.group(1)] = (cells[1], cells[2])
    return rows


def skill_reading(text: str, column: int) -> str:
    """A shared reference as one skill reads it (column 0: auto:task's and auto:setup's, 1: auto:team's): each placeholder outside
    the table with that skill's cell. A value (a cell of one code span) goes in where its placeholder is, inside code too; a name
    (any other cell) takes the place of the code span that holds its placeholder, and of the space after it when the name and
    the text that follows are Japanese (`<止め方: 環境>` とする -> SKILL.md の「環境の問題」とする). A value may hold another value's
    placeholder (`<新しいブランチ>` holds `<ブランチの接頭辞>`), which goes in with it. An empty cell (an argument one skill does not
    add, as its row says) puts nothing in: the placeholder goes, with the space before it (`git fetch <…> origin` -> `git fetch origin`)."""
    before, table, after = skill_table(text)
    rows = skill_rows(text)
    plain = {key: value.group(1) for key, cells in rows.items() if (value := re.fullmatch(r"`([^`]+)`", cells[column]))}
    values = {key: functools.reduce(lambda part, pair: part.replace(*pair), plain.items(), value) for key, value in plain.items()}
    for key, cells in rows.items():
        cell = cells[column]
        if key in values:
            before, after = (part.replace(key, values[key]) for part in (before, after))
            continue
        if not cell:
            before, after = (re.sub(rf" ?{re.escape(key)}", "", part) for part in (before, after))
            continue
        span = rf"`{re.escape(key)}`" + (r"(?: (?=[^\x00-\x7f]))?" if not cell[-1].isascii() else "")
        before, after = (re.sub(span, lambda _: cell, part) for part in (before, after))
    return before + table + after


def read_as_task(text: str) -> str:
    return skill_reading(text, 0) if SKILL_VALUES_HEAD in text.split("\n## ", 1)[0] else text


TEXTS = {name: read_as_task(path.read_text(encoding="utf-8")) for name, path in DOCS.items()}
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
    "`auto:task`": TASK / "SKILL.md",  # the setup skill names the task skill's arguments
    "tracker-format.md": ROOT / "plugins" / "tracker" / "skills" / "setup" / "references" / "tracker-format.md",
    "unattended.md": ROOT / "plugins" / "tracker" / "skills" / "issue" / "references" / "unattended.md",
    "github-rest.md": ROOT / "plugins" / "tracker" / "skills" / "issue" / "references" / "github-rest.md",
    "README.md": README_PATH,
    # docs/specs/2026-12-11-auto-team.md AC-6: the shared references' tables name auto:team's places for auto:task's
    "`auto:team`": TASK.parent / "team" / "SKILL.md",
    **{path.name: path for path in sorted((TASK.parent / "team" / "references").glob("*.md"))},
}
assert not set(OTHER_FILES) & set(DOCS), "auto:team's references are named like auto:task's"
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
# `review:loop` の「X」 points into the skill: its SKILL.md and the unattended rules it keeps in its references/
ANCHORS["`review:loop`"] |= anchors((ROOT / "plugins" / "review" / "skills" / "loop" / "references" / "unattended.md").read_text(encoding="utf-8"))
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
    """Each 「X」 of a document with the document it points into: (line number, target, X). A skill's frontmatter is left out:
    its description quotes what people say to start the skill."""
    lines = text.splitlines()
    body = lines.index("---", 1) + 1 if lines and lines[0] == "---" else 0
    for number, line in enumerate(lines, 1):
        if number <= body:
            continue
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
    readme: bool = True   # False: the README tells people this rule (2026-12-10-auto-setup.md AC-2, AC-12), so it is not a copy there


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
    # docs/specs/2026-12-11-auto-team.md 決めた方針「従う書き手」: moved out of SKILL.md, so that auto:team points at the same rule
    Rule("従う書き手", "writers.md", "従う書き手",
         (r"書き込み権限", r"`(?:--)?trusted-bots`", r"`atlassian`", r"報告者", r"1人でも従う書き手でなければ", r"顧客・アプリ|`customer`")),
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
    # the Webhook's variable is taken out of every command that runs the repository's code; the rest points at it
    Rule("Webhook の環境変数を渡さない", "git.md", "Webhook の環境変数を渡さない",
         (r"どの段の `slack-webhook-env`", r"送り方によらない", r"新しく足した操作が漏れる", r"その呼び出しの中だけで外す", r"名前の無い `unset` は zsh で失敗する",
          r"URL をそのコードに渡さず", r"引用符で囲まずに空白で並べた", r"一覧が空なら")),
    # docs/specs/2026-12-10-auto-setup.md 決めた方針「設定の決まりの置き場所」: settings.md defines them, the rest points at it.
    # 「README と書き写しの確かめ」: only the three rules AC-12 has the README tell (place, order, connector) leave it out.
    Rule("設定の置き場所", "settings.md", "置き場所",
         (r"~/\.config/ip-auto/config\.md", r"~/\.config/ip-auto/<host>", r"`origin` の URL から", r"リポジトリの中には置かない"), readme=False),
    Rule("設定ファイルの形", "settings.md", "ファイルの形",
         (r"`# auto:task の設定`", r"`- <項目>: <値>`", r"書かない項目は、?次の段に任せ", r"`pick`・`notify`・", r"1行1項目")),
    Rule("設定の優先順", "settings.md", "優先順",
         (r"引数 > 環境変数", r"リポジトリごと(?:の設定)? > PC 全体", r"段をまたいで", r"最初に見つかった値", r"空の環境変数",
          r"1つの段からまとめて取る", r"一番上の段から3つ", r"組が欠けている"),
         readme=False),
    Rule("設定の値の確かめ", "settings.md", "値の確かめ",
         (r"知らない項目", r"同じ項目が2回|重複", r"形の崩れた行", r"\[A-Z_\]\[A-Z0-9_\]\*", r"1以上の整数", r"`squash`・`merge`・`rebase`",
          r"知らない引数", r"同じ引数が2回", r"行の番号と項目の名前")),
    # 決めた方針「値の確かめ」: what looks like a URL is defined once, for the values' check and for the lines auto:setup is shown
    Rule("URL らしい値", "settings.md", "URL らしい値",
         (r"`://` か `hooks\.slack\.com`", r"大文字小文字を区別しない", r"`pick` も", r"スキームの無い")),
    # 決めた方針「Step 1 で分かる誤り」: when an error still lets the notice tell that the run stopped, in one place
    Rule("誤りがあるときの通知", "settings.md", "誤りがあるときの通知",
         (r"誤りの無い値", r"組を取った段とそれより上の段", r"値の無い項目も同じ範囲", r"すべての段を見る", r"組が欠けていれば決まらない", r"推し量って")),
    # 決めた方針「設定を読むスクリプト」: the script runs the rules; settings.md says how to call it and read what it says
    Rule("設定を読むスクリプト", "settings.md", "スクリプト",
         (r"settings\.sh' --", r"`'\\''`", r"10 は設定の誤り", r"11 は jq", r"`既定` の `value` は `null`", r"`from` は `引数`", r"呼び方の誤りの 2",
          r"`--draft <pc \| repo>` .*`--lines`|`--lines`.*`--draft")),
    Rule("動かすアカウント", "prepare.md", "動かすアカウント",
         (r"大文字小文字を区別せず", r"違えば環境の問題|環境の問題として、?その実行を終え")),
    Rule("Webhook で送る", "notify.md", "Webhook",
         (r"`slack-webhook-env` に書いた名前の環境変数", r"宛先と鍵を兼ね", r"`\{\"text\": ", r"jq の `env\.<", r"ワークスペースは確かめない",
          r"標準入力から渡す", r"`~/\.curlrc`", r"`https://hooks\.slack\.com/services/`")),
    Rule("コネクタで送る", "notify.md", "コネクタ",
         (r"`Organization Name`", r"完全に同じ", r"claude\.ai のアカウントに結び付", r"ワークスペースの ID を返さず"), readme=False),
    # what makes a notice's group usable, checked before sending; the callers point at it and say when they do it
    Rule("使えるかの確かめ", "notify.md", "使えるかの確かめ",
         (r"`slack-webhook-env` が組の中に無い", r"`slack-workspace` が組の中に無い", r"組織の名前が違う", r"確かめ直さず|読み直さない")),
    # 決めた方針「通知の文の中の外の文」: one rule in notify.md, both ways of sending point at it
    Rule("通知の文の中の外の文", "notify.md", "外の文",
         (r"`&amp;`", r"`＜`", r"`<!channel>`", r"見せかけのリンク", r"`@`・`\[`")),
    # a file for text from outside, never through the shell (PR, commit message, notice, the setup's draft)
    Rule("一時ファイル", "github-pr.md", "一時ファイル",
         (r"heredoc", r"ファイルを書くツール", r"`command rm", r"`<一時ファイルを作る>` で作")),
)
SHARED = ("settings.md", "notify.md")  # the references auto:setup reads whole besides auto:task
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
        """A step named with its skill (`auto:setup` の Step 6, `auto:task` は Step 1, SKILL.md の Step 1) is looked for in
        that skill; a bare one in the document's own skill. settings.md and notify.md are read by both skills, so each of
        their steps names its skill (a step after `・` takes the one before it)."""
        missing = []
        for name, text in TEXTS.items():
            fenced = False
            for number, line in enumerate(text.splitlines(), 1):
                if line.lstrip().startswith("```"):
                    fenced = not fenced
                if fenced:
                    continue  # commands and prompts: `[a-z0-9]` is not a step
                bare = INLINE_CODE.sub(lambda m: "\0" * len(m.group(0)), line)  # the line's positions kept
                skill = None
                for match in re.finditer(r"Step (\d+)(?: の (\d+(?:・\d+)*))?", bare):
                    before = line[:match.start()]
                    named = re.search(r"(`auto:(?:task|setup)`|SKILL\.md) [のは] $", before)
                    if named:
                        skill = named.group(1)
                    elif not before.endswith("・"):
                        skill = None
                    if skill is None and name in SHARED:
                        missing.append(f"{at(name, number)} Step {match.group(1)}: no skill named")
                        continue
                    setup = skill == "`auto:setup`" or (skill is None and name == "setup/SKILL.md")
                    own = TEXTS["setup/SKILL.md"] if setup else SKILL
                    steps = {m.group(1): m.group(0) for m in re.finditer(r"(?m)^## Step (\d+) — .+$", own)}
                    if match.group(1) not in steps:
                        missing.append(f"{at(name, number)} Step {match.group(1)}")
                        continue
                    if match.group(2):
                        body = own.split(steps[match.group(1)], 1)[1].split("\n## ", 1)[0]
                        items = set(re.findall(r"(?m)^(\d+)\. ", body))
                        for item in match.group(2).split("・"):
                            if item not in items:
                                missing.append(f"{at(name, number)} Step {match.group(1)} の {item}")
                subs = set(re.findall(r"(?m)^### (\d+-\d+)\. ", SKILL))  # only auto:task has sub-steps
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
                if name == "README" and not rule.readme:
                    continue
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



class EnvironmentListTest(unittest.TestCase):
    def test_one_list_of_what_prints_the_environment(self):  # the agents of auto:task, review and review:loop's fixer: the same commands
        lists = {}
        for name, path in (("subagents.md", REFERENCES / "subagents.md"),
                           ("review", ROOT / "plugins" / "review" / "skills" / "review" / "SKILL.md"),
                           ("loop", ROOT / "plugins" / "review" / "skills" / "loop" / "references" / "unattended.md")):
            found = re.findall(r"環境変数の値を一覧や全体で出す操作をしない（例: ([^（）\n]+)）", path.read_text(encoding="utf-8"))
            with self.subTest(where=name):
                self.assertEqual(len(found), 1, "written once in each, as one sentence")
            lists[name] = found[0] if found else None
        self.assertEqual(len(set(lists.values())), 1, lists)
        # the rule is what it does (prints the values, listed or whole), the examples only show it; they reach past bash's own
        # (zsh's typeset, the NUL-separated env, tracing, the process's own environment read as a file or by ps)
        examples = re.findall(r"`[^`]+`(?:/`[^`]+`)?|引数の無い `env`", lists["subagents.md"] or "")
        for word in ("`printenv`", "`env -0`", "引数の無い `env`", "`set`", "`export`", "`export -p`", "`declare -p`/`-x`", "`typeset -p`/`-x`",
                     "`compgen -e`", "`set -x`", "`set -o xtrace`", "`/proc/self/environ`", "`ps -E`", "`ps eww`"):
            with self.subTest(word=word):
                self.assertIn(word, examples)

if __name__ == "__main__":
    unittest.main()
