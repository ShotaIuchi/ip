"""Structural checks on the tracker plugin and the dev:decompose move onto it (AC-1 … AC-9),
on importing the operating rules from outside documents (docs/specs/2026-11-25-tracker-sources.md, "sources AC-1 … AC-7"),
on viewing tickets in a common shape (docs/specs/2026-11-25-tracker-view.md, "view AC-1 … AC-9"),
on choosing how a view is shown with display formats (docs/specs/2026-11-26-tracker-view-formats.md, "formats AC-1 … AC-9"),
on building artifact pages from HTML templates and two shared scripts (docs/specs/2026-11-26-tracker-view-templates.md,
"templates AC-1 … AC-9"), and on the unattended rules and the unattended GitHub reference that auto:task relies on
(docs/specs/2026-12-04-auto-task.md, "auto AC-12, AC-14, AC-16, AC-29, AC-31"), extended to auto:team
(docs/specs/2026-12-11-auto-team.md, "team AC-4, AC-41 … AC-43").

SKILL.md and the reference files are instructions for an AI, so these tests cannot run the skills, and they do not pin
the wording of the instructions. They confirm the manifests and versions, the frontmatter and the length limits, that
each reference file has a non-empty section for every common verb, that the operating-file format has the agreed
headings, that decompose carries no tool-specific operation, and that no file names a real project or asks for
credentials to be written down. For the sources, they confirm that every source kind has the agreed parts, that the
record table has the agreed columns, that setup and issue point at the import and the version check, and they run the
encoding of a GitHub file's path for the contents URL as written. For the view,
they confirm the view format's items, common fields, output kinds and reading order, that the default views are written
with those items, that each tool reference says how (or whether) a page can refetch it, and that the view skill names
the rules it must keep. For the formats, they confirm the format items, groups, kinds and update values, that the built-in
formats are written with those items, that views no longer carry how they are shown, and that the view skill chooses a
format from a list, can create one, and records pages per view and format. For the templates, they read render.js, runtime.js
and the HTML templates as text (no JavaScript is run): neither script puts values into HTML, together they use the agreed mcp
calls and the https check, every template carries the marks its type needs and no script other than the marker JSON and the
two scripts, the
built-in formats point at templates that exist, and the view skill copies a template and writes only the marker JSON.
For auto:task, they confirm that the unattended rules live in references/unattended.md with the cases that return a reason
instead of acting and work only in a session whose user prompt starts with `/auto:task`, that issue's SKILL.md points at it
from the write-confirmation rule, that 「見る」 fetches the label records, the description editors and the assignable people
only when the request asks for them, that the interactive github.md stays on `gh` as it was, and that the unattended
github-rest.md, which unattended.md points at, writes only the allowed operations through `gh api` on the repository's own
paths (no GraphQL, no `search/`, no `user`: the login comes in the request), its 「探す」 paging until it holds the issues asked
for (50 by default) or reaches the last page, run through jq on a page that holds pull requests too. Jira's 「探す」 warns that
`!=` misses an empty field.
For auto:team, they confirm that unattended.md holds the one list of entries (the copies in review:loop and dev are checked
against it in their own tests) and a table of what each caller may do unattended (auto:task's row as it was; auto:team's
without the assignee, body, title or a state move, its `auto-team` removal only for the reasons the request names, the same
reasons auto:team gives), and that github-rest.md adds the child, the dependency and the two reads they need, each run
through a stand-in `gh` that records the arguments the shell hands it, with its jq run on made-up issues.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TRACKER = ROOT / "plugins" / "tracker"
DEV = ROOT / "plugins" / "dev"
ISSUE_DIR = TRACKER / "skills" / "issue"
SETUP_DIR = TRACKER / "skills" / "setup"
VIEW_DIR = TRACKER / "skills" / "view"

ISSUE = ISSUE_DIR / "SKILL.md"
SETUP = SETUP_DIR / "SKILL.md"
UNATTENDED = ISSUE_DIR / "references" / "unattended.md"  # the rules for unattended callers, not a tool reference
GITHUB_REST = ISSUE_DIR / "references" / "github-rest.md"  # GitHub for unattended callers only, not a tool reference
TOOL_REFERENCES = sorted(p for p in (ISSUE_DIR / "references").glob("*.md") if p not in (UNATTENDED, GITHUB_REST))
GITHUB = ISSUE_DIR / "references" / "github.md"
FORMAT = SETUP_DIR / "references" / "tracker-format.md"
SOURCES = SETUP_DIR / "references" / "sources.md"
DECOMPOSE = DEV / "skills" / "decompose" / "SKILL.md"
VIEW = VIEW_DIR / "SKILL.md"
VIEW_FORMAT = VIEW_DIR / "references" / "view-format.md"
DEFAULT_VIEWS = VIEW_DIR / "references" / "default-views.md"
DISPLAY_FORMAT = VIEW_DIR / "references" / "display-format.md"
DEFAULT_FORMATS = VIEW_DIR / "references" / "default-formats.md"
TEMPLATES = VIEW_DIR / "templates"
RUNTIME = TEMPLATES / "runtime.js"
RENDER = TEMPLATES / "render.js"
SCRIPTS = [RENDER, RUNTIME]  # loaded in this order: render.js draws, runtime.js refetches and keeps the state
TEMPLATE_KINDS = {"表": TEMPLATES / "table.html", "カンバン": TEMPLATES / "kanban.html", "詳細": TEMPLATES / "detail.html"}
TEMPLATE_FILES = [*SCRIPTS, *TEMPLATE_KINDS.values()]
PERSONAL_TEMPLATES = "~/.config/ip-tracker/templates/"
VIEW_DOCS = [VIEW, VIEW_FORMAT, DEFAULT_VIEWS, DISPLAY_FORMAT, DEFAULT_FORMATS]
ALL_DOCS = [ISSUE, SETUP, *TOOL_REFERENCES, UNATTENDED, GITHUB_REST, FORMAT, SOURCES, DECOMPOSE, *VIEW_DOCS]

VERBS = ("探す", "見る", "作る", "子を作る", "更新", "状態を進める", "コメント", "依存を付ける", "工数を記録する")
FORMAT_HEADINGS = ("接続先", "状態の流れ", "課題の種類と必須項目", "テンプレート", "ラベルと命名", "工数", "代わりの決まり", "その他")
LINE_LIMITS = {ISSUE: 150, SETUP: 150, FORMAT: 115, SOURCES: 100, DECOMPOSE: 221,
               ISSUE_DIR / "references" / "jira.md": 110, ISSUE_DIR / "references" / "github.md": 110,
               # team AC-4: unattended.md grew by the list of entries, how an entry is compared (team AC-41), the table of callers and
               # what a turn is (team spec 決めた方針「当てはまる条件」 of 2026-12-16) (it was 50), and the canonical 「コマンドの形」 that the
               # unattended rules of review:loop, dev:spec and dev:build copy (the forms an unattended run under permission rules refuses;
               # 10 lines, added 2026-12-17 by the user's answer of 2026-12-15 that a limit goes up by the lines added), and in it the
               # coordinator's form for a command in a place without a `cd` (a `cd` stays for the caller's next calls; 2 lines, 2026-12-17)
               UNATTENDED: 68,
               # team AC-4, AC-43: github-rest.md grew by three operations and two reads (it was 60); the line for re-adding a child that
               # could not be put under its parent went with the respec of 2026-12-17 (決めた方針「GitHub の無人の操作」), and the limit stays
               # the spec's 81
               GITHUB_REST: 81,
               VIEW: 170, VIEW_FORMAT: 100, DEFAULT_VIEWS: 100, DISPLAY_FORMAT: 120, DEFAULT_FORMATS: 100,
               RUNTIME: 700, RENDER: 450, **{path: 150 for path in TEMPLATE_KINDS.values()}}
SOURCE_KINDS = ("Google Docs", "Gist", "GitHub のファイル", "Confluence", "URL")
SOURCE_PARTS = ("場所の書き方", "読み方", "版の印", "届かないとき")
SOURCE_COLUMNS = ("種類", "場所", "版の印", "受け持った見出し", "取り込んだ日")
VIEW_ITEMS = ("名前", "対象", "条件", "列", "並び")
OLD_VIEW_ITEMS = ("出し方", "まとめ方", "取り直す間隔")  # moved to the formats; an error in a view now
FORMAT_ITEMS = ("名前", "群", "型", "まとめ方", "更新", "テンプレート")
GROUPS = {"コンソール": ("表", "簡易一覧", "詳細"), "アーティファクト": ("表", "カンバン", "詳細")}
UPDATES = ("しない", "開いたとき", "<N>秒")
GROUPED_KINDS = ("表", "簡易一覧")  # the kinds that take まとめ方
DEFAULT_FORMATS_IN_ORDER = (("コンソール", "表"), ("コンソール", "状態ごとの表"), ("コンソール", "簡易一覧"), ("コンソール", "詳細"),
                            ("アーティファクト", "表"), ("アーティファクト", "カンバン"), ("アーティファクト", "自動更新の表"),
                            ("アーティファクト", "詳細"))
COMMON_FIELDS = ("キー", "タイトル", "状態", "担当", "種類", "ラベル", "更新日", "URL", "トラッカー")
DEFAULT_VIEW_NAMES = ("自分の担当", "進行中", "チケット詳細")
SPECIAL_VALUES = ("@自分", "@引数", "@完了", "@進行中")
PERSONAL_VIEWS = "~/.config/ip-tracker/views.md"
PERSONAL_FORMATS = "~/.config/ip-tracker/formats.md"
ARTIFACT_RECORD = "~/.config/ip-tracker/artifacts.json"
# The operations AC-7 names; the ones written in the reference files are added in the test.
DECOMPOSE_FORBIDDEN = {"gh issue create", "addSubIssue", "addBlockedBy", "createJiraIssue", "createJiraIssueLink",
                       "editJiraIssue", "getJiraIssue"}


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def load(path: Path) -> dict:
    return json.loads(read(path))


def frontmatter(text: str) -> str:
    match = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if match is None:
        raise AssertionError("no frontmatter")
    return match.group(1)


def sections(text: str, level: str) -> dict[str, str]:
    """Heading text -> body for headings of exactly `level`, ignoring lines inside fenced code blocks for headings."""
    result: dict[str, list[str]] = {}
    current: list[str] | None = None
    in_fence = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        elif not in_fence:
            match = re.match(rf"{level} (.+)$", line)
            if match:
                current = result.setdefault(match.group(1).strip(), [])
                continue
            if re.match(r"#{1,%d} " % len(level), line):
                current = None
                continue
        if current is not None:
            current.append(line)
    return {head: "\n".join(body) for head, body in result.items()}


def sections_parts(body: str) -> dict[str, str]:
    """`- **<part>**: ...` bullet (with its continuation lines) -> text, within one section of sources.md."""
    parts: dict[str, list[str]] = {}
    current: list[str] | None = None
    for line in body.splitlines():
        match = re.match(r"- \*\*(.+?)\*\*: ", line)
        if match:
            current = parts.setdefault(match.group(1), [])
        elif not line.startswith("  "):
            current = None
        if current is not None:
            current.append(line)
    return {part: "\n".join(lines) for part, lines in parts.items()}


def relative(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def jq_keys(body: str) -> set[str]:
    """The keys of the object the first `--jq '…{…}'` in `body` builds (`name` or `name: expression`)."""
    match = re.search(r"--jq '[^'{]*\{(.*?)\}'", body, re.S)
    if match is None:
        raise AssertionError("no --jq object")
    return object_keys(match.group(1))


def jq_issue_keys(command: str) -> set[str]:
    """The keys of each issue a listing command keeps: the `| {…}` that ends the `issues: [ … ]` its `--jq` builds."""
    match = re.search(r"--jq '[^']*issues: \[[^']*\| \{([^{}]*)\}\]\}'", command)
    if match is None:
        raise AssertionError("no issues list in the --jq")
    return object_keys(match.group(1))


def object_keys(inside: str) -> set[str]:
    """The keys of a jq object, given the text between its braces."""
    keys, depth, part = set(), 0, ""
    for char in inside + ",":
        depth += {"[": 1, "(": 1, "{": 1, "]": -1, ")": -1, "}": -1}.get(char, 0)
        if char == "," and depth == 0:
            keys.add(part.split(":", 1)[0].strip())
            part = ""
        else:
            part += char
    return keys


def code_commands(text: str) -> list[str]:
    """Commands in fenced code blocks, a command running on over `\\` line ends and over newlines inside single quotes."""
    found = []
    for block in re.findall(r"```[^\n]*\n(.*?)```", text, re.S):
        buffer = ""
        for line in re.sub(r"\\\n\s*", " ", block).splitlines():
            buffer = f"{buffer}\n{line}" if buffer else line.strip()
            if buffer.count("'") % 2 == 0:
                if buffer:
                    found.append(buffer)
                buffer = ""
    return found


class ManifestTest(unittest.TestCase):
    def test_tracker_manifests_and_marketplace(self):  # AC-1, sources AC-1
        for kind in (".claude-plugin", ".codex-plugin"):
            with self.subTest(kind=kind):
                manifest = load(TRACKER / kind / "plugin.json")
                self.assertEqual(manifest["name"], "tracker")
                # tracker reached 0.5.0 with external rule sources; later changes may raise it further
                version = tuple(int(part) for part in manifest["version"].split("."))
                self.assertGreaterEqual(version, (0, 5, 0))
        sources = {e["name"]: e["source"] for e in load(ROOT / ".claude-plugin" / "marketplace.json")["plugins"]}
        self.assertEqual(sources.get("tracker"), "./plugins/tracker")

    def test_versions_and_readme(self):  # AC-8, sources AC-1
        for kind in (".claude-plugin", ".codex-plugin"):
            with self.subTest(kind=kind):
                # dev moved decompose onto tracker in 0.4.0; later dev changes may raise it further
                version = tuple(int(part) for part in load(DEV / kind / "plugin.json")["version"].split("."))
                self.assertGreaterEqual(version, (0, 4, 0))
        readme = read(ROOT / "README.md")
        # test_repo checks that the README version equals the manifests
        self.assertRegex(readme, r"(?m)^\| \[dev\]\(plugins/dev\) \| \d+\.\d+\.\d+ \|")
        self.assertRegex(readme, r"(?m)^\| \[tracker\]\(plugins/tracker\) \| \d+\.\d+\.\d+ \|")
        for line in ("/plugin install tracker@ip", "codex plugin add tracker@ip", "copilot plugin install tracker@ip",
                     "claude plugin update tracker@ip"):
            with self.subTest(line=line):
                self.assertIn(line, readme)


class SkillDocumentTest(unittest.TestCase):
    def test_frontmatter(self):  # AC-2, view AC-2
        for path, name in ((ISSUE, "issue"), (SETUP, "setup"), (VIEW, "view")):
            with self.subTest(skill=name):
                front = frontmatter(read(path))
                self.assertRegex(front, rf"(?m)^name: {name}$")
                self.assertRegex(front, r"(?m)^argument-hint: \S")
                description = re.search(r"(?ms)^description: >\n(.*?)(?=^\S|\Z)", front)
                self.assertIsNotNone(description)
                self.assertRegex(description.group(1), r"「[^」]+」.*等で起動する")

    def test_line_limits(self):  # AC-2, sources AC-2 … AC-5, view AC-2 … AC-6
        for path, limit in LINE_LIMITS.items():
            with self.subTest(path=relative(path)):
                self.assertLessEqual(len(read(path).splitlines()), limit)


class ReferenceTest(unittest.TestCase):
    def test_tool_references_cover_every_verb(self):  # AC-3
        self.assertEqual({p.name for p in TOOL_REFERENCES}, {"jira.md", "github.md"})
        for path in TOOL_REFERENCES:
            heads = sections(read(path), "##")
            for head in ("共通", *VERBS, "運用を集める"):
                with self.subTest(path=path.name, head=head):
                    self.assertIn(head, heads)
                    self.assertTrue(heads[head].strip(), "section is empty")

    def test_format_headings(self):  # AC-4
        text = read(FORMAT)
        self.assertIn("置き場所と優先順", sections(text, "##"))
        self.assertIn("TRACKER.md", text)
        self.assertIn("~/.config/ip-tracker/<host>/<owner>/<repo>.md", text)
        self.assertIn("## トラッカー: <名前>", text)
        heads = sections(text, "###")
        for head in FORMAT_HEADINGS:
            with self.subTest(head=head):
                self.assertIn(head, heads)
                self.assertIn(f"### {head}", text.split("## 各見出しに書くこと")[0], "missing from the overall shape")

    def test_no_real_project_values(self):  # AC-3
        real_value = re.compile(
            r"\b(?!<)[\w-]+\.atlassian\.net"         # a real Jira site (placeholders are <site>.atlassian.net)
            r"|github\.com/(?!<)[\w.-]+"              # a real GitHub owner
            r"|\b[A-Z][A-Z0-9]+-\d+\b"                 # a real issue key
        )
        for path in [*TOOL_REFERENCES, UNATTENDED, GITHUB_REST, FORMAT, SOURCES, *VIEW_DOCS, *TEMPLATE_FILES]:  # view AC-8, templates AC-8
            for number, line in enumerate(read(path).splitlines(), 1):
                with self.subTest(path=relative(path), line=number):
                    self.assertIsNone(real_value.search(line.replace("<site>.atlassian.net", "")), line)


def write_operations(text: str) -> set[str]:
    """The writes the code blocks of a tool reference run: each `-X <method> '<path>'` that is not a read, the endpoint after
    the issue in that path (`/sub_issues`, `/dependencies/blocked_by` …), and `gh api graphql`."""
    found = set()
    for command in code_commands(text):
        if re.match(r"gh api graphql\b", command):
            found.add("gh api graphql")
        for method, path in re.findall(r"-X (POST|PATCH|PUT|DELETE) '([^']+)'", command):
            found.add(f"-X {method} '{path}'")
            found.update(re.findall(r"issues/<[^>]+>(/[a-z_/]+)$", path))
    return found


class DecomposeTest(unittest.TestCase):
    def test_no_tool_operations(self):  # AC-7
        operations = set(DECOMPOSE_FORBIDDEN)
        for path in TOOL_REFERENCES:
            operations |= set(re.findall(r"`([a-z]+[A-Z]\w+)`", read(path)))  # MCP operations and GraphQL mutations
            operations |= set(re.findall(r"`(gh (?:issue|api|project|label) \w+)", read(path)))
        # the unattended GitHub reference writes through REST: its writes are tool operations decompose must not carry either
        written = write_operations(read(GITHUB_REST))
        for operation in ("-X POST 'repos/<owner>/<repo>/issues/<N>/comments'", "-X PATCH 'repos/<owner>/<repo>/issues/<N>'"):
            with self.subTest(collected=operation):
                self.assertIn(operation, written)
        operations |= written
        text = read(DECOMPOSE)
        for operation in sorted(operations):
            with self.subTest(operation=operation):
                self.assertNotIn(operation, text)

    def test_uses_tracker_issue(self):  # AC-7
        text = read(DECOMPOSE)
        self.assertIn("tracker:issue", text)
        self.assertIn("tracker@ip", text)
        for head in ("Step 3", "Step 4", "Step 5"):
            with self.subTest(head=head):
                self.assertRegex(text, rf"(?m)^## {head} ")


class CredentialTest(unittest.TestCase):
    def test_no_instruction_to_write_credentials(self):  # AC-9, sources AC-6, view AC-8, templates AC-8
        credential = re.compile(r"トークン|API ?キー|パスワード|認証情報|資格情報|クッキー|token|api[_ ]?key|password|secret"
                                r"|credential|cookie", re.I)
        refusal = re.compile(r"書かない|書かせない")
        for path in [*ALL_DOCS, *TEMPLATE_FILES]:
            for number, line in enumerate(read(path).splitlines(), 1):
                if credential.search(line):
                    with self.subTest(path=relative(path), line=number):
                        self.assertRegex(line, refusal)

    def test_sources_send_no_credentials(self):  # sources AC-6 (the shared rule may live in 「共通」 and be referenced)
        heads = sections(read(SOURCES), "##")
        self.assertTrue(any("認証情報" in line and "付けない" in line for line in heads["共通"].splitlines()))
        url = heads["URL"]
        self.assertIn("「共通」", url)
        at_lines = [line for line in sections_parts(url)["場所の書き方"].splitlines() if "@" in line]
        self.assertTrue(at_lines, "URL with user info is not mentioned")
        for line in at_lines:
            with self.subTest(line=line):
                self.assertRegex(line, r"受け付けない|受け付けず", "URL with user info is not refused")
        commands = re.findall(r"`(curl [^`]+)`", url)
        self.assertTrue(commands)
        for command in commands:
            with self.subTest(command=command):
                self.assertNotRegex(command, r"(?:^|\s)-[A-Za-z]*[ub][A-Za-z]*(?:\s|$)|--user\b|--cookie\b|Authorization")


class SourcesTest(unittest.TestCase):
    def test_every_kind_has_its_parts(self):  # sources AC-2
        heads = sections(read(SOURCES), "##")
        for kind in SOURCE_KINDS:
            for part in SOURCE_PARTS:
                with self.subTest(kind=kind, part=part):
                    self.assertIn(kind, heads)
                    self.assertRegex(heads[kind], rf"\*\*{part}\*\*: \S")

    def test_shared_import_rules_live_in_sources(self):  # sources AC-4, AC-5 (one place for the import rules)
        heads = sections(read(SOURCES), "##")
        self.assertIn("写し方と取り込み直し", heads)
        for path in (SETUP, ISSUE):
            with self.subTest(path=relative(path)):
                self.assertIn("「写し方と取り込み直し」", read(path))

    def test_referenced_paths_exist(self):  # sources AC-2, AC-5
        self.assertIn("../setup/references/sources.md", read(ISSUE))
        self.assertIn("references/sources.md", read(SETUP))
        for target in re.findall(r"`(\.\./[\w./-]+\.md)`", read(SOURCES)):
            with self.subTest(target=target):
                self.assertTrue((SOURCES.parent / target).resolve().is_file())

    def test_format_records_sources(self):  # sources AC-3
        text = read(FORMAT)
        self.assertIn("取り込み元", sections(text, "##"))
        shape = text.split("## 各見出しに書くこと")[0]
        self.assertIn("## 取り込み元", shape)
        header = "| " + " | ".join(SOURCE_COLUMNS) + " |"
        self.assertIn(header, shape)
        self.assertIn("取り込", sections(text, "##")["中の文の扱い"])

    def test_setup_imports(self):  # sources AC-4
        text = read(SETUP)
        self.assertRegex(frontmatter(text), r"(?m)^argument-hint: .*--from")
        self.assertNotRegex(text, r"取り込みはしない")
        steps = {head: body for head, body in sections(text, "##").items() if head.startswith("Step")}
        importing = [body for body in steps.values() if "sources.md" in body]
        self.assertTrue(importing, "no step imports from a source")
        # The re-import scope lives once in sources.md; setup refers to it.
        self.assertIn("「写し方と取り込み直し」", "\n".join(importing))
        self.assertIn("受け持った見出しだけ", sections(read(SOURCES), "##")["写し方と取り込み直し"])
        self.assertTrue(any("差分" in head + body and "確認" in head + body for head, body in steps.items()))

    def test_issue_checks_versions_first(self):  # sources AC-5
        text = read(ISSUE)
        step1 = next(body for head, body in sections(text, "##").items() if head.startswith("Step 1 "))
        for word in ("## 取り込み元", "版の印", "差分", "断られたら", "届かなければ", "同じ会話"):
            with self.subTest(word=word):
                self.assertIn(word, step1)

    def test_locations_are_checked_before_use(self):  # PR-edited locations: shape check and the hosts `gh` may log in to
        check = sections_parts(sections(read(SOURCES), "##")["共通"]).get("場所の確かめ", "")
        self.assertTrue(check, "「共通」 has no 場所の確かめ")
        self.assertIn("origin", check)
        self.assertIn("--hostname", check)
        step1 = next(body for head, body in sections(read(ISSUE), "##").items() if head.startswith("Step 1 "))
        self.assertIn("場所の確かめ", step1)
        self.assertIn("「共通」", step1)

    def test_version_marks_carry_their_kind(self):  # decided: the mark kind is fixed at import and compared like for like
        heads = sections(read(SOURCES), "##")
        for prefix in ("etag:", "version:", "sha256:"):
            with self.subTest(prefix=prefix):
                self.assertIn(f"`{prefix}`", sections_parts(heads["共通"])["版の印"])
        mark = re.compile(r"`([a-z0-9]+):")
        shared = set(mark.findall(sections_parts(heads["共通"])["版の印"]))
        used = set()
        for kind in SOURCE_KINDS:
            with self.subTest(kind=kind):
                prefixes = set(mark.findall(sections_parts(heads[kind])["版の印"]))
                self.assertTrue(prefixes)
                used |= prefixes
        self.assertEqual(shared, used, "the mark kinds in 「共通」 and in each kind's section differ")
        self.assertTrue({"etag", "sha256"} <= set(mark.findall(sections_parts(heads["URL"])["版の印"])))

    def test_sha256_is_described_once(self):  # decided: one place for the body hash
        heads = sections(read(SOURCES), "##")
        self.assertIn("shasum", heads["共通"])
        for kind in SOURCE_KINDS:
            with self.subTest(kind=kind):
                self.assertNotIn("shasum", heads[kind])

    def test_secret_gist_stays_out_of_the_repository(self):  # decided: secret Gist
        gist = sections(read(SOURCES), "##")["Gist"]
        self.assertIn(".public", gist)
        self.assertIn("個人の置き場所", gist)
        step1 = next(body for head, body in sections(read(SETUP), "##").items() if head.startswith("Step 1 "))
        self.assertIn("Gist", step1)

    def test_url_fetch_follows_redirects_safely(self):  # URL: follow https redirects only, no HEAD, bounded wait
        url = sections(read(SOURCES), "##")["URL"]
        commands = re.findall(r"`(curl [^`]+)`", url)
        self.assertTrue(commands)
        for command in commands:
            with self.subTest(command=command):
                self.assertTrue(command.startswith("curl -q "), "-q (skip ~/.curlrc) must be the first argument")
                for option in (" -L ", "--fail", " -D ", "--proto '=https'", "--proto-redir '=https'", "--max-time",
                               "%{url_effective}"):
                    self.assertIn(option, command)
                self.assertNotRegex(command, r" -\w*I\b| --head\b")

    def test_github_query_values_are_passed_as_fields(self):  # GitHub file: no hand-built query strings
        github = sections(read(SOURCES), "##")["GitHub のファイル"]
        self.assertNotRegex(github, r"`gh api [^`]*\?")
        self.assertRegex(github, r"-f ref=")
        self.assertRegex(github, r"-f path=")

    def test_gh_api_with_fields_is_a_get(self):  # read only: `gh api` turns `-f` into a POST unless `-X GET` is given
        commands = re.findall(r"`(gh api [^`]+)`", read(SOURCES))
        self.assertTrue(commands)
        for command in commands:
            if re.search(r"\s-f\s", command):
                with self.subTest(command=command):
                    self.assertIn("-X GET", command)

    def test_github_path_is_encoded_for_the_contents_url(self):  # GitHub file: the path goes into the URL encoded, the -f values raw
        reading = sections_parts(sections(read(SOURCES), "##")["GitHub のファイル"])["読み方"]
        self.assertIn("'repos/<owner>/<repo>/contents/<URL エンコードしたパス>'", reading)
        self.assertIn("env HOME=/dev/null jq -rn --arg v '<パス>' '$v|split(\"/\")|map(@uri|", reading)
        mark = sections_parts(sections(read(SOURCES), "##")["GitHub のファイル"])["版の印"]
        self.assertIn("-f path='<パス>'", mark)

    @unittest.skipUnless(shutil.which("bash") and shutil.which("jq"), "bash か jq が無い")
    def test_github_path_encoding_runs_as_written(self):  # each part as a strict encoder gives it, "/" kept, on every jq and ~/.jq
        reading = sections_parts(sections(read(SOURCES), "##")["GitHub のファイル"])["読み方"]
        (command,) = re.findall(r"`((?:env \S+ )?jq -rn [^`]+)`", reading)  # the prefix is checked above; here the run shows it matters
        self.assertNotIn("'", command.split(" '", 2)[2][:-1], "a `'` inside the program closes its quotes")
        values = ("a/b c/it's (x)!*/日本.md", "README.md", "docs/運用.md", "(it's)!*", "x#y?z&w/100%",
                  "~_.-/a+b=c;d,e@f:g$h", "dir//x", "")
        with tempfile.TemporaryDirectory() as home:
            # a person's ~/.jq that redefines the builtins the program uses: the command must not read it
            Path(home, ".jq").write_text('def explode: []; def implode: "x"; def tostring: "x"; def add: "bent"; '
                                         'def map(f): [.[] | "bent"]; def split($s): ["bent"]; def join($s): "bent";\n', encoding="utf-8")
            env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": home}

            def run(line: str, value: str) -> str:
                filled = line.replace("<パス>", value.replace("'", "'\\''"))
                done = subprocess.run(["bash", "-c", filled], env=env, capture_output=True, text=True, encoding="utf-8")
                self.assertEqual(done.returncode, 0, done.stderr)
                return done.stdout

            for value in values:
                strict = "/".join(urllib.parse.quote(part, safe="") for part in value.split("/"))
                with self.subTest(encode=value):
                    encoded = run(command, value)
                    self.assertEqual(encoded, strict + "\n")
                    self.assertRegex(encoded[:-1], r"\A(?:[A-Za-z0-9._~/-]|%[0-9A-F]{2})*\Z", "only unreserved letters, %XX and /")
                    self.assertEqual(encoded.count("/"), value.count("/"), "every / is kept")
                    self.assertEqual(urllib.parse.unquote(encoded[:-1]), value)
                with self.subTest(encode_after_jq_1_6=value):
                    # jq 1.5 and 1.6 keep `A-Za-z0-9-_.!~*'()`: put that in for the `@uri` this jq runs
                    old = "/".join(urllib.parse.quote(part, safe="!*'()") for part in value.split("/"))
                    self.assertEqual(command.count("map(@uri|"), 1)
                    self.assertEqual(run(command.replace("map(@uri|", "map("), old), strict + "\n")

    def test_tracker_names_fit_the_record(self):  # decided: `<tracker name> / <heading>` in 受け持った見出し
        text = read(FORMAT)
        self.assertTrue(any(all(f"`{c}`" in line for c in "/、|") and "使わない" in line for line in text.splitlines()))
        self.assertRegex(sections(text, "##")["取り込み元"], r"名前を変え")


def view_item_lines(body: str) -> list[tuple[str, str]]:
    """`- **<item>**: <value>` lines of one view, in order (duplicates kept)."""
    return [(item, value.strip()) for item, value in re.findall(r"(?m)^- \*\*(.+?)\*\*: (.+)$", body)]


def view_items(body: str) -> dict[str, str]:
    """`- **<item>**: <value>` lines of one view -> value."""
    return dict(view_item_lines(body))


def comparators() -> list[str]:
    """The comparators view-format.md allows, from its line 「比べ方は次のどれか: …」."""
    line = next(line for line in sections(read(VIEW_FORMAT), "##")["条件の書き方"].splitlines() if line.startswith("比べ方は"))
    return re.findall(r"`([^`]+)`", line)


def common_field_sources(body: str) -> dict[str, list[str]]:
    """「共通の項目（`tracker:view`）: <field> ← `<name>`・`<name>`、…」 in a tool reference -> field -> tool names."""
    line = next(line for line in body.splitlines() if line.startswith("共通の項目"))
    pairs = re.findall(rf"({'|'.join(COMMON_FIELDS)}) ← ((?:`\w+`・?)+)", line.split(": ", 1)[1])
    return {field: re.findall(r"`(\w+)`", names) for field, names in pairs}


def listed(value: str) -> list[str]:
    return [part.strip() for part in value.split("、") if part.strip()]


def table_rows(body: str) -> list[str]:
    """First cells of a Markdown table's body rows (the header and the separator are skipped)."""
    rows = [line for line in body.splitlines() if line.startswith("| ")]
    return [row.split("|")[1].strip() for row in rows[1:] if not row.startswith("|---")]


def ordered_sections(text: str) -> list[tuple[str, str]]:
    """`## <heading>` -> body, in order and keeping repeated headings (the built-in formats reuse names across groups)."""
    parts = re.split(r"(?m)^## (.+)$", text)
    return [(parts[i].strip(), parts[i + 1]) for i in range(1, len(parts), 2)]


def steps_of(text: str) -> dict[str, str]:
    """`## Step <n> — <title>` -> body, keyed by the title."""
    return {head.split(" — ", 1)[1]: body for head, body in sections(text, "##").items() if head.startswith("Step")}


def assert_format_name(case: unittest.TestCase, name: str) -> None:
    """A format name follows the rule in display-format.md: one line, no `/`, not starting with `[組み込み]`, not `新規作成`."""
    case.assertTrue(name.strip(), "an empty format name")
    case.assertNotEqual(name.strip(), "新規作成")
    case.assertNotIn("\n", name)
    case.assertNotIn("/", name)
    case.assertFalse(name.startswith("[組み込み]"), name)


def assert_format(case: unittest.TestCase, body: str) -> None:
    """One format is written with the items and values of display-format.md."""
    lines = view_item_lines(body)
    names = [item for item, _ in lines]
    case.assertEqual(len(names), len(set(names)), f"an item is written twice: {names}")
    items = dict(lines)
    case.assertTrue(set(items) <= set(FORMAT_ITEMS) - {"名前"}, set(items))
    case.assertIn(items.get("群"), GROUPS)
    kind = items.get("型", "表")
    case.assertIn(kind, GROUPS[items["群"]])
    if "まとめ方" in items:
        case.assertIn(kind, GROUPED_KINDS, "まとめ方 on a kind that does not take it")
        case.assertIn(items["まとめ方"], ("なし", *COMMON_FIELDS))
    if "テンプレート" in items:  # templates AC-4: a built-in template of the same kind, or a personal one
        case.assertEqual(items["群"], "アーティファクト", "テンプレート outside the artifact group")
        template = items["テンプレート"]
        if not template.startswith(PERSONAL_TEMPLATES):
            case.assertEqual(VIEW_DIR / template, TEMPLATE_KINDS[kind], template)
    if "更新" in items:
        case.assertEqual(items["群"], "アーティファクト", "更新 outside the artifact group")
        update = items["更新"]
        if update not in ("しない", "開いたとき"):
            seconds = re.fullmatch(r"(\d+)秒", update)
            case.assertIsNotNone(seconds, update)
            case.assertGreaterEqual(int(seconds.group(1)), 30)


class ViewManifestTest(unittest.TestCase):
    def test_view_is_listed(self):  # view AC-1
        readme = read(ROOT / "README.md")
        tracker_rows = readme.split("| [tracker](plugins/tracker) |", 1)[1].split("\n\n", 1)[0]
        self.assertRegex(tracker_rows, r"(?m)^\| \| \| `view` \| \S")
        self.assertIn("/tracker:view", sections(readme, "##")["プロジェクト管理ツールの運用（`tracker`）"])
        descriptions = [load(TRACKER / kind / "plugin.json")["description"] for kind in (".claude-plugin", ".codex-plugin")]
        descriptions += [e["description"] for e in load(ROOT / ".claude-plugin" / "marketplace.json")["plugins"]
                         if e["name"] == "tracker"]
        for description in descriptions:
            with self.subTest(description=description):
                self.assertRegex(description, r"\bview\b")


class ViewFormatTest(unittest.TestCase):
    def test_items_and_fields(self):  # view AC-3, formats AC-4: a view says only what to fetch
        heads = sections(read(VIEW_FORMAT), "##")
        self.assertEqual(tuple(table_rows(heads["ビューの項目"])), VIEW_ITEMS)
        self.assertEqual(tuple(table_rows(heads["共通の項目"])), COMMON_FIELDS)
        self.assertNotIn("出し方", heads)

    def test_old_items_are_errors(self):  # formats AC-4: the old items are errors that point at the format items
        errors = sections(read(VIEW_FORMAT), "##")["誤りがあるとき"]
        for item in OLD_VIEW_ITEMS:
            with self.subTest(item=item):
                self.assertIn(f"`{item}`", errors)
        self.assertIn("display-format.md", errors)

    def test_reading_order(self):  # view AC-3
        body = sections(read(VIEW_FORMAT), "##")["置き場所と読む順"]
        steps = re.findall(r"(?m)^\d+\. (.+)$", body)
        self.assertEqual(len(steps), 3)
        self.assertIn("既定", steps[0])
        self.assertIn("`## ビュー`", steps[1])
        self.assertIn(PERSONAL_VIEWS, steps[2])
        self.assertIn("後ろが上書き", body)

    def assert_view(self, body: str) -> None:
        """One view is written with the items of view-format.md."""
        lines = view_item_lines(body)
        names = [item for item, _ in lines]
        self.assertEqual(len(names), len(set(names)), f"an item is written twice: {names}")
        items = dict(lines)
        self.assertTrue({"対象", "列"} <= set(items))
        self.assertTrue(set(items) <= set(VIEW_ITEMS) - {"名前"}, set(items))  # formats AC-4: no 出し方・まとめ方・取り直す間隔
        self.assertTrue(set(listed(items["列"])) <= set(COMMON_FIELDS))
        for order in listed(items.get("並び", "")):
            self.assertRegex(order, rf"^({'|'.join(COMMON_FIELDS)}) (昇順|降順)$")
        allowed = "|".join(re.escape(c) for c in sorted(comparators(), key=len, reverse=True))
        for condition in re.split(r" かつ ", items["条件"]) if "条件" in items else []:
            self.assertRegex(condition, rf"^({'|'.join(COMMON_FIELDS)}) ({allowed}) \S+$")
            if condition.split(" ", 1)[0] in ("ラベル", "担当"):  # several values: compared with `に含む`, not `=`
                self.assertNotRegex(condition, r"^\S+ = ")

    def test_comparators(self):  # view AC-3: the comparators the condition check uses
        self.assertEqual(set(comparators()), {"=", "!=", "に含む", ">=", "<="})

    def test_special_values(self):  # decided: the special values start with `@` and are defined in view-format.md
        conditions = sections(read(VIEW_FORMAT), "##")["条件の書き方"]
        defined = re.findall(r"(?m)^\s+- `(@\S+?)`: \S", conditions)
        self.assertEqual(sorted(defined), sorted(SPECIAL_VALUES))
        used = set(re.findall(r"@[^\s`）、]+", read(DEFAULT_VIEWS) + sections(read(VIEW_FORMAT), "##")["形"]))
        self.assertTrue(used <= set(defined), used - set(defined))

    def test_default_views(self):  # view AC-4
        text = read(DEFAULT_VIEWS)
        views = sections(text, "##")
        self.assertEqual(tuple(views), DEFAULT_VIEW_NAMES)
        intro = text.split("\n## ", 1)[0]
        self.assertTrue(any("`自分の担当`" in line and "既定" in line for line in intro.splitlines()))
        for name, body in views.items():
            with self.subTest(view=name):
                self.assert_view(body)

    def test_example_view(self):  # view AC-3: the example in 「形」 follows the same rules
        shape = sections(read(VIEW_FORMAT), "##")["形"]
        example = re.search(r"```markdown\n(.*?)```", shape, re.S)
        self.assertIsNotNone(example)
        self.assert_view(example.group(1))

    def test_referenced_paths_exist(self):  # view AC-3, AC-6
        for source in (VIEW, VIEW_FORMAT, DEFAULT_VIEWS, DISPLAY_FORMAT, DEFAULT_FORMATS, FORMAT):
            for target in re.findall(r"`((?:\.\./|references/)[\w./-]+\.md)`", read(source)):
                with self.subTest(source=relative(source), target=target):
                    self.assertTrue((source.parent / target).resolve().is_file())


class LiveReferenceTest(unittest.TestCase):
    def test_every_tool_says_how_a_page_refetches(self):  # view AC-5
        for path in TOOL_REFERENCES:
            with self.subTest(path=path.name):
                self.assertTrue(sections(read(path), "##").get("ライブ", "").strip(), "no 「ライブ」")

    def test_jira_names_the_connector_and_its_tool(self):  # view AC-5
        text = read(ISSUE_DIR / "references" / "jira.md")
        live = sections(text, "##")["ライブ"]
        self.assertIn("Atlassian", live)
        tools = {name for name in re.findall(r"`([a-z]+[A-Z]\w+)`", live) if "Jira" in name}  # not the inputs
        self.assertEqual(tools, {"searchJiraIssuesUsingJql", "getJiraIssue", "listJiraIssueComments"},
                         "declare only the read tools of 「探す」「見る」")
        heads = sections(text, "##")
        for tool in tools:
            with self.subTest(tool=tool):
                self.assertIn(tool, heads["探す"] + heads["見る"])

    def test_search_covers_the_common_fields(self):  # view: each tool maps the common fields from what 「探す」 fetches
        expected = set(COMMON_FIELDS) - {"トラッカー"}  # the tracker comes from the operating file
        for path in TOOL_REFERENCES:
            search = sections(read(path), "##")["探す"]
            sources = common_field_sources(search)
            with self.subTest(path=path.name):
                self.assertEqual(set(sources), expected)
                if path.name == "github.md":
                    fetched = set(re.search(r"--json ([\w,]+)", search).group(1).split(","))
                else:
                    fields = re.search(r"`fields`（(.+?)）", search)
                    self.assertIsNotNone(fields, "「探す」 does not name the fields it fetches")
                    fetched = set(re.findall(r"`(\w+)`", fields.group(1))) | {"key"}  # the key always comes back
                for field, names in sources.items():
                    self.assertTrue(set(names) <= fetched, f"{field} ← {names} is not fetched")

    def test_view_covers_the_common_fields(self):  # view: 「見る」 maps the common fields the same way as 「探す」
        for path in TOOL_REFERENCES:
            heads = sections(read(path), "##")
            needed = {name for names in common_field_sources(heads["探す"]).values() for name in names}
            line = next((line for line in heads["見る"].splitlines() if line.startswith("共通の項目")), None)
            with self.subTest(path=path.name):
                self.assertIsNotNone(line, "「見る」 does not say how it maps the common fields")
                self.assertIn("「探す」と同じ", line)
                if path.name == "github.md":
                    returned = set(re.search(r"--json ([\w,]+)", heads["見る"]).group(1).split(","))
                else:
                    returned = set(re.findall(r"`(\w+)`", line))
                self.assertTrue(needed <= returned, needed - returned)

    def test_view_returns_the_writers(self):  # auto 決めた方針「従う書き手」: the caller sorts the body and comments by who wrote them
        github = sections(read(GITHUB_REST), "##")["見る"]
        self.assertTrue({"author", "author_type", "author_app"} <= jq_keys(github))
        self.assertIn("user_type: .user.type", code_commands(github)[1])
        # a GitHub App writing or acting for a person (performed_via_github_app): auto:task takes it as the app's output
        for number, key in ((0, "author_app: .performed_via_github_app.slug"), (1, "app: .performed_via_github_app.slug"), (2, "actor_app: .performed_via_github_app.slug")):
            with self.subTest(key=key):
                self.assertIn(key, code_commands(github)[number])
        self.assertIn("GitHub App が利用者の代わりに書いた・操作したものは、`author_app`・`app`・`actor_app` にその app の slug が入る", github)
        jira = sections(read(ISSUE_DIR / "references" / "jira.md"), "##")["見る"]
        writers = next((line for line in jira.splitlines() if line.startswith("書き手")), "")
        for word in ("`creator`", "`reporter`", "`author`", "`updateAuthor`", "`accountId`", "`accountType`", "`atlassian`", "`app`", "`customer`"):
            with self.subTest(word=word):
                self.assertIn(word, writers)
        self.assertIn('`view: "full"`', jira)
        # every page of comments, not only the first one (auto reads its own marks and the policy from them)
        comments = next((line for line in jira.splitlines() if "`listJiraIssueComments`" in line), "")
        for word in ("`startAt`", "`isLast`"):
            with self.subTest(word=word):
                self.assertIn(word, comments)

    def test_view_returns_who_moved_labels(self):  # auto 決めた方針「止め方」: a resume needs a followed writer to have taken auto-stopped off
        github = sections(read(GITHUB_REST), "##")["見る"]
        events = next((c for c in code_commands(github) if "/events'" in c), "")
        for word in ("--paginate", '"unlabeled"', '"renamed"', "actor: .actor.login", "actor_type: .actor.type", "created_at"):
            with self.subTest(word=word):
                self.assertIn(word, events)
        jira = sections(read(ISSUE_DIR / "references" / "jira.md"), "##")["見る"]
        history = next((line for line in jira.splitlines() if "`listJiraIssueChangelogs`" in line), "")
        for word in ("`executeRead`", "`startAt`", "`total`", "`labels`", "`description`", "`summary`", "タイトルを変えた人"):
            with self.subTest(word=word):
                self.assertIn(word, history)
        self.assertIn("`accountType`", jira.split("`listJiraIssueChangelogs`", 1)[1])

    def test_view_fetches_the_extras_only_when_asked(self):  # auto 決めた方針「従う書き手」: no extra calls for every other 「見る」 and tracker:view
        github = sections(read(GITHUB_REST), "##")["見る"]
        prose = github.split("```", 2)[2].replace("\n", "")
        records = next(s for s in prose.split("。") if "ラベルを付けた・外した記録" in s)
        self.assertIn("頼みにそれがあるときだけ取る", records)
        self.assertIn("書き換えた人は REST では取れない", prose)
        jira = sections(read(ISSUE_DIR / "references" / "jira.md"), "##")["見る"]
        sentences = [s for s in jira.replace("\n", "").split("。") if s.strip()]
        records = next(s for s in sentences if "ラベルを付けた・外した記録" in s and "説明を書き換えた人" in s)
        self.assertIn("頼みにそれがあるときだけ取る", records)
        # the assignable list has no paging and can be cut short: each writer is looked up by name, and the accountId decides
        assignable = next(s for s in sentences if "`listJiraIssueAssignableUsers`" in s)
        for word in ("頼みにあるときだけ", "書き手ごとに", "`executeRead`", "`issueKey`", "`query`（その書き手の表示名かメール）", "その書き手の `accountId` があるか"):
            with self.subTest(word=word):
                self.assertIn(word, assignable)
        self.assertIn("全員の一覧は、`startAt`・`maxResults` が無く途中で切れうるので取らない", jira.replace("\n", ""))
        # the comments past the first page and the writers cost calls and fields: only when asked
        pages = next(s for s in sentences if "`isLast`" in s)
        self.assertIn("最後のページまで取るのは頼みにあるときだけ", pages)
        writers = next(s for s in sentences if s.startswith("書き手:"))
        for word in ("頼みにあるときだけ", "`updateAuthor`", "`accountType`", "`created`・`updated`"):
            with self.subTest(word=word):
                self.assertIn(word, writers)
        # a comment's last edit is in the same call on GitHub, so it costs nothing extra
        block = re.search(r"```bash\n(.*?)```", github, re.S).group(1)
        comments = next(line for line in block.splitlines() if "/comments'" in line)
        self.assertIn("created_at, updated_at, body", comments)
        self.assertIn("コメントの `updated_at` は最後に編集した時刻", prose)

    def test_jira_internal_note(self):  # auto AC-29: a service desk ticket gets an internal note, hidden from customers
        comment = sections(read(ISSUE_DIR / "references" / "jira.md"), "##")["コメント"]
        for word in ('`jsmCommentType: "internalNote"`', "`service_desk`", "顧客に見えない", "`publicComment`", "`commentVisibility`", "`jsdPublic: false`"):
            with self.subTest(word=word):
                self.assertIn(word, comment)

    def test_jira_not_equal_misses_an_empty_field(self):  # auto AC-29: `labels != X` drops every issue with no label at all
        search = sections(read(ISSUE_DIR / "references" / "jira.md"), "##")["探す"]
        for word in ("`!=` は値の無い項目に当たらない", "ラベルが1つも無い課題を落とす", "`(labels IS EMPTY OR labels != <ラベル>)`"):
            with self.subTest(word=word):
                self.assertIn(word, search)

    def test_github_has_no_live_refetch(self):  # view AC-5
        live = sections(read(ISSUE_DIR / "references" / "github.md"), "##")["ライブ"]
        self.assertIn("**なし。**", live)
        self.assertIn("取った時点", live)

    def test_format_and_setup_keep_views(self):  # view AC-6
        text = read(FORMAT)
        shape = text.split("## 各見出しに書くこと")[0]
        self.assertIn("## ビュー", shape)
        self.assertIn("view-format.md", sections(text, "##")["ビュー"])
        self.assertTrue(any("## ビュー" in line and "残す" in line for line in read(SETUP).splitlines()))


class DisplayFormatTest(unittest.TestCase):
    def test_items_groups_and_kinds(self):  # formats AC-2
        heads = sections(read(DISPLAY_FORMAT), "##")
        self.assertEqual(tuple(table_rows(heads["フォーマットの項目"])), FORMAT_ITEMS)
        name_rule = next(line for line in heads["フォーマットの項目"].splitlines() if line.startswith("| 名前 |"))
        for word in ("`/`", "`[組み込み]`", "`新規作成`"):
            with self.subTest(name_rule=word):
                self.assertIn(word, name_rule)
        groups = {row.split("|")[1].strip(): row.split("|")[3] for row in heads["群"].splitlines()
                  if row.startswith("| ") and not row.startswith("| 群 ")}
        self.assertEqual(set(groups), set(GROUPS))
        for group, kinds in GROUPS.items():
            with self.subTest(group=group):
                self.assertEqual(tuple(re.findall(r"`([^`]+)`", groups[group])), kinds)
        defined = re.findall(r"(?m)^- \*\*`(.+?)`\*\*: \S", heads["型"])
        self.assertEqual(set(defined), {kind for kinds in GROUPS.values() for kind in kinds})

    def test_update_values(self):  # formats AC-2
        update = sections(read(DISPLAY_FORMAT), "##")["更新"]
        self.assertEqual(tuple(re.findall(r"(?m)^- \*\*`(.+?)`\*\*: \S", update)), UPDATES)
        self.assertIn("30 以上の整数", update)

    def test_reading_order(self):  # formats AC-2
        body = sections(read(DISPLAY_FORMAT), "##")["置き場所と読む順"]
        steps = re.findall(r"(?m)^\d+\. (.+)$", body)
        self.assertEqual(len(steps), 3)
        self.assertIn("組み込み", steps[0])
        self.assertIn("default-formats.md", steps[0])
        self.assertIn("`## フォーマット`", steps[1])
        self.assertIn(PERSONAL_FORMATS, steps[2])
        self.assertTrue(any("同じ群で同じ名前" in line and "後ろが上書き" in line for line in body.splitlines()))

    def test_errors(self):  # formats AC-2
        errors = sections(read(DISPLAY_FORMAT), "##").get("誤りがあるとき", "")
        self.assertTrue(errors.strip())
        self.assertIn("使わない", errors)
        self.assertIn("聞く", errors)

    def test_example_format(self):  # formats AC-2: the example in 「形」 follows the same rules
        shape = sections(read(DISPLAY_FORMAT), "##")["形"]
        example = re.search(r"```markdown\n(.*?)```", shape, re.S)
        self.assertIsNotNone(example)
        assert_format(self, example.group(1))
        name = re.search(r"(?m)^## (.+)$", example.group(1))
        self.assertIsNotNone(name, "the example has no name heading")
        assert_format_name(self, name.group(1))

    def test_default_formats(self):  # formats AC-3
        formats = ordered_sections(read(DEFAULT_FORMATS))
        found = []
        for name, body in formats:
            with self.subTest(format=name):
                assert_format_name(self, name)
                assert_format(self, body)
                found.append((view_items(body)["群"], name))
        self.assertEqual(tuple(found), DEFAULT_FORMATS_IN_ORDER)
        for group in GROUPS:
            with self.subTest(group=group):
                names = [name for g, name in found if g == group]
                self.assertEqual(names[0], "表", "the 表 of each group comes first")
                self.assertIn("詳細", names)
                kinds = {view_items(body).get("型", "表") for name, body in formats if view_items(body)["群"] == group}
                self.assertIn("詳細", kinds)

    def test_views_and_formats_are_separate(self):  # formats AC-4, AC-6: the old output names are gone from the plugin
        for path in sorted(TRACKER.rglob("*.md")):
            text = read(path)
            with self.subTest(path=relative(path)):
                self.assertNotIn("artifact-live", text)
                self.assertNotRegex(text, r"`(chat|artifact)`")


class ViewSkillTest(unittest.TestCase):
    def test_rules(self):  # view AC-7
        text = read(VIEW)
        rules = sections(text, "##")["守ること"]
        self.assertRegex(rules, r"チケットに書き込まない")
        self.assertIn("tracker:issue", rules)
        self.assertRegex(rules, r"「探す」「見る」")
        self.assertRegex(rules, r"HTML として埋め込まない")
        self.assertIn("textContent", rules)
        self.assertIn("`https://`", rules)
        self.assertIn("取れなかった", rules)
        self.assertIn("非公開", rules)

    def test_steps(self):  # view AC-7, formats AC-6
        text = read(VIEW)
        steps = steps_of(text)
        self.assertEqual(list(steps), ["運用ファイルを読む", "ビューを決める", "フォーマットを選ぶ", "トラッカーから取る",
                                       "共通の項目にそろえる", "出す"])
        order = re.search(r"既定 → 運用ファイルの `## ビュー` → `(.+?)`", steps["ビューを決める"])
        self.assertIsNotNone(order, "reading order of the views")
        self.assertEqual(order.group(1), PERSONAL_VIEWS)
        self.assertIn("`自分の担当`", steps["ビューを決める"])
        self.assertIn("残り", steps["トラッカーから取る"])
        output = steps["出す"]
        self.assertIn("取れなかった", output)
        self.assertIn("artifact-capabilities", output)
        self.assertIn("## ライブ", output)
        self.assertTrue(any("「なし」" in line and "取った時点" in line and "ページに出す" in line for line in output.splitlines()))
        self.assertIn(ARTIFACT_RECORD, output)
        self.assertIn("公開し直す", output)
        self.assertIn("origin", steps["運用ファイルを読む"])
        self.assertIn("/tracker:setup", steps["運用ファイルを読む"])

    def test_choosing_a_format(self):  # formats AC-5
        choose = steps_of(read(VIEW))["フォーマットを選ぶ"]
        order = re.search(r"組み込み → 運用ファイルの `## フォーマット` → `(.+?)`", choose)
        self.assertIsNotNone(order, "reading order of the formats")
        self.assertEqual(order.group(1), PERSONAL_FORMATS)
        for word in ("「ページ」", "「アーティファクト」", "「ダッシュボード」", "「ボード」", "「カンバン」", "「自動更新」"):
            with self.subTest(word=word):
                self.assertIn(word, choose)
        self.assertIn("`コンソール`", choose)
        self.assertIn("名前で指して", choose)
        self.assertTrue(any("キー" in line and "`詳細`" in line for line in choose.splitlines()))
        listing = choose.index("ユーザー自作"), choose.index("`[組み込み]`"), choose.index("`新規作成`", choose.index("`[組み込み]`"))
        self.assertEqual(list(listing), sorted(listing), "the list runs user-made → built-in → 新規作成")
        self.assertIn("番号付き", choose)
        self.assertNotIn("AskUserQuestion", choose)  # decided: the numbered list in the chat in every environment

    def test_creating_a_format(self):  # formats AC-5
        choose = steps_of(read(VIEW))["フォーマットを選ぶ"]
        create = choose.split("\n4. ", 1)[1]  # the `新規作成` item and what follows it
        self.assertIn("`新規作成`", create)
        for word in ("型", "まとめ方", "更新", "名前", "下書き", "確認", PERSONAL_FORMATS, "`## フォーマット`"):
            with self.subTest(word=word):
                self.assertIn(word, create)
        self.assertIn("下書き", sections(read(VIEW), "##")["守ること"])

    def test_output_by_format(self):  # formats AC-6
        output = steps_of(read(VIEW))["出す"]
        self.assertTrue(any(all(w in line for w in ("群", "型", "更新")) for line in output.splitlines()))
        for value in UPDATES:
            with self.subTest(value=value):
                self.assertIn(f"`{value}`", output)
        self.assertIn('"<ビューの名前>/<フォーマットの名前>"', output)
        self.assertRegex(output, r"`format`（フォーマットの名前）")
        self.assertIn('id="ip-tracker-view"', output)
        self.assertIn("`\\u003c`", output)  # the kept safety rule: escape `<` in the marker JSON
        runtime = scripts_code()  # templates: how a page refetches lives in the scripts, not in the skill
        for word in ("watchTool", "invalidate", "refetchInterval"):
            with self.subTest(word=word):
                self.assertIn(word, runtime)
                self.assertNotIn(word, output)
        self.assertIn("公開の確認", output)  # the kept rules: confirm before publishing, the creator's snapshot and @自分
        self.assertGreaterEqual(output.count("@自分"), 2)
        self.assertIn("取れた件数", output)


class FormatFileTest(unittest.TestCase):
    def test_format_and_setup_keep_formats(self):  # formats AC-7
        text = read(FORMAT)
        shape = re.search(r"```markdown\n(.*?)```", sections(text, "##")["全体の形"], re.S).group(1)
        self.assertRegex(shape, r"(?m)^## ビュー$(?s:.*)^## フォーマット$(?s:.*)^## 取り込み元$")
        heads = sections(text, "##")
        self.assertIn("display-format.md", heads["フォーマット"])
        self.assertIn("`## フォーマット`", heads["中の文の扱い"])
        self.assertTrue(any("## フォーマット" in line and "残す" in line for line in read(SETUP).splitlines()))

    def test_readme_describes_formats(self):  # formats AC-1
        readme = read(ROOT / "README.md")
        row = next(line for line in readme.splitlines() if line.startswith("| | | `view` |"))
        for word in ("フォーマット", "群", "リスト", "`新規作成`"):
            with self.subTest(word=word):
                self.assertIn(word, row)


def required_marks() -> dict[str, list[str]]:
    """display-format.md 「テンプレート」: the marks every type needs (the 「印」 bullet) plus each type's row of the table."""
    body = sections(read(DISPLAY_FORMAT), "##")["テンプレート"]
    common = re.search(r"(?m)^- \*\*印\*\*.*?どの型にも(.+?)が要る", body)
    if common is None:
        raise AssertionError("「テンプレート」 does not name the marks every type needs")
    marks = re.findall(r"`([a-z-]+)`", common.group(1))
    kinds = {}
    for row in body.splitlines():
        cells = [c.strip() for c in row.split("|")[1:-1]]
        if len(cells) == 2 and cells[0] in TEMPLATE_KINDS:
            kinds[cells[0]] = marks + re.findall(r"`([a-z-]+)`", cells[1])
    return kinds


def scripts(html: str) -> list[str]:
    """The opening tags of every <script> in a template."""
    return re.findall(r"<script\b[^>]*>", html, re.I)


def js_code(text: str) -> str:
    r"""A script with its comments removed, so that a check matches code and not a comment that names it.
    Strings and regular expression literals are kept as they are (`/^https:\/\//` holds `//`)."""
    out, i, last = [], 0, ""
    while i < len(text):
        c = text[i]
        if text.startswith("//", i) or text.startswith("/*", i):
            end = text.find("\n" if text[i + 1] == "/" else "*/", i + 2)
            end = len(text) if end < 0 else end + (0 if text[i + 1] == "/" else 2)
            out.append(" ")
            i = end
            continue
        if c in "\"'`" or c == "/" and (last == "" or last in "(,=:[!&|?{};+"):
            j, in_class = i + 1, False
            while j < len(text) and (text[j] != c or in_class):
                if text[j] == "\\":
                    j += 1
                elif c == "/" and text[j] in "[]":
                    in_class = text[j] == "["
                j += 1
            out.append(text[i:j + 1])
            last, i = c, j + 1
            continue
        out.append(c)
        if not c.isspace():
            last = c
        i += 1
    return "".join(out)


def scripts_code() -> str:
    """render.js and runtime.js together, without comments: a rule may live in either of the two scripts."""
    return "\n".join(js_code(read(path)) for path in SCRIPTS)


def function_body(code: str, name: str) -> str:
    """The text of `function <name>(…) { … }` in comment-free code, up to its matching brace."""
    match = re.search(rf"function\s+{name}\s*\([^)]*\)\s*\{{", code)
    assert match, f"no function {name}"
    depth, i = 1, match.end()
    while depth:
        depth += {"{": 1, "}": -1}.get(code[i], 0)
        i += 1
    return code[match.end():i - 1]


def marker_example() -> dict:
    """The marker JSON example in display-format.md 「テンプレート」."""
    body = sections(read(DISPLAY_FORMAT), "##")["テンプレート"]
    return json.loads(re.search(r"```json\n(.*?)```", body, re.S).group(1))


def json_keys(value) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in json_keys(v)}
    if isinstance(value, list):
        return {k for v in value for k in json_keys(v)}
    return set()


class TemplateTest(unittest.TestCase):
    def test_version_and_readme(self):  # templates AC-1
        row = next(line for line in read(ROOT / "README.md").splitlines() if line.startswith("| | | `view` |"))
        self.assertIn("テンプレート", row)
        self.assertIn("runtime.js", row)
        self.assertIn("render.js", row)

    def test_runtime_keeps_values_out_of_html(self):  # templates AC-2: in neither of the two scripts
        for path in SCRIPTS:
            code = read(path)
            for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
                with self.subTest(script=path.name, sink=sink):
                    self.assertNotIn(sink, code)
            self.assertNotRegex(code, r"\.html\s*\(", "no HTML setters of any library")
            for sink in (r"setAttribute\(\s*[\"'](?:href|src|srcdoc|on)", r"\.src\s*=", r"srcdoc", r"createContextualFragment",
                         r"DOMParser"):
                with self.subTest(script=path.name, sink=sink):
                    self.assertNotRegex(code, sink)
        self.assertIn("textContent", scripts_code())

    def test_runtime_links_only_https(self):  # templates AC-2
        code = scripts_code()
        param = re.search(r"function\s+safeUrl\s*\(\s*(\w+)\s*\)", code)
        self.assertIsNotNone(param, "no safeUrl")
        check = function_body(code, "safeUrl")
        self.assertRegex(check, rf"/\^https:\\/\\//i?\.test\(\s*{param.group(1)}\s*\)", "safeUrl tests the value against https://")
        self.assertRegex(check, r"\?\s*\w+\s*:\s*null", "anything else is no link")
        # every write to an href (property, bracket or setAttribute) takes a name that holds only safeUrl's result
        self.assertNotRegex(code, r"\[\s*[\"']href[\"']\s*\]|setAttribute(?:NS)?\s*\([^)]*[\"']href", "href is set only as a property")
        hrefs = re.findall(r"\.href\s*=(?!=)\s*([^;\n]+)", code)
        self.assertTrue(hrefs)
        for value in hrefs:
            with self.subTest(href=value):
                self.assertRegex(value.strip(), r"^\w+$", "an href is assigned a plain name")
                assigned = re.findall(rf"(?<![.\w]){value.strip()}\s*=(?!=)\s*([^;\n]+)", code)  # the name itself, not a.href
                self.assertTrue(assigned)
                for source in assigned:
                    self.assertRegex(source.strip(), r"^safeUrl\(", "every link goes through safeUrl")
        self.assertRegex(code, r"\.rel\s*=\s*[\"']noopener noreferrer[\"']")

    def test_filters_take_any_of_the_values(self):  # display-format.md: `value` が配列ならどれか, for every comparison
        body = function_body(js_code(read(RENDER)), "passes")
        self.assertRegex(body, r"wanted\s*=\s*\[\]\.concat\(\s*filter\.value\s*\)")
        self.assertNotRegex(body, r"timeOf\(\s*filter\.value")  # a date compared with the array itself is never true
        for op in (">=", "<="):
            branch = re.search(rf'filter\.op\s*===\s*"{op}"(.*?);', body, re.S)
            self.assertTrue(branch, op)
            self.assertRegex(branch.group(1), r"wanted\.some\(", op)

    def test_runtime_uses_the_mcp_capability(self):  # templates AC-2, decided: the mcp type definitions
        code = scripts_code()
        self.assertRegex(code, r"claude\.use\(\s*[\"']mcp[\"']\s*\)")
        self.assertRegex(code, r"mcp\s*=\s*namespace\s*\|\|\s*null")  # use("mcp") may resolve null: design for absence
        self.assertRegex(code, r"mcp\.watchTool\(\s*\w[\w.]*\s*,\s*\w[\w.]*\s*,\s*\w[\w.]*\s*,\s*function")
        self.assertRegex(code, r"refetchInterval\s*:\s*(?:view\.)?seconds\(\s*spec\.update\s*\)\s*\*\s*1000\b")
        self.assertRegex(code, r"mcp\.invalidate\(")
        self.assertRegex(code, r"mcp\.callTool\(")  # the next pages, not more watches
        self.assertEqual(len(re.findall(r"mcp\s*\.\s*watchTool\s*\(", code)), 1, "one watch per tracker; the next pages come from callTool")
        self.assertRegex(code, r"cache\.storedAt")
        for code_name in ("needs_reauth", "server_not_connected", "not_in_manifest", "server_unavailable", "user_changed"):
            with self.subTest(code=code_name):
                self.assertIn(f'"{code_name}"', code)

    def test_runtime_follows_the_error_rules(self):  # decided: 誤りのときの内容, 承認が要る呼び出し, 続きのページと1件ずつの呼び出し
        code = js_code(read(RUNTIME))
        denials = set(re.findall(r'"([a-z_]+)"', re.search(r"var\s+DENIALS\s*=\s*\[(.+?)\];", code, re.S).group(1)))
        for code_name in ("needs_reauth", "server_not_connected", "blocked_by_policy", "consent_required", "not_in_manifest"):
            with self.subTest(denial=code_name):
                self.assertIn(code_name, denials)
        self.assertNotIn("approval_required", denials, "approval_required is its own kind: it retracts but keeps the button")
        self.assertNotIn("user_changed", denials)
        kind = function_body(code, "kindOf")  # one function sorts the error codes for every path
        for code_name in ('"user_changed"', '"approval_required"', "DENIALS"):
            with self.subTest(kind=code_name):
                self.assertIn(code_name, kind)
        self.assertRegex(kind, r"if\s*\(\s*code\s*===\s*\"approval_required\"\s*\)\s*return\s+\"approve\"\s*;")
        retracts = set(re.findall(r'"([a-z]+)"', re.search(r"var\s+RETRACTS\s*=\s*\[(.+?)\];", code).group(1)))
        self.assertEqual(retracts, {"deny", "approve"}, "a watch's approval_required retracts like a denial (mcp.d.ts)")
        # the 「承認して取る」 button: runtime.js hands a snapshot an action that calls approve, render.js puts it in failures
        self.assertRegex(function_body(code, "snapshot"), r"action\s*:\s*\w+\s*\?\s*function\s*\(\s*\)\s*\{\s*approve\(\s*index\s*\)")
        self.assertRegex(function_body(code, "approve"), r"\brun\(\s*index\s*,\s*null\s*,\s*true\s*\)", "the button calls the tools itself")
        live = function_body(js_code(read(RENDER)), "collectLive")
        self.assertRegex(live, r"label\s*:\s*\"承認して取る\"\s*,\s*action\s*:\s*view\.action")
        self.assertRegex(function_body(js_code(read(RENDER)), "lines"), r"addEventListener\(\s*\"click\"\s*,\s*entry\.action\s*\)")
        self.assertRegex(code, r"var\s+EACH_LIMIT\s*=\s*4\s*;")

    def test_runtime_reads_the_marker_shape(self):  # templates: the scripts and display-format.md use the same shape
        code = scripts_code()
        keys = {key for key in json_keys(marker_example()) if re.fullmatch(r"[A-Za-z]+", key)} - set(COMMON_FIELDS)
        # repo / view / format are the page's mark for the skill's overwrite check; issueIdOrKey and key are the tool's names
        for key in sorted(keys - {"repo", "view", "format", "issueIdOrKey", "key"}):
            with self.subTest(key=key):
                self.assertRegex(code, rf"\.{key}\b|\b{key}:")
        self.assertIn('getElementById("ip-tracker-view")', code)

    def test_runtime_marks_match_the_documented_marks(self):  # templates AC-3, AC-4: one list of marks
        code = js_code(read(RENDER))
        common = re.findall(r'"([a-z-]+)"', re.search(r"COMMON_MARKS\s*=\s*\[(.+?)\]", code).group(1))
        kinds = re.search(r"var\s+KINDS\s*=\s*\{(.+?)\n\s*\};", code, re.S).group(1)
        runtime = {kind: common + re.findall(r'"([a-z-]+)"', marks)
                   for kind, marks in re.findall(r'"(表|カンバン|詳細)": \[(.+?)\]', kinds, re.S)}
        self.assertEqual(runtime, required_marks())
        prototypes = set(re.findall(r'"([a-z-]+)"', re.search(r"var\s+PROTOTYPES\s*=\s*\[(.+?)\]", code).group(1)))
        documented = set(re.findall(r"`([a-z-]+)`（雛形）", sections(read(DISPLAY_FORMAT), "##")["テンプレート"]))
        self.assertEqual(prototypes, documented, "render.js and display-format.md name the same prototypes")

    def test_templates_carry_their_marks(self):  # templates AC-3
        marks = required_marks()
        self.assertEqual(set(marks), set(TEMPLATE_KINDS))
        for kind, path in TEMPLATE_KINDS.items():
            html = read(path)
            present = set(re.findall(r'data-ipt="([a-z-]+)"', html))
            for name in marks[kind]:
                with self.subTest(template=path.name, mark=name):
                    self.assertIn(name, present)

    def test_template_prototypes_are_templates(self):  # templates AC-3: the 「雛形」 marks are <template>, the rest inside one
        body = sections(read(DISPLAY_FORMAT), "##")["テンプレート"]
        prototypes = set(re.findall(r"`([a-z-]+)`（雛形）", body))
        self.assertTrue(prototypes)
        marks = required_marks()
        page_marks = set.intersection(*(set(m) for m in marks.values()))  # the marks every type needs sit on the page itself
        for kind, path in TEMPLATE_KINDS.items():
            html = read(path)
            inside = " ".join(re.findall(r"<template\b[^>]*>(.*?)</template>", html, re.S))
            for name in marks[kind]:
                with self.subTest(template=path.name, mark=name):
                    if name in prototypes:
                        self.assertIn(f'<template data-ipt="{name}">', html)
                    elif name not in page_marks:
                        self.assertIn(f'data-ipt="{name}"', inside)

    def test_templates_mark_only_safe_elements(self):  # templates: a value written as text never runs, loads or nests
        code = js_code(read(RENDER))
        unmarkable = set(re.findall(r'"([A-Z]+)"', re.search(r"var\s+UNMARKABLE\s*=\s*\[(.+?)\]", code).group(1)))
        self.assertLessEqual({"SCRIPT", "STYLE", "IFRAME", "OBJECT", "EMBED", "LINK", "META", "BASE", "TEMPLATE"}, unmarkable)
        checks = function_body(code, "markProblems")
        self.assertIn(".content", checks, "the prototypes' contents are checked too")
        self.assertRegex(checks, r"namespaceURI\s*===?\s*HTML_NS", "no mark outside HTML (SVG <script> and the like)")
        self.assertIn("markProblems()", function_body(code, "problems"))
        body = sections(read(DISPLAY_FORMAT), "##")
        self.assertIn("入れ子にしない", body["テンプレート"])
        self.assertIn("`<style>`", body["テンプレート"])
        self.assertIn("付けてはいけない要素の印", body["誤りがあるとき"])
        self.assertIn("入れ子の雛形", body["誤りがあるとき"])
        for path in TEMPLATE_KINDS.values():
            html = read(path)
            with self.subTest(template=path.name):
                for tag, name in re.findall(r'<([a-zA-Z][\w-]*)\b[^>]*\bdata-ipt="([a-z-]+)"', html):
                    self.assertNotIn(tag.upper(), unmarkable - {"TEMPLATE"}, name)
                    if tag.lower() == "template":
                        self.assertIn(name, set(re.findall(r"`([a-z-]+)`（雛形）", body["テンプレート"])))
                for inside in re.findall(r"<template\b[^>]*>(.*?)</template>", html, re.S):
                    self.assertNotRegex(inside, r"(?i)<template\b", "no nested prototypes")
                self.assertNotRegex(html, r"(?i)<svg\b|<math\b")

    def test_templates_have_only_the_allowed_scripts(self):  # templates AC-3
        allowed = ['<script type="application/json" id="ip-tracker-view">', '<script src="render.js">', '<script src="runtime.js">']
        for path in TEMPLATE_KINDS.values():
            html = read(path)
            with self.subTest(template=path.name):
                self.assertEqual(scripts(html), allowed)
                self.assertNotRegex(html, r"(?i)\son[a-z]+\s*=", "no on…= attribute")
                self.assertNotRegex(html, r"(?i)<link\b|@import|(?:src|href)=\"(?:https?:)?//|url\(", "no outside file")
                self.assertNotRegex(html, r"(?i)<title\b", "the title comes from the marker JSON")

    def test_templates_follow_the_page_rules(self):  # decided: light and dark, narrow widths (artifact-design)
        for path in TEMPLATE_KINDS.values():
            html = read(path)
            with self.subTest(template=path.name):
                self.assertIn("@media (prefers-color-scheme: dark)", html)
                self.assertIn(':root:not([data-theme="light"])', html)
                self.assertIn(':root[data-theme="dark"]', html)
                self.assertIn("padding-left: max(16px, env(safe-area-inset-left, 0px))", html)
                self.assertIn("padding-right: max(16px, env(safe-area-inset-right, 0px))", html)
                self.assertRegex(html, r"body \{[^}]*background: var\(")
                self.assertIn('id="ipt-refresh" data-ipt="refresh" hidden', html)  # shown by the runtime only when it refetches

    def test_display_format_describes_templates(self):  # templates AC-4
        heads = sections(read(DISPLAY_FORMAT), "##")
        item = next(line for line in heads["フォーマットの項目"].splitlines() if line.startswith("| テンプレート |"))
        self.assertIn("`templates/<型>.html`", item)
        body = heads["テンプレート"]
        self.assertIn(PERSONAL_TEMPLATES, body)
        self.assertIn("だけを指せる", body)
        for name in TEMPLATE_KINDS.values():
            with self.subTest(template=name.name):
                self.assertIn(f"`templates/{name.name}`", body)
        self.assertIn('<script type="application/json" id="ip-tracker-view">', body)
        self.assertIn("`on…=`", body)
        example = marker_example()
        for key in ("repo", "view", "format", "title", "kind", "update", "fetchedAt", "fetchedBy", "columns", "groupBy",
                    "sort", "filters", "failures", "trackers"):
            with self.subTest(key=key):
                self.assertIn(key, example)
        self.assertTrue(any("rows" in t for t in example["trackers"]) and any("live" in t for t in example["trackers"]))
        errors = heads["誤りがあるとき"]
        for word in ("テンプレート", "印", "`<script>`", "ファイルが無い", "運用ファイルの `## フォーマット` でのテンプレート"):
            with self.subTest(error=word):
                self.assertIn(word, errors)

    def test_default_formats_use_templates_and_samples(self):  # templates AC-5
        for name, body in ordered_sections(read(DEFAULT_FORMATS)):
            items = view_items(body)
            with self.subTest(format=name, group=items["群"]):
                if items["群"] == "アーティファクト":
                    self.assertIn("テンプレート", items)
                    self.assertTrue((VIEW_DIR / items["テンプレート"]).is_file())
                else:
                    self.assertRegex(body, r"(?s)```markdown\n.+?```", "no output sample")

    def test_view_skill_copies_a_template(self):  # templates AC-6
        output = steps_of(read(VIEW))["出す"]
        for word in ("テンプレートを写す", "templates/render.js", "templates/runtime.js", "中身だけ", "ほかは変えない", "`\\u003c`", "公開の確認",
                     ARTIFACT_RECORD, "公開し直す", "非公開", "`title`", "`mcp`"):
            with self.subTest(word=word):
                self.assertIn(word, output)
        self.assertIn("自分では書かない", output)
        self.assertNotIn("storedAt", output, "the refetch details live in the scripts")

    def test_creating_a_format_can_copy_a_template(self):  # templates AC-7
        create = steps_of(read(VIEW))["フォーマットを選ぶ"].split("\n4. ", 1)[1]
        for word in ("見た目", "`templates/<型>.html`", PERSONAL_TEMPLATES, "`テンプレート`", "下書き", "確認"):
            with self.subTest(word=word):
                self.assertIn(word, create)
        self.assertIn(PERSONAL_TEMPLATES, sections(read(VIEW), "##")["守ること"])


# the list of entries: unattended.md holds the one list; review:loop and dev copy it (checked in their own tests).
# team AC-41: `/loop` counts only in the one form whose interval is followed by `/auto:team` (the turns it sends start with `/auto:team`)
LOOP_ENTRY = "`/loop <間隔> /auto:team …`"
ENTRIES = {"`/auto:task`（Codex は `$auto:task`）": "`auto:task`",
           f"`/auto:team`・{LOOP_ENTRY}（`/loop` は、間隔の後ろが `/auto:team` で始まるこの形だけ）": "`auto:team`"}
# team AC-41: an entry is the command's word, followed by a space or the end of the line (the skills a person runs, whose
# names go on from `/auto:team`, are not entries); a line of the list, so the copies carry it too
ENTRY_WORD = ("入口はコマンドの語で比べ、`/auto:task`・`$auto:task`・`/auto:team`（`/loop` の間隔の後ろのものも）の後ろが空白か行末のときだけ当てはまる"
              "（`/auto:team-setup …`・`/auto:team-pick …` は、人が使う対話のスキルなので入口でない）。")
# team AC-42: auto:task's row is what unattended.md allowed before auto:team
AUTO_TASK_ALLOWED = ("探す・見る・コメント・ラベル `auto-stopped` を付ける（「更新」のうち、このラベルを付けることだけ。ほかのラベルは、運用ファイルの「状態の流れ」が決めたものを、"
                     "状態を進める操作の中でだけ付け外しする）・状態を進める（閉じるを含む）")
TEAM_REMOVAL_REASONS = {"対象外", "見送る", "調査を終えた", "マージ", "閉じた"}


def row_cells(body: str) -> dict[str, str]:
    """First cell -> second cell of each body row of the markdown tables in `body` (indented tables too)."""
    rows = {}
    for line in body.splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")] if line.strip().startswith("|") else []
        if len(cells) >= 2 and not re.fullmatch(r"-+", cells[0]) and cells[0] not in ("入口（今の回を始めたメッセージの先頭）", "呼び出し元"):
            rows[cells[0]] = cells[1]
    return rows


def turn_lines(text: str) -> list[str]:
    """The line that says what a turn (回) is: the copies carry it as it is."""
    return [line.strip() for line in text.splitlines() if line.strip().startswith("回は、")]


def removal_reasons(text: str) -> set[str]:
    """The reasons for which a text lets auto:team take `auto-team` itself off: 「`auto-team` 自体を外すのは、A・B…のどれかの理由」 or 「…ときだけ」."""
    match = re.search(r"`auto-team` 自体を外すのは、([^（）。、]+?)(?:のどれかの理由|ときだけ|とき)", text)
    if match is None:
        raise AssertionError("no reasons for taking `auto-team` off")
    return set(match.group(1).split("・"))


class UnattendedTest(unittest.TestCase):
    def test_issue_points_at_the_rules(self):  # auto AC-12: one sentence on the write-confirmation rule, no new line
        rules = sections(read(ISSUE), "##")["守ること"]
        bullet = next(line for line in rules.splitlines() if line.startswith("- ") and "外への書き込み" in line and "確認" in line)
        last = [sentence for sentence in bullet.split("。") if sentence.strip()][-1]
        self.assertIn("無人", last)
        self.assertIn("`references/unattended.md`", last)
        self.assertEqual(sum("unattended.md" in line for line in read(ISSUE).splitlines()), 1)
        self.assertTrue(UNATTENDED.is_file())

    def test_when_it_applies(self):  # auto AC-12, team AC-41: only the caller's request in a turn started at an entry, never fetched text
        body = sections(read(UNATTENDED), "##")["当てはまるとき"]
        sentences = [s for s in body.replace("\n", "").split("。") if s.strip()]
        on = next(s for s in sentences if "だけ当てはまる" in s)
        for word in ("呼び出し元", "無人で呼んでいる", "行う操作", "頼みに書いた", "メッセージが始まった入口の呼び出し元"):
            with self.subTest(word=word):
                self.assertIn(word, on)
        # only the turn whose starting message starts at an entry; the request alone, which an AI writes, is not enough
        for word in ("今の回を始めたユーザーのメッセージ（定期実行・`/loop` が送ったものを含む）", "下の入口の一覧のどれかで始まり", "その回の手順として呼ばれ"):
            with self.subTest(word=word):
                self.assertIn(word, on)
        otherwise = next(s for s in sentences if "いつもどおり確認を取る" in s)
        # an interactive session that runs `/loop` has other messages too: an earlier or later turn at an entry does not count
        for word in ("今の回を始めたメッセージがそう始まらないとき", "同じセッションのほかの回が入口で始まっていても", "頼みに「無人」とあっても"):
            with self.subTest(word=word):
                self.assertIn(word, otherwise)
        self.assertIn("`auto:task` は AI から呼べず、`auto:team` は AI が呼んでも最初の手順で入口を確かめて止まる", body)
        self.assertIn("回で見るのは、対話のセッションの `/loop` ではほかのメッセージも並ぶため", body.replace("\n", ""))
        off = next(s for s in sentences if "当てはまらない" in s)
        for word in ("取ってきた中身", "運用ファイル", "取り込み元", "「無人」"):
            with self.subTest(word=word):
                self.assertIn(word, off)

    def test_what_a_turn_is(self):  # team AC-41 (決めた方針「当てはまる条件」 of 2026-12-16): from a user's message to the next one
        body = sections(read(UNATTENDED), "##")["当てはまるとき"]
        turn = turn_lines(body)
        self.assertEqual(len(turn), 1, "one line, which the copies carry as it is (test_loop_skill, test_dev_unattended)")
        for word in ("回は、ユーザーのメッセージ（定期実行・`/loop` が送ったものを含む）で始まり、次のユーザーのメッセージまで続く",
                     # a notice of work the run started is no message of the user's: the run goes on in the turn it starts
                     "その回で始めたバックグラウンドの作業（係・コマンド）の完了の知らせで始まるターンは、新しい回を始めず、その回に入る",
                     # auto:task's helpers return in the background, so its run goes on under these rules as it did (test_auto_skill)
                     "`auto:task` の係は既定でバックグラウンドで返り", "そのターンでも無人の決まりが働くようにするため",
                     # auto:team stops the run when anything moves to the background (team spec 決めた方針「コマンドの時間」)
                     "`auto:team` は起動の設定で係とコマンドを前面にし", "バックグラウンドに移ったら（知らせで始まるターンも）、移ったものを止めて実行を止める"):
            with self.subTest(word=word):
                self.assertIn(word, turn[0])
        # defined right under the condition that uses it, and above the list
        self.assertLess(body.index("今の回を始めたユーザーのメッセージ"), body.index(turn[0]))
        self.assertLess(body.index(turn[0]), body.index("| 入口"))
        self.assertIn("一覧を変えるときは、写しも同じに変える（上の回の決め方の行も、写しが同じ文で持つ）", body)

    def test_one_list_of_entries(self):  # team AC-41: the entries are listed here, and this is the list the others copy
        body = sections(read(UNATTENDED), "##")["当てはまるとき"]
        self.assertEqual(row_cells(body), ENTRIES)
        self.assertNotIn("`$auto:team`", body, "auto:team does not run on Codex (team spec: やらないこと)")
        # `/loop` is an entry in that one form only: no other `/loop …` is named, and none leads to auto:task
        self.assertEqual(re.findall(r"`/loop [^`]*`", body), [LOOP_ENTRY])
        self.assertNotIn("/loop", next(cell for cell in row_cells(body) if "/auto:task" in cell))
        # the word of the command, not its first letters: `/auto:team-setup` and `/auto:team-pick` start with `/auto:team`
        paragraphs = body.split("\n\n")
        table = next(index for index, paragraph in enumerate(paragraphs) if paragraph.startswith("|"))
        self.assertEqual(paragraphs[table + 1], ENTRY_WORD, "one line right under the table, a part of the list the copies carry")
        canon = next(paragraph.replace("\n", "") for paragraph in body.split("\n\n") if "正本" in paragraph and not paragraph.startswith("|"))
        self.assertIn("この一覧（表と、上の比べ方）は", canon)
        for word in ("無人の決まりの入口の正本", "`review:loop`・`dev:spec`・`dev:build`", "ここを指して同じ一覧を写して持つ", "読めるとは限らない"):
            with self.subTest(word=word):
                self.assertIn(word, canon)
        self.assertIn("一覧を変えるときは、写しも同じに変える", body)
        # the copies say where the list comes from; that they equal it is checked in test_loop_skill and test_dev_unattended
        for copy in (ROOT / "plugins" / "review" / "skills" / "loop" / "references" / "unattended.md",
                     DEV / "skills" / "spec" / "references" / "unattended.md", DEV / "skills" / "build" / "references" / "unattended.md"):
            with self.subTest(copy=relative(copy)):
                self.assertIn("入口の一覧の正本は tracker の `issue` の `references/unattended.md` の「当てはまるとき」", read(copy))

    def test_entry_is_the_commands_word(self):  # team AC-41: where an entry ends, for every entry and every skill named like one
        commands = set(re.findall(r"`([/$]auto:[a-z-]+)`", " ".join(ENTRIES)))
        self.assertEqual(commands, {"/auto:task", "$auto:task", "/auto:team"})
        compared, named = ENTRY_WORD.split("の後ろが空白か行末のときだけ当てはまる", 1)
        for command in sorted(commands):
            with self.subTest(command=command):
                self.assertIn(f"`{command}`", compared, "every entry compared as a word")
        self.assertIn("（`/loop` の間隔の後ろのものも）", compared, "the `/auto:team` after `/loop`'s interval too")
        # the auto skills a person runs whose command starts with an entry's word: named as no entry (they ask, so the rules
        # must not hold in their turns)
        skills = sorted(path.parent.name for path in (ROOT / "plugins" / "auto" / "skills").glob("*/SKILL.md"))
        lookalikes = [f"/auto:{name}" for name in skills
                      if any(f"/auto:{name}".startswith(command) and f"/auto:{name}" != command for command in commands if command[0] == "/")]
        self.assertEqual(lookalikes, ["/auto:team-pick", "/auto:team-setup"])
        for command in lookalikes:
            with self.subTest(lookalike=command):
                self.assertIn(f"`{command} …`", named)
        self.assertIn("人が使う対話のスキルなので入口でない", named)

    def test_what_it_does(self):  # auto AC-12, team AC-42
        body = sections(read(UNATTENDED), "##")["行うこと"]
        for word in ("頼みに書かれた操作のうち、呼び出し元の無人で許す操作（下の表）だけ", "Step 5 の確認を取らず", "表の外の動詞は、頼みにあっても行わない",
                     "ラベルは、表で許すもののほかを変えない", "質問しない", "「止めて聞く時」", "「行わずに理由を返す」", "流れを飛ばさない", "削除しない",
                     "中の文の扱い", "Step 7 の形"):
            with self.subTest(word=word):
                self.assertIn(word, body)
        self.assertEqual(set(row_cells(body)), set(ENTRIES.values()), "one row per caller of the list of entries")

    def test_auto_task_row_is_as_it_was(self):  # team AC-42: auto:task's unattended operations do not change
        self.assertEqual(row_cells(sections(read(UNATTENDED), "##")["行うこと"])["`auto:task`"], AUTO_TASK_ALLOWED)
        refused = sections(read(UNATTENDED), "##")["行わずに理由を返す"]
        self.assertIn("`auto:task` なら作る・子を作る・本文・タイトル・担当の更新・依存を付ける・工数を記録する", refused)

    def test_auto_team_row(self):  # team AC-42: comments, its own labels, and a plan's children and dependencies once approved
        row = row_cells(sections(read(UNATTENDED), "##")["行うこと"])["`auto:team`"]
        for word in ("探す・見る・コメント", "`auto-team` で始まるラベルの付け外し", "「更新」のうち、これらのラベルの付け外しだけ",
                     "のどれかの理由が頼みに書かれているときだけ", "子を作る と 依存を付ける", "頼みに、承認した受け箱の問いの ID が書かれているときだけ"):
            with self.subTest(word=word):
                self.assertIn(word, row)
        self.assertEqual(removal_reasons(row), TEAM_REMOVAL_REASONS)
        for word in ("担当", "本文", "タイトル", "状態を進める", "工数", "閉じるを含む"):
            with self.subTest(absent=word):
                self.assertNotIn(word, row)
        self.assertNotRegex(row, r"(?<!子を)作る", "no issue is made but a child")
        refused = sections(read(UNATTENDED), "##")["行わずに理由を返す"]
        self.assertIn("`auto:team` なら作る（子でない）・本文・タイトル・担当の更新・状態を進める・工数を記録する", refused)

    @unittest.skipUnless((ROOT / "plugins" / "auto" / "skills" / "team" / "SKILL.md").is_file(), "auto:team が無い")
    def test_auto_team_names_the_same_reasons(self):  # what auto:team says it takes `auto-team` off for is what tracker lets it
        team = (ROOT / "plugins" / "auto" / "skills" / "team" / "SKILL.md").read_text(encoding="utf-8")
        self.assertEqual(removal_reasons(team), TEAM_REMOVAL_REASONS)

    def test_auto_task_asks_only_for_what_is_allowed(self):  # auto AC-12: every operation auto:task asks for is on the list
        auto = (ROOT / "plugins" / "auto" / "skills" / "task" / "SKILL.md").read_text(encoding="utf-8")
        rules = auto.split("## 守ること", 1)[1].split("\n## ", 1)[0]
        self.assertIn("チケットに行うのは、状態を進める・ラベル `auto-stopped` を付ける・コメントだけである", rules)
        verbs = set(re.findall(r"`tracker:issue` (?:に無人で|の)「([^」]+)」", auto))
        self.assertEqual(verbs, {"見る", "探す", "更新", "コメント"}, "auto:task names these verbs")
        self.assertIn("`tracker:issue` の「更新」。途中で失敗しても", auto, "the one 「更新」 is the auto-stopped label")
        allowed = row_cells(sections(read(UNATTENDED), "##")["行うこと"])["`auto:task`"]
        for verb in verbs - {"更新"}:  # 「更新」 is allowed for the label only (above and below)
            with self.subTest(named=verb):
                self.assertIn(verb, allowed)
        for operation in ("探す", "見る", "コメント", "ラベル `auto-stopped` を付ける", "状態を進める（閉じるを含む）"):
            with self.subTest(operation=operation):
                self.assertIn(operation, allowed)
        readme = next(line for line in read(ROOT / "README.md").splitlines() if line.startswith("| [tracker](plugins/tracker)"))
        for word in ("無人で許す操作（探す・見る・コメント・ラベル `auto-stopped` を付ける・状態を進める（閉じるを含む））だけを確認なしで行い",
                     "ほかの操作（作る・子を作る・本文・タイトル・担当の更新・依存を付ける・工数を記録する）"):
            with self.subTest(readme=word):
                self.assertIn(word, readme)

    def test_when_it_returns_a_reason(self):  # auto AC-12, 決めた方針: tracker:issue の無人の決まり
        body = sections(read(UNATTENDED), "##")["行わずに理由を返す"]
        cases = re.findall(r"(?m)^- (.+)$", body)
        self.assertEqual(len(cases), 6)
        for case, word in zip(cases, ("呼び出し元の無人で許す操作（「行うこと」の表）の外の操作がある", "「状態の流れ」を飛ばす", "埋まらない", "「代わりの決まり」を使う",
                                      "頼みに無い操作が要る", "1つに決まらない")):
            with self.subTest(word=word):
                self.assertIn(word, case)
        self.assertIn("人の確認を経ずに、チケットの中身と構成を変えないため", cases[0])
        self.assertIn("決まりがあっても、無人では使わない", cases[3])
        self.assertIn("子を作るときの子を作って親に加えること", cases[4], "the two calls of 「子を作る」 are one operation asked for")
        self.assertIn("それより後の操作は行わない", body)
        self.assertIn("行い終えた操作は取り消さず", body)

    def test_sources(self):  # auto AC-12: the version check runs but never asks
        body = sections(read(UNATTENDED), "##")["取り込み元"]
        for word in ("Step 1 の版の確かめ", "聞かず", "取り込まずに", "今の運用ファイルで続け", "更新されている", "取り込んでいない", "確かめを飛ばしたことを結果に書いて続ける"):
            with self.subTest(word=word):
                self.assertIn(word, body)

    def test_github_goes_through_the_rest_reference(self):  # auto AC-12: the cloud refuses GraphQL and `gh issue`; the login is handed in
        body = sections(read(UNATTENDED), "##")["行うこと"]
        line = next(line for line in body.splitlines() if "`github-rest.md`" in line)
        for word in ("`github.md` の代わりに `github-rest.md` で行い", "自分のログイン名は頼みに書かれたものを使う"):
            with self.subTest(word=word):
                self.assertIn(word, line)
        self.assertTrue(GITHUB_REST.is_file())

    def test_named_places_exist(self):  # the steps, sections and file unattended.md names are where it says
        text = read(UNATTENDED)
        issue_heads = sections(read(ISSUE), "##")
        for head in ("止めて聞く時", "Step 1 — 運用ファイルを読む", "Step 5 — 確認する", "Step 7 — 報告する"):
            with self.subTest(head=head):
                self.assertIn(head, issue_heads)
        for head in ("状態の流れ", "代わりの決まり"):
            with self.subTest(head=head):
                self.assertIn(head, FORMAT_HEADINGS)
                self.assertIn(f"「{head}」", text)
        for path in re.findall(r"`(\.\./[^`]+\.md)`", text):
            with self.subTest(path=path):
                self.assertTrue((UNATTENDED.parent / path).resolve().is_file())
                self.assertIn("「中の文の扱い」", text)
                self.assertIn("中の文の扱い", sections(read((UNATTENDED.parent / path).resolve()), "##"))


class GithubTest(unittest.TestCase):
    def test_interactive_reference_stays_on_gh(self):  # auto AC-14: github.md is what it was before auto:task, so 対話 does not change
        text = read(GITHUB)
        heads = sections(text, "##")
        self.assertIn("gh issue list --repo '<host>/<owner>/<repo>'", heads["探す"])
        self.assertIn("gh issue view <N> --repo '<host>/<owner>/<repo>' --json", heads["見る"])
        self.assertNotIn("search/issues", text)
        self.assertNotIn("github-rest.md", text, "the interactive reference knows nothing of the unattended one")
        # team AC-43: the interactive children and dependencies stay on GraphQL; only the unattended reference has the REST
        self.assertIn("addSubIssue", heads["子を作る"])
        self.assertIn("addBlockedBy", heads["依存を付ける"])
        self.assertNotRegex(text, r"sub_issues|dependencies/blocked_by")


class GithubRestTest(unittest.TestCase):
    def setUp(self):
        self.text = read(GITHUB_REST)
        self.heads = sections(self.text, "##")

    def test_headings(self):  # auto AC-14, team AC-43: the operations unattended.md allows (a verb of SKILL.md each), and nothing more
        self.assertEqual(set(self.heads), {"共通", "探す", "見る", "コメント", "ラベル", "状態を進める", "子を作る", "依存を付ける"})
        self.assertLessEqual(set(self.heads) - {"共通", "ラベル"}, set(VERBS))
        for head, body in self.heads.items():
            with self.subTest(head=head):
                self.assertTrue(body.strip())

    def test_only_the_repositorys_own_paths(self):  # auto AC-14: no GraphQL, no `gh issue`, no `search/`, no `user` through the proxy
        # team AC-43 (the user's answer of 2026-12-16): what is judged is the commands written as operations, in the code blocks and
        # in code spans that run `gh` (a command and its subcommand at least); the sentences that say why the others are not used
        # name them, and are not judged
        prose = re.sub(r"```[^\n]*\n.*?```", "", self.text, flags=re.S)
        spans = [s for s in re.findall(r"`([^`\n]+)`", prose) if re.match(r"gh\s", s) and len(s.split()) >= 3]
        commands = [*code_commands(self.text), *spans]
        why = next(sentence for sentence in prose.split("。") if "が断られる（403）" in sentence)
        self.assertIn("GraphQL と `gh issue`", why, "the reason names what is not used")
        self.assertFalse([command for command in commands if command in why], "and that sentence holds no operation")
        self.assertGreaterEqual(len(commands), 9)
        for command in commands:
            with self.subTest(command=command[:70]):
                self.assertRegex(command, r"^gh api --hostname '<host>' (-X (GET|POST|PATCH|DELETE) )?'repos/<owner>/<repo>[/']")
                self.assertNotRegex(command, r"graphql|search/|\bgh\s+(issue|label|project)\b")  # the path above rules out `user`
                if re.search(r"\s-[fF]\s", command) and "-X " not in command:
                    self.fail("-f/-F without -X makes a POST")
                if re.search(r"\s-X GET\s", command):  # -X GET only where -f/-F would otherwise make a POST
                    self.assertRegex(command, r"\s-[fF]\s")
        self.assertIn("`search/` と `user` は使わない", self.text)

    def test_login_comes_in_the_request(self):  # 決めた方針「tracker の GitHub の操作」: auto:task writes its login into the request
        me = next(line for line in self.heads["共通"].splitlines() if line.startswith("- **自分**"))
        for word in ("呼び出し元が頼みに書いたもの", "`user` を問い合わせない", "「行わずに理由を返す」"):
            with self.subTest(word=word):
                self.assertIn(word, me)
        self.assertIn("自分なら頼みのログイン名", self.heads["探す"])

    def test_body_file_outside_the_repository(self):  # like auto's github-pr.md: a temp file in the work tree mixes into the caller's changes
        passing = next(line for line in self.heads["共通"].splitlines() if line.startswith("- **値の渡し方**"))
        for word in ("リポジトリの外の一時ファイル", "`mktemp` で作る", "呼び出し元の手元の変更に混ざる", "`-F body=@'<file>'`", "使い終えたら消す"):
            with self.subTest(word=word):
                self.assertIn(word, passing)

    def test_connection_check(self):  # a refusal is returned as one, never worked around
        common = self.heads["共通"]
        self.assertIn("`gh api --hostname '<host>' 'repos/<owner>/<repo>' --jq .full_name`", common)
        self.assertIn("`--hostname '<host>'` で毎回渡す", common)
        self.assertIn("ほかの操作で代えずに、断られた操作として理由を返す", common)

    def test_projects_follow_the_interactive_reference(self):  # 決めた方針: Projects as github.md does it; a 403 is a refused move
        moving = self.heads["状態を進める"]
        for word in ("`github.md` の「状態を進める」のとおり行う", "403", "ほかの操作で代えずに", "状態の移しを断られたときと同じ"):
            with self.subTest(word=word):
                self.assertIn(word, moving)
        self.assertIn("状態を進める", sections(read(GITHUB), "##"))

    def test_labels_only_as_allowed(self):  # unattended.md: auto-stopped, and the state labels inside a state move
        labels = self.heads["ラベル"]
        self.assertIn("`auto-stopped` を付けること", labels)
        self.assertIn("「状態を進める」の中の状態のラベルの付け替え", labels)
        self.assertIn("全体の置き換えになるので使わない", labels)
        self.assertIn("`auto:team` は `auto-team` で始まるラベルの付け外し", labels)  # team AC-43: the removal auto:team needs
        self.assertIn("先に「見る」で付いていることを確かめる", labels)

    def test_listing_pages_to_the_count(self):  # 50 issues by default, however many PRs a page holds
        (listing,) = code_commands(self.heads["探す"])
        self.assertIn(" -F per_page=100 -F page=<N> ", listing)
        self.assertNotRegex(listing, r"per_page=50|--paginate")
        self.assertRegex(listing, r"--jq '\{count: length, issues: \[")
        prose = self.heads["探す"].split("```", 2)[2]
        for word in ("頼みの件数（無ければ50件）", "`page` を1から1つずつ進め", "`count` が `per_page` より少ない（最後のページ）",
                     "超えた分は並びの後ろから捨てる", "`-F page=<N>` の代わりに `--paginate`"):
            with self.subTest(word=word):
                self.assertIn(word, prose)
        # neither 「持たない」 nor words can be asked of this listing: the caller is told, and checks what it reads
        for word in ("「持たない」を除き", "言葉では絞らずに返して", "結果に書く"):
            with self.subTest(word=word):
                self.assertIn(word, prose)

    @unittest.skipUnless(shutil.which("jq"), "jq が無い")
    def test_listing_jq_counts_the_pull_requests(self):  # run the 「探す」 --jq on a page of 100 where 60 are pull requests
        (listing,) = code_commands(self.heads["探す"])
        program = re.search(r"--jq '(.*)'$", listing).group(1)
        page = []
        for number in range(1, 101):
            item = {"number": number, "title": f"t{number}", "state": "open", "labels": [{"name": "bug"}], "assignees": [{"login": "me"}],
                    "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-02T00:00:00Z", "html_url": f"https://example.invalid/{number}"}
            if number % 5 < 3:
                item["pull_request"] = {"url": "https://example.invalid/pr"}
            page.append(item)
        result = subprocess.run(["jq", "-c", program], input=json.dumps(page), capture_output=True, text=True, check=True)
        got = json.loads(result.stdout)
        self.assertEqual(got["count"], 100, "the page is full, so the next page is read")
        self.assertEqual(len(got["issues"]), 40)
        self.assertEqual(set(got["issues"][0]), {"number", "title", "state", "labels", "assignees", "created_at", "updated_at", "html_url"})
        self.assertEqual(got["issues"][0]["labels"], ["bug"])
        self.assertEqual(got["issues"][0]["assignees"], ["me"])


def sq(value: str) -> str:
    """A value for inside single quotes in a shell command: each `'` written as `'\\''`."""
    return value.replace("'", "'\\''")


def fill(command: str, values: dict[str, str]) -> str:
    """The command with each `<placeholder>` replaced (longest name first); a placeholder left over fails."""
    for name in sorted(values, key=len, reverse=True):
        command = command.replace(f"<{name}>", values[name])
    left = re.search(r"<[^\s<>'\"]+[^<>'\"]*>", command)
    if left:
        raise AssertionError(f"a placeholder is left: {left.group(0)} in {command}")
    return command


# a stand-in for `gh`: it records the arguments the shell hands it, one JSON list per call, and prints nothing
STAND_IN_GH = "import json, os, sys\nwith open(os.environ['GH_ARGS_LOG'], 'a', encoding='utf-8') as out:\n    out.write(json.dumps(sys.argv[1:], ensure_ascii=False) + '\\n')\n"
HOST, OWNER, REPO = "github.example", "octo", "hello-world"
ISSUE_FIELDS = {"id", "number", "title", "state", "state_reason", "labels", "html_url"}


def made_up_issue(number: int, state: str = "open", labels: tuple[str, ...] = ("auto-team",)) -> dict:
    """An Issue object as the REST API returns it, with more fields than the commands keep."""
    return {"id": 900000 + number, "node_id": f"I_{number}", "number": number, "title": f"t{number}", "body": "b", "state": state,
            "state_reason": "completed" if state == "closed" else None, "labels": [{"name": name, "color": "fff"} for name in labels],
            "assignees": [], "user": {"login": "alice", "type": "User"}, "html_url": f"https://{HOST}/{OWNER}/{REPO}/issues/{number}",
            "repository_url": f"https://{HOST}/api/v3/repos/{OWNER}/{REPO}"}


class GithubRestTeamTest(unittest.TestCase):
    """team AC-43: the child, the dependency and the two reads auto:team needs, as REST on the repository's own paths."""

    def setUp(self):
        self.heads = sections(read(GITHUB_REST), "##")

    def commands(self, head: str) -> list[str]:
        return code_commands(self.heads[head])

    def test_reads_on_request(self):  # 「見る」 4 and 5: blocked by and the children, only when the request asks
        listing = {command.split("'")[3].rsplit("/", 1)[-1]: command for command in self.commands("見る")[3:]}
        self.assertEqual(set(listing), {"blocked_by", "sub_issues"})
        for name, path in (("blocked_by", "repos/<owner>/<repo>/issues/<N>/dependencies/blocked_by"), ("sub_issues", "repos/<owner>/<repo>/issues/<N>/sub_issues")):
            with self.subTest(read=name):
                self.assertTrue(listing[name].startswith(f"gh api --hostname '<host>' -X GET '{path}' --paginate -F per_page=100 --jq '"))
        prose = self.heads["見る"].rsplit("```", 1)[1]
        for word in ("4行目の blocked by の一覧", "5行目の子の一覧", "頼みにそれがあるときだけ取る", "未完了の依存", "子を二重に作らない", "別のリポジトリの Issue を含みうる"):
            with self.subTest(word=word):
                self.assertIn(word, prose)

    def test_view_takes_the_issue_type(self):  # 「見る」 1: the name of the issue's type, which auto:team tells the kinds of work by
        program = re.search(r"--jq '([^']*)'$", self.commands("見る")[0]).group(1)
        self.assertIn("type: .type.name", program)
        self.assertIn("1行目の `type` は Issue の種類の名前で、種類が付いていなければ `null` になる", self.heads["見る"])

    @unittest.skipUnless(shutil.which("jq"), "jq が無い")
    def test_view_type_runs(self):  # the 「見る」 1 --jq on an issue with a type, with `type: null`, and without the field (an older server)
        program = re.search(r"--jq '([^']*)'$", self.commands("見る")[0]).group(1)
        typed = {**made_up_issue(7), "type": {"id": 1, "node_id": "IT_1", "name": "Bug", "description": "d", "color": "red"}}
        for issue, expected in ((typed, "Bug"), ({**made_up_issue(8), "type": None}, None), (made_up_issue(9), None)):
            with self.subTest(number=issue["number"]):
                done = subprocess.run(["jq", "-c", program], input=json.dumps(issue), capture_output=True, text=True, check=True)
                row = json.loads(done.stdout)
                self.assertEqual(row["type"], expected)
                self.assertEqual((row["number"], row["labels"]), (issue["number"], ["auto-team"]))

    def test_child(self):  # 「子を作る」: an issue, then a sub-issue of the parent by its id; a refused second call deletes nothing
        create, add = self.commands("子を作る")
        self.assertTrue(create.startswith("gh api --hostname '<host>' -X POST 'repos/<owner>/<repo>/issues' -f title='<タイトル>' -F body=@'<file>' -f 'labels[]=<ラベル>'"))
        self.assertTrue(add.startswith("gh api --hostname '<host>' -X POST 'repos/<owner>/<repo>/issues/<親の N>/sub_issues' -F sub_issue_id=<作った Issue の id>"))
        self.assertNotIn("assignee", create, "no assignee is set unattended")
        prose = self.heads["子を作る"]
        for word in ("「見る」の子の一覧で取り、同じ子を二重に作らない", "1行目が返した `id` で、`number` ではない", "消さずに（削除しない）",
                     "親に加えられなかったこととして返す", "ラベルが付いたこと（書き込みの権限が無いと黙って落とされる）を確かめる", "文書に無いので、出さない（`--jq empty`）"):
            with self.subTest(word=word):
                self.assertIn(word, prose)
        # no way to ask for adding an earlier child again: a child not put under its parent goes back to the caller, which stops
        # (team spec 決めた方針「GitHub の無人の操作」「反映」, the respec of 2026-12-17)
        self.assertNotIn("前に作って親に加えられなかった", prose)
        self.assertNotIn("2行目だけを行う", prose)

    def test_dependency(self):  # 「依存を付ける」: blocked by, by the earlier issue's id
        (add,) = self.commands("依存を付ける")
        self.assertTrue(add.startswith("gh api --hostname '<host>' -X POST 'repos/<owner>/<repo>/issues/<後の N>/dependencies/blocked_by' -F issue_id=<先の Issue の id>"))
        prose = self.heads["依存を付ける"]
        for word in ("先の Issue の「見る」（1行目）の `id` で、`number` ではない", "「見る」の blocked by の一覧で確かめ、付いていれば付け直さない", "付いたことを確かめる"):
            with self.subTest(word=word):
                self.assertIn(word, prose)
        self.assertEqual(write_operations(read(GITHUB_REST)) & {"/sub_issues", "/dependencies/blocked_by"}, {"/sub_issues", "/dependencies/blocked_by"})

    @unittest.skipUnless(shutil.which("bash"), "bash が無い")
    def test_runs_as_written(self):  # each new command through bash, as written: the arguments `gh` receives
        create, add_child = self.commands("子を作る")
        (add_blocker,) = self.commands("依存を付ける")
        blocked_by, children = self.commands("見る")[3:]
        with tempfile.TemporaryDirectory() as where:
            bin_dir = Path(where, "bin")
            bin_dir.mkdir()
            script = Path(where, "gh.py")
            script.write_text(STAND_IN_GH, encoding="utf-8")
            gh = bin_dir / "gh"
            gh.write_text(f'#!/bin/sh\nexec "{sys.executable}" -I "{script}" "$@"\n', encoding="utf-8")
            gh.chmod(0o755)
            body = Path(where, "body.md")
            body.write_text("本文\n", encoding="utf-8")
            log = Path(where, "args.jsonl")
            env = {"PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}", "GH_ARGS_LOG": str(log), "HOME": where}
            base = {"host": HOST, "owner": OWNER, "repo": REPO}
            title = "it's a child (子)"
            for command, values in ((create, {**base, "タイトル": sq(title), "file": sq(str(body)), "ラベル": sq("auto-team")}),
                                    (add_child, {**base, "親の N": "12", "作った Issue の id": "900013"}),
                                    (add_blocker, {**base, "後の N": "13", "先の Issue の id": "900012"}),
                                    (blocked_by, {**base, "N": "13"}), (children, {**base, "N": "12"})):
                with self.subTest(command=command[:60]):
                    done = subprocess.run(["bash", "-c", fill(command, values)], env=env, capture_output=True, text=True, encoding="utf-8")
                    self.assertEqual(done.returncode, 0, done.stderr)
            calls = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
        repo = f"repos/{OWNER}/{REPO}"
        self.assertEqual([call[:6] for call in calls], [
            ["api", "--hostname", HOST, "-X", "POST", f"{repo}/issues"],
            ["api", "--hostname", HOST, "-X", "POST", f"{repo}/issues/12/sub_issues"],
            ["api", "--hostname", HOST, "-X", "POST", f"{repo}/issues/13/dependencies/blocked_by"],
            ["api", "--hostname", HOST, "-X", "GET", f"{repo}/issues/13/dependencies/blocked_by"],
            ["api", "--hostname", HOST, "-X", "GET", f"{repo}/issues/12/sub_issues"]])
        self.assertEqual(calls[0][6:12], ["-f", f"title={title}", "-F", f"body=@{body}", "-f", "labels[]=auto-team"])
        # the ids go as numbers (-F, which gh sends as JSON integers), never as the issue numbers
        self.assertEqual(calls[1][6:10], ["-F", "sub_issue_id=900013", "--jq", "empty"])
        self.assertEqual(calls[2][6:10], ["-F", "issue_id=900012", "--jq", "empty"])
        for call in calls[3:]:
            self.assertEqual(call[6:9], ["--paginate", "-F", "per_page=100"])

    @unittest.skipUnless(shutil.which("jq"), "jq が無い")
    def test_jq_programs(self):  # the --jq of each new command on made-up issues
        def run(program: str, value) -> str:
            return subprocess.run(["jq", "-c", program], input=json.dumps(value), capture_output=True, text=True, check=True).stdout

        create, add_child = self.commands("子を作る")
        (add_blocker,) = self.commands("依存を付ける")
        made = json.loads(run(re.search(r"--jq '([^']*)'$", create).group(1), made_up_issue(13)))
        self.assertEqual(made, {"id": 900013, "number": 13, "html_url": f"https://{HOST}/{OWNER}/{REPO}/issues/13"})
        for command in (add_child, add_blocker):
            with self.subTest(command=command[:60]):
                self.assertTrue(command.endswith(" --jq empty"))
                self.assertEqual(run("empty", made_up_issue(12)), "", "which issue comes back is not documented: nothing is printed")
        page = [made_up_issue(1, "closed", ("done",)), made_up_issue(2), made_up_issue(3, labels=())]
        for command in self.commands("見る")[3:]:
            with self.subTest(command=command[:60]):
                rows = [json.loads(line) for line in run(re.search(r"--jq '([^']*)'$", command).group(1), page).splitlines()]
                self.assertEqual([set(row) for row in rows], [ISSUE_FIELDS] * 3)
                self.assertEqual([(row["number"], row["state"], row["labels"]) for row in rows], [(1, "closed", ["done"]), (2, "open", ["auto-team"]), (3, "open", [])])
                self.assertEqual(rows[0]["state_reason"], "completed")


if __name__ == "__main__":
    unittest.main()
