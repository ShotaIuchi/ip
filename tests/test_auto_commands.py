"""Runs every command of auto:task's documents as written (docs/specs/2026-12-04-auto-task.md, AC-34).

The commands are taken out of the documents: every line of every ```bash block, and every inline code span that is a whole
command (it starts with `gh `, `git ` or `jq ` and holds a `'`, a `<placeholder>` or a `--jq`; `gh pr` or `git status` name
a tool and are not taken). The documents are SKILL.md and every file of its references/ (github-pr.md, checks.md, git.md,
git-history.md and prepare.md hold the blocks; SKILL.md and subagents.md hold commands only inline), and the tracker's
github-rest.md, the unattended GitHub reference auto:task's tracker calls go through. Each command is keyed by its file and
its exact text with the placeholders, never by its position, so the prose around it can change freely. A run fills the
placeholders from a table (one left over fails, a list such as `'<パス>' '<パス>'` is written out for the paths at hand)
and runs the line through `bash -c` as written:
- git, in scratch repositories under a temporary directory (a bare `origin`, a repository that pushes to it, clones and
  worktrees of it) with none of the person's or the system's git settings, and TMPDIR inside the temporary directory;
- `gh api`, through a fake `gh` written once for the module into a temporary directory and put first on PATH (the real
  one is never reached: every test checks that `gh` resolves to the fake, and nothing is added to the repository). The fake
  takes the flags the documents use (`--hostname`, `-X`, `-f`, `-F` with `@<file>`, `key[]=` lists, `--paginate`, `-H`,
  `--jq`), refuses a path or a value that still holds a `<`, a path outside `repos/` (except `user`) or with a character
  left unencoded, takes `-f`/`-F` without `-X` as a POST as gh does (so a read missing `-X GET` finds no fixture, and each
  call records the method it took), serves JSON fixtures chosen by method and path (as several pages under `--paginate`,
  the `--jq` program applied to each page, printed like gh prints into a pipe: strings raw, other values compact JSON),
  serves the file text for the raw accept header, and records every call for the tests to assert (each test has its own
  fixtures and record, named by FAKE_GH_ROUTES and FAKE_GH_LOG);
- jq one-liners on prepared values.
What each run asserts comes from the prose around the command: which items a `select` keeps and which it drops (the
fixtures hold both), what a `// []` gives when the field is there and when it is not, which marks must be equal, what is
pushed, fetched or removed. CommandListTest fails while a command of the documents has no run (or a run names a command
the documents no longer have), so a command whose text changes fails until its run is updated. EXEMPT lists the commands
that cannot run, each with its reason; it is empty: the form `git -C '<作業場所>' <サブコマンド>` of subagents.md runs with
real subcommands, and `(cd '<作業場所>' && <依存を入れるコマンド>)` with a harmless command. A class or test whose tool is
missing is skipped with that tool's name.
"""

from __future__ import annotations

import functools
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TASK = ROOT / "plugins" / "auto" / "skills" / "task"
REFERENCES = TASK / "references"
TRACKER_REST = ROOT / "plugins" / "tracker" / "skills" / "issue" / "references" / "github-rest.md"
DOCUMENTS = {"SKILL.md": TASK / "SKILL.md", **{path.name: path for path in sorted(REFERENCES.glob("*.md"))}, TRACKER_REST.name: TRACKER_REST}
FENCE = re.compile(r"^[ \t]*```([^\n]*)\n(.*?)^[ \t]*```[ \t]*$", re.S | re.M)
# a placeholder left after filling: `<` and a letter (`<!-- auto:task ` in a jq string is not one)
LEFT_OVER = re.compile(r"<[^\s<>!\"'][^<>\"']*>")


def commands_in(text: str) -> list[str]:
    """Every line of every ```bash block (a `\\` line end joins the next line, as bash joins it), then every inline code
    span that is a whole command: it starts with `gh `, `git ` or `jq ` and holds a `'`, a `<placeholder>` or a `--jq`."""
    found = []
    for match in FENCE.finditer(text):
        if match.group(1).strip() == "bash":
            joined = re.sub(r"\\\n", "", match.group(2))  # bash drops a backslash-newline
            found += [line.strip() for line in joined.splitlines() if line.strip()]
    prose = FENCE.sub(lambda match: "" if match.group(1).strip() == "bash" else match.group(0), text)
    for span in re.findall(r"`([^`\n]+)`", prose):
        if re.match(r"(gh|git|jq) ", span) and ("'" in span or re.search(r"<[^<>\s]", span) or " --jq " in span):
            found.append(span)
    return found


COLLECTED: dict[tuple[str, str], None] = {(name, command): None for name, path in DOCUMENTS.items()
                                           for command in commands_in(path.read_text(encoding="utf-8"))}

# The commands, by file and exact text. A text here that a document no longer has fails CommandListTest.
# SKILL.md
SKILL_REPO = ('SKILL.md', 'gh api repos/<owner>/<repo>')
SKILL_LS_CLAUDE = ('SKILL.md', "git ls-remote origin 'refs/heads/claude/*'")
SKILL_LS_KEY = ('SKILL.md', "git ls-remote origin 'refs/heads/claude/<ブランチ名のキー>--*'")
SKILL_MERGE_BASE = ('SKILL.md', "git -C '<作業場所>' merge-base 'origin/<ベース>' HEAD")
SKILL_LOG = ('SKILL.md', "git -C '<作業場所>' log")
# checks.md
CHECKS_ACTIVITY = ('checks.md', "gh api -X GET 'repos/<owner>/<repo>/activity' --paginate -F per_page=100 -f ref='refs/heads/<PR のブランチ>' --jq '.[] | {activity_type, before, after, timestamp, actor: .actor.login}'")
CHECKS_WORKFLOWS = ('checks.md', 'gh api -X GET \'repos/<owner>/<repo>/contents/.github/workflows\' -f ref=\'<head の sha | ベースの先頭の sha>\' --jq \'.[] | select(.type == "file") | .path\'')
CHECKS_WORKFLOW_RAW = ('checks.md', "gh api -X GET 'repos/<owner>/<repo>/contents/<パス>' -f ref='<head の sha | ベースの先頭の sha>' -H 'Accept: application/vnd.github.raw'")
CHECKS_PROTECTION = ('checks.md', "gh api 'repos/<owner>/<repo>/branches/<URL エンコードしたベース>' --jq '.protection.required_status_checks.contexts // []'")
CHECKS_RULES = ('checks.md', 'gh api \'repos/<owner>/<repo>/rules/branches/<URL エンコードしたベース>\' --jq \'[.[] | select(.type == "required_status_checks") | .parameters.required_status_checks[].context]\'')
CHECKS_RUNS = ('checks.md', "gh api -X GET 'repos/<owner>/<repo>/actions/runs' --paginate -F per_page=100 -f head_sha='<比べるコミットの sha>' --jq '.workflow_runs[] | {check_suite_id, event, path}'")
CHECKS_BASE_SHA = ('checks.md', "git rev-parse 'origin/<ベース>'")
CHECKS_PARENT_SHA = ('checks.md', "git rev-parse '<head の sha>^1'")
CHECKS_RUN_OUTPUT = ('checks.md', "gh api 'repos/<owner>/<repo>/check-runs/<id>' --jq .output")
CHECKS_JOB_LOGS = ('checks.md', "gh api 'repos/<owner>/<repo>/actions/jobs/<id>/logs'")
# git-history.md
HISTORY_LS_CLAUDE = ('git-history.md', "git ls-remote origin 'refs/heads/claude/*'")
HISTORY_TRAILERS = ('git-history.md', "git log --format='%H %(trailers:key=Auto-Task,valueonly,separator=%x2C)' 'origin/<既定のブランチ>..origin/<ブランチ>'")
HISTORY_APPROVED_IS_ANCESTOR = ('git-history.md', "git merge-base --is-ancestor '<承認の commit_id>' '<head の sha>'")
HISTORY_AFTER_APPROVAL = ('git-history.md', "git rev-list --parents '<承認の commit_id>..<head の sha>' --not 'origin/<ベース>'")
HISTORY_PARENT_ON_BASE = ('git-history.md', "git merge-base --is-ancestor '<親>' 'origin/<ベース>'")
HISTORY_MERGE_TREE = ('git-history.md', "git merge-tree --write-tree '<親1>' '<親2>'")
HISTORY_TREE = ('git-history.md', "git rev-parse '<コミット>^{tree}'")
# git.md
GIT_KEY = ('git.md', "printf '%s' '<キー>' | LC_ALL=C tr 'A-Z' 'a-z' | LC_ALL=C sed -E 's/[^a-z0-9]+/-/g; s/^-//; s/-$//'")
GIT_FORM = ('git.md', "printf '%s' '<ブランチ名>' | grep -Ezqx 'claude/[a-z0-9]+(-[a-z0-9]+)*--[a-z0-9]+(-[a-z0-9]+)*'")
GIT_MKTEMP = ('git.md', 'mktemp -d "${TMPDIR:-/tmp}/auto-task.XXXXXX"')
GIT_WORKTREE_ADD = ('git.md', "git worktree add --detach '<作業場所>' 'origin/<既定のブランチ | PR のブランチ | PR の無いブランチ>'")
GIT_TOPLEVEL = ('git.md', "git -C '<作業場所>' rev-parse --show-toplevel")
GIT_INSTALL = ('git.md', "(cd '<作業場所>' && <依存を入れるコマンド>)")
GIT_PUSH = ('git.md', "git -C '<作業場所>' push origin 'HEAD:refs/heads/<claude/<キー>--<短い名前> | PR のブランチ | PR の無いブランチ>'")
GIT_WORKTREE_REMOVE = ('git.md', "git worktree remove --force '<作業場所>'")
GIT_MARK_GIVEN = ('git.md', "git --literal-pathspecs -C '<作業場所>' -c core.quotePath=false ls-files --others --exclude-standard -z -- '<パス>' '<パス>' | git -C '<作業場所>' hash-object --stdin")
GIT_MARK_EXACT = ('git.md', "git -C '<作業場所>' -c core.quotePath=false ls-files --others --exclude-standard -z -- ':(literal)<パス>' ':(exclude,literal)<パス>/' ':(literal)<パス>' ':(exclude,literal)<パス>/' | git -C '<作業場所>' hash-object --stdin")
GIT_MARK_NEW = ('git.md', "git -C '<作業場所>' -c core.quotePath=false ls-files --others --exclude-standard -z -- ':(literal)<パス>' ':(exclude,literal)<パス>/' ':(literal)<パス>' ':(exclude,literal)<パス>/' | git --literal-pathspecs -C '<作業場所>' add -N --pathspec-from-file=- --pathspec-file-nul")
GIT_REVIEWED_MARK = ('git.md', "git -C '<作業場所>' diff --no-ext-diff --no-color --no-renames --full-index --src-prefix=a/ --dst-prefix=b/ '<分岐点>' | git -C '<作業場所>' hash-object --stdin")
GIT_STAGE = ('git.md', "git -C '<作業場所>' add -u")
GIT_COMMIT = ('git.md', "git -C '<作業場所>' commit -F '<メッセージのファイル>'")
GIT_COMMITTED_MARK = ('git.md', "git -C '<作業場所>' diff --no-ext-diff --no-color --no-renames --full-index --src-prefix=a/ --dst-prefix=b/ '<分岐点>' HEAD | git -C '<作業場所>' hash-object --stdin")
GIT_CHECK_REF_FORMAT = ('git.md', "git check-ref-format --branch '<名前>'")
GIT_ENCODE = ('git.md', "jq -rn --arg v '<名前>' '$v|@uri'")
# github-pr.md
PR_REPO = ('github-pr.md', "gh api 'repos/<owner>/<repo>' --jq '{full_name, default_branch, allow_squash_merge, allow_merge_commit, allow_rebase_merge}'")
PR_FIND_OPEN = ('github-pr.md', 'gh api -X GET \'repos/<owner>/<repo>/pulls\' --paginate -f state=open -F per_page=100 --jq \'.[] | select(.user.login == "<自分>" and (.head.ref | startswith("claude/")) and ((.body // "") | contains("<!-- auto:task "))) | {number, head: .head.ref, body, html_url, labels: [.labels[].name]}\'')
PR_FIND_CLOSED = ('github-pr.md', 'gh api -X GET \'repos/<owner>/<repo>/issues\' --paginate -f state=closed -f creator=\'<自分>\' -F per_page=100 --jq \'.[] | select(.pull_request and ((.body // "") | contains("<!-- auto:task ")) and (any(.labels[]; .name == "auto-task-done") | not)) | .number\'')
PR_FIND_BRANCH = ('github-pr.md', "gh api -X GET 'repos/<owner>/<repo>/pulls' -f head='<owner>:<ブランチ>' -f state=all --jq '.[] | {number, state, author: .user.login, body}'")
PR_READ = ('github-pr.md', "gh api 'repos/<owner>/<repo>/pulls/<N>' --jq '{number, author: .user.login, head: .head.ref, body, html_url, state, merged_at, closed_at, labels: [.labels[].name]}'")
PR_CREATE = ('github-pr.md', "gh api -X POST 'repos/<owner>/<repo>/pulls' -F title=@'<タイトルのファイル>' -f head='claude/<キー>--<短い名前>' -f base='<既定のブランチ>' -F body=@'<本文のファイル>' -F draft=false --jq '{number, html_url, author: .user.login}'")
PR_BODY_GET = ('github-pr.md', "gh api 'repos/<owner>/<repo>/pulls/<N>' | jq -j '.body // \"\"' > '<本文のファイル>'")
PR_BODY_PATCH = ('github-pr.md', "gh api -X PATCH 'repos/<owner>/<repo>/pulls/<N>' -F body=@'<本文のファイル>'")
PR_STATE = ('github-pr.md', "gh api 'repos/<owner>/<repo>/pulls/<N>' --jq '{state, merged, merged_at, closed_at, mergeable, mergeable_state, head_sha: .head.sha, head: .head.ref, base: .base.ref, requested_reviewers: [.requested_reviewers[].login], requested_teams: [.requested_teams[].slug]}'")
PR_CHECK_RUNS = ('github-pr.md', "gh api -X GET 'repos/<owner>/<repo>/commits/<head の sha>/check-runs' --paginate -F per_page=100 --jq '.check_runs[] | {id, name, status, conclusion, started_at, completed_at, html_url, app: .app.slug, suite: .check_suite.id}'")
PR_CHECK_SUITES = ('github-pr.md', "gh api -X GET 'repos/<owner>/<repo>/commits/<head の sha>/check-suites' --paginate -F per_page=100 --jq '.check_suites[] | {id, status, conclusion, created_at, app: .app.slug, latest_check_runs_count}'")
PR_STATUS = ('github-pr.md', "gh api 'repos/<owner>/<repo>/commits/<head の sha>/status' --jq '{state, total_count, statuses: [.statuses[] | {context, state, created_at, updated_at, target_url}]}'")
PR_REVIEWS = ('github-pr.md', "gh api -X GET 'repos/<owner>/<repo>/pulls/<N>/reviews' --paginate -F per_page=100 --jq '.[] | {id, user: .user.login, user_type: .user.type, state, commit_id, body, submitted_at, html_url}'")
PR_PERMISSION = ('github-pr.md', "gh api 'repos/<owner>/<repo>/collaborators/<login>/permission' --jq '{permission, role_name}'")
PR_LINE_COMMENTS = ('github-pr.md', "gh api -X GET 'repos/<owner>/<repo>/pulls/<N>/comments' --paginate -F per_page=100 --jq '.[] | {id, in_reply_to_id, user: .user.login, user_type: .user.type, body, path, line, created_at, updated_at, html_url}'")
PR_COMMENTS_READ = ('github-pr.md', "gh api -X GET 'repos/<owner>/<repo>/issues/<N>/comments' --paginate -F per_page=100 --jq '.[] | {id, user: .user.login, user_type: .user.type, app: .performed_via_github_app.slug, body, created_at, updated_at, html_url}'")
PR_COMMENT_WRITE = ('github-pr.md', "gh api -X POST 'repos/<owner>/<repo>/issues/<N>/comments' -F body=@'<本文のファイル>' --jq .html_url")
PR_REPLY = ('github-pr.md', "gh api -X POST 'repos/<owner>/<repo>/pulls/<N>/comments/<スレッドの先頭の id>/replies' -F body=@'<本文のファイル>' --jq .html_url")
PR_REQUEST_REVIEW = ('github-pr.md', "gh api -X POST 'repos/<owner>/<repo>/pulls/<N>/requested_reviewers' -f 'reviewers[]=<login>' --jq '[.requested_reviewers[].login]'")
PR_LABEL_ADD = ('github-pr.md', "gh api -X POST 'repos/<owner>/<repo>/issues/<N>/labels' -f 'labels[]=auto-task-done'")
PR_LABEL_REMOVE = ('github-pr.md', "gh api -X DELETE 'repos/<owner>/<repo>/issues/<N>/labels/auto-task-done'")
PR_UPDATE_BRANCH = ('github-pr.md', "gh api -X PUT 'repos/<owner>/<repo>/pulls/<N>/update-branch' -f expected_head_sha='<head の sha>'")
PR_MERGE = ('github-pr.md', "gh api -X PUT 'repos/<owner>/<repo>/pulls/<N>/merge' -f merge_method='<squash | merge | rebase>' -f sha='<head の sha>' --jq '{merged, sha, message}'")
PR_ME = ('github-pr.md', 'gh api user --jq .login')
# prepare.md
PREPARE_IS_SHALLOW = ('prepare.md', 'git rev-parse --is-shallow-repository')
PREPARE_FETCH = ('prepare.md', "git fetch origin '+refs/heads/*:refs/remotes/origin/*'")
PREPARE_UNSHALLOW = ('prepare.md', "git fetch --unshallow origin '+refs/heads/*:refs/remotes/origin/*'")
PREPARE_TOPLEVEL = ('prepare.md', 'git rev-parse --show-toplevel')
PREPARE_FINGERPRINT = ('prepare.md', "git rev-parse HEAD; git --no-optional-locks status --porcelain=v1 -z | git hash-object --stdin; git diff --no-ext-diff --no-textconv --no-color --binary HEAD | git hash-object --stdin; git -c core.quotePath=false ls-files --others --exclude-standard -z -- ':/' | xargs -0 git hash-object -- | git hash-object --stdin")
PREPARE_WORKTREES = ('prepare.md', 'git worktree list --porcelain')
PREPARE_FIND_OLD = ('prepare.md', "find '<パス>' -maxdepth 0 -mmin +1440")
PREPARE_REMOVE = ('prepare.md', "git worktree remove --force '<パス>'")
PREPARE_REPO = ('prepare.md', 'gh api repos/<owner>/<repo>')
PREPARE_ME = ('prepare.md', 'gh api user --jq .login')
# subagents.md
SUBAGENTS_GIT_FORM = ('subagents.md', "git -C '<作業場所>' <サブコマンド>")
# github-rest.md (tracker)
REST_SEARCH = ('github-rest.md', "gh api --hostname '<host>' -X GET 'repos/<owner>/<repo>/issues' -f state='<open | closed | all>' -f sort='<updated | created>' -f direction='<desc | asc>' -F per_page=100 -F page=<N> --jq '{count: length, issues: [.[] | select(.pull_request | not) | {number, title, state, labels: [.labels[].name], assignees: [.assignees[].login], created_at, updated_at, html_url}]}'")
REST_VIEW = ('github-rest.md', "gh api --hostname '<host>' 'repos/<owner>/<repo>/issues/<N>' --jq '{id, number, title, body, author: .user.login, author_type: .user.type, author_app: .performed_via_github_app.slug, state, state_reason, labels: [.labels[].name], assignees: [.assignees[].login], updated_at, html_url}'")
REST_COMMENTS = ('github-rest.md', "gh api --hostname '<host>' -X GET 'repos/<owner>/<repo>/issues/<N>/comments' --paginate -F per_page=100 --jq '.[] | {id, user: .user.login, user_type: .user.type, app: .performed_via_github_app.slug, created_at, updated_at, body, html_url}'")
REST_EVENTS = ('github-rest.md', 'gh api --hostname \'<host>\' -X GET \'repos/<owner>/<repo>/issues/<N>/events\' --paginate -F per_page=100 --jq \'.[] | select(.event == "labeled" or .event == "unlabeled" or .event == "renamed") | {event, label: .label.name, actor: .actor.login, actor_type: .actor.type, actor_app: .performed_via_github_app.slug, created_at}\'')
REST_COMMENT = ('github-rest.md', "gh api --hostname '<host>' -X POST 'repos/<owner>/<repo>/issues/<N>/comments' -F body=@'<file>' --jq .html_url")
REST_LABEL_ADD = ('github-rest.md', "gh api --hostname '<host>' -X POST 'repos/<owner>/<repo>/issues/<N>/labels' -f 'labels[]=<ラベル>'")
REST_LABEL_REMOVE = ('github-rest.md', "gh api --hostname '<host>' -X DELETE 'repos/<owner>/<repo>/issues/<N>/labels/<URL エンコードしたラベル>'")
REST_CLOSE = ('github-rest.md', "gh api --hostname '<host>' -X PATCH 'repos/<owner>/<repo>/issues/<N>' -f state=closed -f state_reason='<completed | not_planned>'")
REST_REOPEN = ('github-rest.md', "gh api --hostname '<host>' -X PATCH 'repos/<owner>/<repo>/issues/<N>' -f state=open")
REST_CONNECTION = ('github-rest.md', "gh api --hostname '<host>' 'repos/<owner>/<repo>' --jq .full_name")
REST_ENCODE = ('github-rest.md', "jq -rn --arg v '<ラベル>' '$v|@uri'")

# Commands no test runs, each with the reason it cannot run. Keep it to what truly cannot.
EXEMPT: dict[tuple[str, str], str] = {}

# (file, command) -> the tests that declare a run of it (filled by @runs when the classes are defined)
DECLARED: dict[tuple[str, str], list[str]] = {}


def runs(*keys: tuple[str, str]):
    """Declare the document commands a test runs; after the test, each of them must have been run through `sh`."""
    def wrap(method):
        for key in keys:
            DECLARED.setdefault(key, []).append(method.__qualname__)

        @functools.wraps(method)
        def test(self):
            method(self)
            missing = [key[1] for key in keys if key not in self._ran]
            if missing:
                self.fail("declared but never run: " + " / ".join(missing))
        return test
    return wrap


def needs(*tools: str):
    """Skip a test or a class when a tool the commands need is not installed, naming the missing ones."""
    missing = [tool for tool in tools if shutil.which(tool) is None]
    return unittest.skipUnless(not missing, f"{'・'.join(missing)} が無い")


def isolated_git_env(home: str) -> dict[str, str]:
    """The environment for the git these tests run: none of the person's or the system's git settings, no GIT_* variable or
    shell start-up file from outside, and a fixed author."""
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_") and key not in ("BASH_ENV", "ENV")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", HOME=home, XDG_CONFIG_HOME=home,
               GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
    return env


def fill(line: str, table: dict[str, str], spans: dict[str, str] | None = None) -> str:
    """A command with each `<placeholder>` of `table` replaced by its value (longest name first, so a placeholder holding
    others goes in whole), after each literal span of `spans` (a list form such as `'<パス>' '<パス>'`) is replaced. A value
    goes in as given: inside single quotes it must already be quoted with `sq`. A placeholder left over fails."""
    for old, new in (spans or {}).items():
        if old not in line:
            raise AssertionError(f"{old!r} is not in {line}")
        line = line.replace(old, new)
    for name in sorted(table, key=len, reverse=True):
        line = line.replace(f"<{name}>", table[name])
    left = LEFT_OVER.search(line)
    if left:
        raise AssertionError(f"a placeholder is left: {left.group(0)} in {line}")
    return line


def sq(value: str) -> str:
    """A value for inside single quotes, quoted the way the documents say: each `'` becomes `'\\''`."""
    return value.replace("'", "'\\''")


def rows(text: str) -> list:
    return [json.loads(line) for line in text.splitlines()]


def git_version() -> tuple[int, ...]:
    out = subprocess.run(["git", "--version"], capture_output=True, text=True).stdout
    return tuple(int(n) for n in re.search(r"(\d+)\.(\d+)", out).groups())


FAKE_GH = r'''"""A stand-in for `gh api`, written by tests/test_auto_commands.py. It reads fixtures and never reaches a network."""
import json
import os
import re
import subprocess
import sys

# each test names its own fixtures and record
ROUTES = os.environ["FAKE_GH_ROUTES"]
LOG = os.environ["FAKE_GH_LOG"]
JQ = __JQ__
# what a path may hold once each segment is encoded: RFC 3986 pchar and "/"
PATH = re.compile(r"[A-Za-z0-9._~%!$&'()*+,;=:@/-]+")
VALUED = {"-X": "method", "--method": "method", "--hostname": "hostname", "-H": "header", "--header": "header",
          "--jq": "jq", "-q": "jq", "-f": "raw", "--raw-field": "raw", "-F": "typed", "--field": "typed"}


def stop(message, code):
    sys.stderr.write(f"fake gh: {message}\n")
    sys.exit(code)


def typed(value):
    """gh's -F: true, false, null and integers become JSON values, `@<file>` the file's text, anything else a string."""
    if value.startswith("@"):
        with open(value[1:], encoding="utf-8") as file:
            return file.read()
    if value in ("true", "false"):
        return value == "true"
    if value == "null":
        return None
    if re.fullmatch(r"-?[0-9]+", value):
        return int(value)
    return value


def parse(args):
    call = {"method": None, "path": None, "hostname": None, "fields": {}, "headers": [], "paginate": False, "jq": None, "problems": []}
    i = 0
    while i < len(args):
        arg = args[i]
        i += 1
        if arg == "--paginate":
            call["paginate"] = True
        elif arg in VALUED:
            if i >= len(args):
                stop(f"{arg} needs a value", 2)
            value, kind = args[i], VALUED[arg]
            i += 1
            if kind != "jq" and "<" in value:
                call["problems"].append(f"a placeholder is left in {arg} {value}")
            if kind == "method":
                call["method"] = value.upper()
            elif kind in ("hostname", "jq"):
                call[kind] = value
            elif kind == "header":
                call["headers"].append(value)
            else:
                key, sep, text = value.partition("=")
                if not sep or not key:
                    call["problems"].append(f"{arg} {value} is not key=value")
                    continue
                try:
                    field = text if kind == "raw" else typed(text)
                except OSError as error:
                    call["problems"].append(f"{arg} {value}: {error}")
                    continue
                if key.endswith("[]"):
                    call["fields"].setdefault(key[:-2], []).append(field)
                else:
                    call["fields"][key] = field
        elif arg.startswith("-"):
            call["problems"].append(f"unknown flag {arg}")
        elif call["path"] is None:
            call["path"] = arg
        else:
            call["problems"].append(f"a second path {arg}")
    return call


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    if not argv or argv[0] != "api":
        stop("only `gh api` is faked", 2)
    call = parse(argv[1:])
    call["explicit_method"] = call["method"]
    # gh sends -f/-F as a POST body unless -X names the method
    call["method"] = call["method"] or ("POST" if call["fields"] else "GET")
    path = call["path"] or ""
    if not path:
        call["problems"].append("no path")
    elif "<" in path or ">" in path:
        call["problems"].append(f"a placeholder is left in the path {path}")
    elif path != "user" and not path.startswith("repos/"):
        call["problems"].append(f"not a repository path: {path}")
    elif not PATH.fullmatch(path):
        call["problems"].append(f"a character of the path must be encoded: {path}")
    with open(LOG, "a", encoding="utf-8") as out:
        out.write(json.dumps(call, ensure_ascii=False) + "\n")
    if call["problems"]:
        stop("; ".join(call["problems"]), 2)
    with open(ROUTES, encoding="utf-8") as file:
        routes = json.load(file)
    key = f"{call['method']} {path}"
    options = routes.get(key, [])
    if isinstance(options, dict):
        options = [options]
    chosen = next((option for option in options
                   if all(call["fields"].get(name) == value for name, value in option.get("when", {}).items())), None)
    if chosen is None:
        stop(f"Not Found (HTTP 404): no fixture for {key} {json.dumps(call['fields'], ensure_ascii=False)}", 1)
    status = chosen.get("status", 200)
    if status >= 400:
        body = chosen.get("json", {})
        sys.stdout.write(json.dumps(body, ensure_ascii=False) + "\n")
        stop(f"{body.get('message', 'error')} (HTTP {status})", 1)
    raw = any(re.fullmatch(r"(?i)accept:\s*application/vnd\.github\.raw(\+json)?", header.strip()) for header in call["headers"])
    if raw or ("raw" in chosen and "json" not in chosen and "pages" not in chosen):
        if "raw" not in chosen:
            stop(f"no raw content for {key}", 1)
        sys.stdout.write(chosen["raw"])
        return
    pages = chosen["pages"] if "pages" in chosen else [chosen.get("json")]
    if call["paginate"]:
        served = pages
    elif "page" in call["fields"]:
        number = int(call["fields"]["page"])
        served = [pages[number - 1] if 1 <= number <= len(pages) else []]
    else:
        served = pages[:1]
    for page in served:
        if call["jq"] is None:
            sys.stdout.write(json.dumps(page, ensure_ascii=False) + "\n")
            continue
        done = subprocess.run([JQ, "-rc", call["jq"]], input=json.dumps(page), capture_output=True, text=True, encoding="utf-8")
        if done.returncode != 0:
            sys.stderr.write(done.stderr)
            sys.exit(1)
        sys.stdout.write(done.stdout)


main(sys.argv[1:])
'''


# The fake gh is written once for the module (macOS checks a new executable the first time it runs, which takes a while):
# its bin directory, and the path of `gh` in it.
FAKE_GH_HOME: dict[str, str] = {}


def setUpModule():
    where = tempfile.mkdtemp()
    script, bin_dir = os.path.join(where, "fake_gh.py"), os.path.join(where, "bin")
    os.makedirs(bin_dir)
    Path(script).write_text(FAKE_GH.replace("__JQ__", repr(shutil.which("jq") or "jq")), encoding="utf-8")
    path = os.path.join(bin_dir, "gh")
    Path(path).write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} -I {shlex.quote(script)} "$@"\n', encoding="utf-8")
    os.chmod(path, 0o755)
    FAKE_GH_HOME.update(root=where, bin=bin_dir, path=path)


def tearDownModule():
    shutil.rmtree(FAKE_GH_HOME.pop("root"), True)


class FakeGh:
    """The fake `gh` as one test sees it: the bin directory to put first on PATH, the fixtures it serves (FAKE_GH_ROUTES) and
    the calls it recorded (FAKE_GH_LOG)."""

    def __init__(self, where: str):
        os.makedirs(where)
        self.bin, self.path = FAKE_GH_HOME["bin"], FAKE_GH_HOME["path"]
        self.routes = os.path.join(where, "routes.json")
        self.log = os.path.join(where, "calls.jsonl")
        self.env = {"FAKE_GH_ROUTES": self.routes, "FAKE_GH_LOG": self.log}
        self.serve({})

    def serve(self, routes: dict) -> None:
        """Fixtures by "<METHOD> <path>": a response or a list of them (the first whose `when` fields the call sent is used).
        A response holds `json` (one body), `pages` (bodies, one per page), `raw` (text) and `status`; the record starts anew."""
        Path(self.routes).write_text(json.dumps(routes, ensure_ascii=False), encoding="utf-8")
        Path(self.log).write_text("", encoding="utf-8")

    def calls(self) -> list[dict]:
        return [json.loads(line) for line in Path(self.log).read_text(encoding="utf-8").splitlines()]

    def requests(self) -> list[tuple]:
        """(method, path, fields) of each call, in order."""
        return [(call["method"], call["path"], call["fields"]) for call in self.calls()]


class DocCase(unittest.TestCase):
    """A temporary directory, a fake gh first on PATH, git with no outside settings, and `sh` to run a command of a document."""

    def setUp(self):
        self._ran: set[tuple[str, str]] = set()
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.tmp = os.path.join(self.root, "tmp")
        home = os.path.join(self.root, "home")
        os.makedirs(self.tmp)
        os.makedirs(home)
        self.gh = FakeGh(os.path.join(self.root, "fake-gh"))
        env = {key: value for key, value in isolated_git_env(home).items() if not key.startswith(("GH_", "GITHUB_"))}
        env.update(PATH=self.gh.bin + os.pathsep + env.get("PATH", os.defpath), TMPDIR=self.tmp, **self.gh.env)
        self.env = env
        self.assertEqual(shutil.which("gh", path=env["PATH"]), self.gh.path, "the real gh must never be reachable")

    def sh(self, key: tuple[str, str], table: dict[str, str] | None = None, *, cwd: str | None = None,
           spans: dict[str, str] | None = None, ok: bool | None = True) -> subprocess.CompletedProcess:
        """Run a command of a document as written, its placeholders filled, through bash. `ok` is whether it must succeed
        (None: either)."""
        self.assertIn(key, COLLECTED, f"{key[0]} no longer has this command: {key[1]}")
        line = fill(key[1], table or {}, spans)
        result = subprocess.run(["bash", "-c", line], cwd=cwd or self.root, env=self.env, capture_output=True, text=True,
                                encoding="utf-8", errors="surrogateescape")
        self._ran.add(key)
        if ok is not None:
            self.assertEqual(result.returncode == 0, ok, f"exit {result.returncode}: {line}\n{result.stderr}")
        return result


class CommandListTest(unittest.TestCase):
    def test_every_command_has_a_run(self):  # a command of the documents that no test runs fails here, and so does a stale run
        covered = set(DECLARED) | set(EXEMPT)
        self.assertEqual([f"{file}: {command}" for file, command in COLLECTED if (file, command) not in covered], [],
                         "commands of the documents that no test runs (add a run, or an exemption with its reason)")
        self.assertEqual([f"{file}: {command}" for file, command in covered if (file, command) not in COLLECTED], [],
                         "runs and exemptions of commands the documents no longer have")
        self.assertEqual(set(DECLARED) & set(EXEMPT), set(), "a command that runs is not exempt")

    def test_exemptions_have_reasons(self):
        for key, reason in EXEMPT.items():
            with self.subTest(command=key[1]):
                self.assertIsInstance(reason, str)
                self.assertTrue(reason.strip(), "an exemption needs its reason")

    def test_the_documents(self):  # the files the docstring names, under unique names, and the blocks where they are
        for name in ("SKILL.md", "github-pr.md", "checks.md", "git.md", "git-history.md", "prepare.md", "subagents.md", "state.md",
                     "result.md", "github-rest.md"):
            with self.subTest(name=name):
                self.assertTrue(DOCUMENTS[name].is_file())
        self.assertEqual(len(DOCUMENTS), len(list(REFERENCES.glob("*.md"))) + 2, "two documents share a name")
        for name in ("github-pr.md", "checks.md", "git.md", "git-history.md", "prepare.md", "github-rest.md"):
            with self.subTest(blocks=name):
                self.assertTrue(re.search(r"(?m)^```bash$", DOCUMENTS[name].read_text(encoding="utf-8")))

    def test_the_collector(self):  # on a made-up document: block lines, whole commands inline, and what is not a command
        text = ("Run `gh api user --jq .login`, `git -C '<a>' log` and `jq -rn --arg v '<x>' '$v|@uri'`; not `gh pr`, `git status`,\n"
                "`git -C \"\"`, `gh api` or `-f 'x=<y>'`.\n\n```bash\ngit fetch origin \\\n'x'\n\ngh api 'repos/<o>/<r>'\n```\n\n"
                "```\n`git -C '<b>' <c>` inside a plain block\ngit not-a-bash-block 'x'\n```\n")
        self.assertEqual(commands_in(text), ["git fetch origin 'x'", "gh api 'repos/<o>/<r>'", "gh api user --jq .login", "git -C '<a>' log",
                                             "jq -rn --arg v '<x>' '$v|@uri'", "git -C '<b>' <c>"])

    def test_fill(self):
        self.assertEqual(fill("x '<a>' '<a b | c>'", {"a": sq("it's"), "a b | c": "c"}), "x 'it'\\''s' 'c'")
        self.assertEqual(fill("p 'HEAD:<claude/<k>--<n> | other>'", {"k": "1", "claude/<k>--<n> | other": "b"}), "p 'HEAD:b'")
        self.assertEqual(fill('contains("<!-- auto:task ")', {}), 'contains("<!-- auto:task ")')
        with self.assertRaises(AssertionError):
            fill("x '<a>' '<head の sha>'", {"a": "1"})


OWNER, REPO_NAME, HOST, ME = "octo", "hello-world", "github.example", "auto-me"
REPO = f"repos/{OWNER}/{REPO_NAME}"
BASE = {"owner": OWNER, "repo": REPO_NAME, "host": HOST, "自分": ME}
HEAD_SHA = "c0ffee" + "1" * 34
BASE_SHA = "ba5e00" + "2" * 34
URL = f"https://{HOST}/{OWNER}/{REPO_NAME}"


@needs("bash", "jq")
class FakeGhTest(DocCase):
    """The fake gh itself: what it refuses, the method it takes, and how it prints (these are not commands of the documents)."""

    def call(self, line: str) -> subprocess.CompletedProcess:
        return subprocess.run(["bash", "-c", line], cwd=self.root, env=self.env, capture_output=True, text=True, encoding="utf-8")

    def test_only_the_fake_is_reachable(self):
        self.assertEqual(self.call("command -v gh").stdout.strip(), self.gh.path)

    def test_refusals(self):
        self.gh.serve({f"GET {REPO}": {"json": {}}, f"GET {REPO}/branches/a b": {"json": {}}})
        for line in (f"gh api 'repos/<owner>/{REPO_NAME}'", "gh api orgs/octo", f"gh api -X GET {REPO} -f 'x=<y>'", f"gh api '{REPO}/branches/a b'",
                     f"gh api {REPO} --slurp", f"gh api {REPO} {REPO}", "gh pr list", f"gh api --hostname '<host>' {REPO}"):
            with self.subTest(line=line):
                self.assertEqual(self.call(line).returncode, 2)
        self.assertEqual(self.call(f"gh api {REPO}").returncode, 0)

    def test_fields_without_get_are_a_post(self):  # a read with fields but no -X GET finds no fixture, and says it was a POST
        self.gh.serve({f"GET {REPO}/pulls": {"json": []}})
        self.assertNotEqual(self.call(f"gh api {REPO}/pulls -f state=open").returncode, 0)
        self.assertEqual(self.call(f"gh api -X GET {REPO}/pulls -f state=open").returncode, 0)
        self.assertEqual([(call["method"], call["explicit_method"]) for call in self.gh.calls()], [("POST", None), ("GET", "GET")])

    def test_pages_and_printing(self):  # each page through jq on its own; strings raw, other values compact, one per line
        self.gh.serve({f"GET {REPO}/items": {"pages": [[{"n": "a b", "o": {"x": 1}}, {"n": "c"}], [{"n": "d"}]]}})
        self.assertEqual(self.call(f"gh api {REPO}/items --paginate --jq length").stdout, "2\n1\n")
        self.assertEqual(self.call(f"gh api {REPO}/items --jq length").stdout, "2\n")
        self.assertEqual(self.call(f"gh api -X GET {REPO}/items -F page=2 --jq length").stdout, "1\n")
        self.assertEqual(self.call(f"gh api -X GET {REPO}/items -F page=3 --jq length").stdout, "0\n")
        self.assertEqual(self.call(f"gh api {REPO}/items --paginate --jq '.[] | .n'").stdout, "a b\nc\nd\n")
        self.assertEqual(self.call(f"gh api {REPO}/items --jq '.[0].o, [.[].n]'").stdout, '{"x":1}\n["a b","c"]\n')

    def test_fields_files_and_raw(self):
        Path(self.root, "body.md").write_text("line 1\n<!-- auto:task X -->\n", encoding="utf-8")
        self.gh.serve({f"POST {REPO}/x": {"json": {}}, f"GET {REPO}/f": {"json": {"type": "file"}, "raw": "text\n"}})
        line = f"gh api -X POST {REPO}/x -F body=@body.md -F n=5 -F b=false -F z=null -f s=5 -f 'a[]=x' -f 'a[]=y'"
        self.assertEqual(self.call(line).returncode, 0)
        self.assertEqual(self.gh.calls()[0]["fields"], {"body": "line 1\n<!-- auto:task X -->\n", "n": 5, "b": False, "z": None, "s": "5", "a": ["x", "y"]})
        self.assertEqual(self.call(f"gh api {REPO}/f -H 'Accept: application/vnd.github.raw'").stdout, "text\n")
        self.assertEqual(json.loads(self.call(f"gh api {REPO}/f").stdout), {"type": "file"})


@needs("bash", "jq")
class GitHubPrTest(DocCase):
    """github-pr.md, every block, and the login of `gh api user --jq .login`, through the fake gh."""

    def file(self, name: str, text: str) -> str:
        path = os.path.join(self.tmp, name)
        Path(path).write_text(text, encoding="utf-8")
        return path

    @runs(PR_REPO, PR_ME, PREPARE_ME)
    def test_repository_and_me(self):  # 「リポジトリ」: `allow_*` is null when the repository can't be written to
        repo = {"full_name": f"{OWNER}/{REPO_NAME}", "default_branch": "main", "allow_squash_merge": True, "allow_merge_commit": False,
                "allow_rebase_merge": True, "private": False, "id": 1}
        self.gh.serve({f"GET {REPO}": {"json": repo}, "GET user": {"json": {"login": ME, "type": "User"}}})
        self.assertEqual(json.loads(self.sh(PR_REPO, BASE).stdout), {"full_name": f"{OWNER}/{REPO_NAME}", "default_branch": "main",
                                                                    "allow_squash_merge": True, "allow_merge_commit": False, "allow_rebase_merge": True})
        self.assertEqual(self.sh(PR_ME).stdout, f"{ME}\n")
        self.assertEqual(self.sh(PREPARE_ME).stdout, f"{ME}\n")
        self.assertEqual(self.gh.requests(), [("GET", REPO, {}), ("GET", "user", {}), ("GET", "user", {})])
        self.gh.serve({f"GET {REPO}": {"json": {"full_name": f"{OWNER}/{REPO_NAME}", "default_branch": "trunk"}}})
        self.assertEqual(json.loads(self.sh(PR_REPO, BASE).stdout), {"full_name": f"{OWNER}/{REPO_NAME}", "default_branch": "trunk",
                                                                    "allow_squash_merge": None, "allow_merge_commit": None, "allow_rebase_merge": None})

    @runs(PR_FIND_OPEN)
    def test_open_prs_of_this_skill(self):  # 「PR を探す」 1: mine, a `claude/` branch and the mark in the body; over every page
        def pr(number, login=ME, ref="claude/proj-1--fix", body="text\n\n<!-- auto:task PROJ-1 -->", labels=("bug",)):
            return {"number": number, "user": {"login": login, "type": "User"}, "head": {"ref": ref, "sha": HEAD_SHA}, "body": body,
                    "html_url": f"{URL}/pull/{number}", "labels": [{"name": name} for name in labels], "state": "open"}

        pages = [[pr(1), pr(2, login="someone"), pr(3, ref="feature/x"), pr(4, body=None), pr(5, body="no mark")],
                 [pr(6, ref="xclaude/proj-1--fix"), pr(7, ref="claude/proj-2--b", labels=()), pr(8, login=f"{ME}-2"),
                  pr(9, body="<!-- auto:task-x -->"), pr(10, ref="Claude/proj-1--fix")]]
        self.gh.serve({f"GET {REPO}/pulls": {"when": {"state": "open"}, "pages": pages}})
        got = rows(self.sh(PR_FIND_OPEN, BASE).stdout)
        self.assertEqual(got, [{"number": 1, "head": "claude/proj-1--fix", "body": "text\n\n<!-- auto:task PROJ-1 -->", "html_url": f"{URL}/pull/1", "labels": ["bug"]},
                               {"number": 7, "head": "claude/proj-2--b", "body": "text\n\n<!-- auto:task PROJ-1 -->", "html_url": f"{URL}/pull/7", "labels": []}])
        self.assertEqual(self.gh.requests(), [("GET", f"{REPO}/pulls", {"state": "open", "per_page": 100})])
        self.assertTrue(self.gh.calls()[0]["paginate"])

    @runs(PR_FIND_CLOSED)
    def test_closed_prs_not_finished(self):  # 「PR を探す」 2: PRs only, with the mark, without `auto-task-done`
        mark = "x\n<!-- auto:task PROJ-1 -->"

        def item(number, pr=True, body=mark, labels=()):
            entry = {"number": number, "body": body, "labels": [{"name": name} for name in labels], "state": "closed"}
            if pr is not None:
                entry["pull_request"] = {"url": f"https://api/{number}"} if pr else None
            return entry

        pages = [[item(11), item(12, pr=None), item(13, labels=("auto-task-done",)), item(14, body=None), item(15, labels=("bug", "auto-task-done-x"))],
                 [item(16, body="no mark"), item(17, labels=("bug", "auto-task-done")), item(18, pr=False), item(19, labels=("bug",))]]
        self.gh.serve({f"GET {REPO}/issues": {"when": {"state": "closed", "creator": ME}, "pages": pages}})
        self.assertEqual(self.sh(PR_FIND_CLOSED, BASE).stdout, "11\n15\n19\n")
        self.assertEqual(self.gh.requests(), [("GET", f"{REPO}/issues", {"state": "closed", "creator": ME, "per_page": 100})])
        self.assertTrue(self.gh.calls()[0]["paginate"])

    @runs(PR_FIND_BRANCH, PR_READ)
    def test_one_branch_and_one_pr(self):  # 「PR を探す」 3 (closed ones too; nothing printed: no PR) and 4
        closed = {"number": 3, "state": "closed", "user": {"login": ME}, "body": "<!-- auto:task PROJ-1 -->", "head": {"ref": "claude/proj-1--fix"}}
        self.gh.serve({f"GET {REPO}/pulls": [{"when": {"head": f"{OWNER}:claude/proj-1--fix", "state": "all"}, "json": [closed]},
                                             {"when": {"head": f"{OWNER}:claude/proj-2--none", "state": "all"}, "json": []}],
                       f"GET {REPO}/pulls/3": {"json": {**closed, "html_url": f"{URL}/pull/3", "merged_at": None, "closed_at": "2026-12-01T00:00:00Z",
                                                        "labels": [{"name": "auto-task-done"}], "title": "t"}}})
        self.assertEqual(rows(self.sh(PR_FIND_BRANCH, {**BASE, "ブランチ": "claude/proj-1--fix"}).stdout),
                         [{"number": 3, "state": "closed", "author": ME, "body": "<!-- auto:task PROJ-1 -->"}])
        self.assertEqual(self.sh(PR_FIND_BRANCH, {**BASE, "ブランチ": "claude/proj-2--none"}).stdout, "")
        self.assertEqual(json.loads(self.sh(PR_READ, {**BASE, "N": "3"}).stdout),
                         {"number": 3, "author": ME, "head": "claude/proj-1--fix", "body": "<!-- auto:task PROJ-1 -->", "html_url": f"{URL}/pull/3",
                          "state": "closed", "merged_at": None, "closed_at": "2026-12-01T00:00:00Z", "labels": ["auto-task-done"]})
        self.assertEqual([request[:2] for request in self.gh.requests()], [("GET", f"{REPO}/pulls"), ("GET", f"{REPO}/pulls"), ("GET", f"{REPO}/pulls/3")])
        self.assertEqual(self.gh.requests()[0][2], {"head": f"{OWNER}:claude/proj-1--fix", "state": "all"})

    @runs(PR_CREATE)
    def test_create(self):  # 「PR を作る」: the title and body files go as they are, nothing in them reaches the shell
        title = "Fix login: it's \"quoted\" $(touch pwned) `touch pwned`"
        body = "## 何をしたか\n直した\n\n<!-- auto:task PROJ-1 -->\n"
        title_file, body_file = self.file("title.txt", title), self.file("body.md", body)
        self.gh.serve({f"POST {REPO}/pulls": {"status": 201, "json": {"number": 42, "html_url": f"{URL}/pull/42", "user": {"login": ME}, "draft": False}}})
        out = self.sh(PR_CREATE, {**BASE, "タイトルのファイル": sq(title_file), "キー": "proj-1", "短い名前": "fix-login", "既定のブランチ": "main",
                                  "本文のファイル": sq(body_file)}).stdout
        self.assertEqual(json.loads(out), {"number": 42, "html_url": f"{URL}/pull/42", "author": ME})
        self.assertEqual(self.gh.requests(), [("POST", f"{REPO}/pulls", {"title": title, "head": "claude/proj-1--fix-login", "base": "main",
                                                                          "body": body, "draft": False})])
        self.assertFalse(os.path.exists(os.path.join(self.root, "pwned")))

    @runs(PR_BODY_GET, PR_BODY_PATCH)
    def test_edit_the_body(self):  # 「PR の本文を直す」: the body to a file, one section changed, written back with the rest kept
        body = "## 何をしたか\n直した\n\n## AI が決めたこと\n- なし\n\n<!-- auto:task PROJ-1 -->\n\n人が書き足した行"
        self.gh.serve({f"GET {REPO}/pulls/7": {"json": {"number": 7, "body": body}},
                       f"PATCH {REPO}/pulls/7": {"json": {"number": 7}}})
        path = os.path.join(self.tmp, "body.md")
        self.assertEqual(self.sh(PR_BODY_GET, {**BASE, "N": "7", "本文のファイル": sq(path)}).stdout, "", "all of it goes to the file")
        Path(path).write_text(Path(path).read_text(encoding="utf-8").replace("- なし", "- 名前を X にした"), encoding="utf-8")
        self.sh(PR_BODY_PATCH, {**BASE, "N": "7", "本文のファイル": sq(path)})
        method, where, fields = self.gh.requests()[-1]
        self.assertEqual((method, where, list(fields)), ("PATCH", f"{REPO}/pulls/7", ["body"]))
        self.assertEqual(fields["body"], Path(path).read_text(encoding="utf-8"), "the file as it is")
        for kept in ("<!-- auto:task PROJ-1 -->", "人が書き足した行", "## 何をしたか\n直した", "- 名前を X にした"):
            self.assertIn(kept, fields["body"])
        # only the section changes: the body written back is the body read, with that section edited and nothing else
        self.assertEqual(fields["body"], body.replace("- なし", "- 名前を X にした"))
        # a PR with no body reads as an empty file, not `null`
        self.gh.serve({f"GET {REPO}/pulls/8": {"json": {"number": 8, "body": None}}})
        self.sh(PR_BODY_GET, {**BASE, "N": "8", "本文のファイル": sq(path)})
        self.assertEqual(Path(path).read_text(encoding="utf-8"), "")

    @runs(PR_STATE)
    def test_state(self):  # 「PR の状態を見る」
        pr = {"number": 7, "state": "open", "merged": False, "merged_at": None, "closed_at": None, "mergeable": None, "mergeable_state": "unknown",
              "head": {"sha": HEAD_SHA, "ref": "claude/proj-1--fix"}, "base": {"ref": "main", "sha": BASE_SHA},
              "requested_reviewers": [{"login": "alice"}, {"login": "bob"}], "requested_teams": [{"slug": "core", "name": "Core"}], "title": "t"}
        self.gh.serve({f"GET {REPO}/pulls/7": {"json": pr}})
        self.assertEqual(json.loads(self.sh(PR_STATE, {**BASE, "N": "7"}).stdout),
                         {"state": "open", "merged": False, "merged_at": None, "closed_at": None, "mergeable": None, "mergeable_state": "unknown",
                          "head_sha": HEAD_SHA, "head": "claude/proj-1--fix", "base": "main", "requested_reviewers": ["alice", "bob"], "requested_teams": ["core"]})
        self.gh.serve({f"GET {REPO}/pulls/7": {"json": {**pr, "mergeable": True, "mergeable_state": "clean", "requested_reviewers": [], "requested_teams": []}}})
        got = json.loads(self.sh(PR_STATE, {**BASE, "N": "7"}).stdout)
        self.assertEqual((got["mergeable"], got["mergeable_state"], got["requested_reviewers"], got["requested_teams"]), (True, "clean", [], []))

    @runs(PR_CHECK_RUNS, PR_CHECK_SUITES, PR_STATUS)
    def test_check_results(self):  # 「チェックの結果」: check runs and suites over every page, and the status
        def run(number, status, conclusion, app, suite, started="2026-12-01T10:00:00Z", completed=None):
            return {"id": number, "name": f"job {number}", "status": status, "conclusion": conclusion, "started_at": started, "completed_at": completed,
                    "html_url": f"{URL}/runs/{number}", "app": {"slug": app, "id": 9}, "check_suite": {"id": suite}, "head_sha": HEAD_SHA}

        runs_pages = [{"total_count": 3, "check_runs": [run(1, "completed", "success", "github-actions", 501, completed="2026-12-01T10:05:00Z"),
                                                        run(2, "in_progress", None, "circleci", 502)]},
                      {"total_count": 3, "check_runs": [run(3, "completed", "failure", "github-actions", 501, completed="2026-12-01T10:06:00Z")]}]
        suites = [{"total_count": 2, "check_suites": [{"id": 501, "status": "completed", "conclusion": "failure", "created_at": "2026-12-01T09:59:00Z",
                                                       "app": {"slug": "github-actions"}, "latest_check_runs_count": 2, "head_sha": HEAD_SHA}]},
                  {"total_count": 2, "check_suites": [{"id": 503, "status": "queued", "conclusion": None, "created_at": "2026-12-01T09:59:01Z",
                                                       "app": {"slug": "dependabot"}, "latest_check_runs_count": 0, "head_sha": HEAD_SHA}]}]
        status = {"state": "failure", "total_count": 1, "sha": HEAD_SHA,
                  "statuses": [{"id": 1, "context": "ci/jenkins", "state": "failure", "description": "d", "created_at": "2026-12-01T10:00:00Z",
                                "updated_at": "2026-12-01T10:07:00Z", "target_url": "https://ci.example/1"}]}
        self.gh.serve({f"GET {REPO}/commits/{HEAD_SHA}/check-runs": {"pages": runs_pages}, f"GET {REPO}/commits/{HEAD_SHA}/check-suites": {"pages": suites},
                       f"GET {REPO}/commits/{HEAD_SHA}/status": {"json": status}})
        table = {**BASE, "head の sha": HEAD_SHA}
        self.assertEqual(rows(self.sh(PR_CHECK_RUNS, table).stdout), [
            {"id": 1, "name": "job 1", "status": "completed", "conclusion": "success", "started_at": "2026-12-01T10:00:00Z", "completed_at": "2026-12-01T10:05:00Z",
             "html_url": f"{URL}/runs/1", "app": "github-actions", "suite": 501},
            {"id": 2, "name": "job 2", "status": "in_progress", "conclusion": None, "started_at": "2026-12-01T10:00:00Z", "completed_at": None,
             "html_url": f"{URL}/runs/2", "app": "circleci", "suite": 502},
            {"id": 3, "name": "job 3", "status": "completed", "conclusion": "failure", "started_at": "2026-12-01T10:00:00Z", "completed_at": "2026-12-01T10:06:00Z",
             "html_url": f"{URL}/runs/3", "app": "github-actions", "suite": 501}])
        self.assertEqual(rows(self.sh(PR_CHECK_SUITES, table).stdout), [
            {"id": 501, "status": "completed", "conclusion": "failure", "created_at": "2026-12-01T09:59:00Z", "app": "github-actions", "latest_check_runs_count": 2},
            {"id": 503, "status": "queued", "conclusion": None, "created_at": "2026-12-01T09:59:01Z", "app": "dependabot", "latest_check_runs_count": 0}])
        self.assertEqual(json.loads(self.sh(PR_STATUS, table).stdout), {"state": "failure", "total_count": 1, "statuses": [
            {"context": "ci/jenkins", "state": "failure", "created_at": "2026-12-01T10:00:00Z", "updated_at": "2026-12-01T10:07:00Z", "target_url": "https://ci.example/1"}]})
        self.assertEqual([request[:2] for request in self.gh.requests()], [("GET", f"{REPO}/commits/{HEAD_SHA}/check-runs"),
                                                                          ("GET", f"{REPO}/commits/{HEAD_SHA}/check-suites"), ("GET", f"{REPO}/commits/{HEAD_SHA}/status")])
        self.assertEqual([call["fields"] for call in self.gh.calls()], [{"per_page": 100}, {"per_page": 100}, {}])
        # no status at all: total_count 0 and state pending, which checks.md reads as no status
        self.gh.serve({f"GET {REPO}/commits/{HEAD_SHA}/status": {"json": {"state": "pending", "total_count": 0, "statuses": [], "sha": HEAD_SHA}}})
        self.assertEqual(json.loads(self.sh(PR_STATUS, table).stdout), {"state": "pending", "total_count": 0, "statuses": []})

    @runs(PR_REVIEWS, PR_PERMISSION)
    def test_reviews_and_permission(self):  # 「レビュー」: every review over every page; write permission, and 404 for no permission
        def review(number, login, kind, state, body=""):
            return {"id": number, "user": {"login": login, "type": kind}, "state": state, "commit_id": HEAD_SHA, "body": body,
                    "submitted_at": f"2026-12-0{number}T00:00:00Z", "html_url": f"{URL}/pull/7#r{number}", "author_association": "MEMBER"}

        self.gh.serve({f"GET {REPO}/pulls/7/reviews": {"pages": [[review(1, "alice", "User", "APPROVED"), review(2, "lint-bot", "Bot", "COMMENTED", "nit")],
                                                                 [review(3, "bob", "User", "CHANGES_REQUESTED", "please fix")]]},
                       f"GET {REPO}/collaborators/alice/permission": {"json": {"permission": "write", "role_name": "maintain", "user": {"login": "alice"}}},
                       f"GET {REPO}/collaborators/carol/permission": {"status": 404, "json": {"message": "Not Found"}}})
        self.assertEqual(rows(self.sh(PR_REVIEWS, {**BASE, "N": "7"}).stdout), [
            {"id": 1, "user": "alice", "user_type": "User", "state": "APPROVED", "commit_id": HEAD_SHA, "body": "", "submitted_at": "2026-12-01T00:00:00Z", "html_url": f"{URL}/pull/7#r1"},
            {"id": 2, "user": "lint-bot", "user_type": "Bot", "state": "COMMENTED", "commit_id": HEAD_SHA, "body": "nit", "submitted_at": "2026-12-02T00:00:00Z", "html_url": f"{URL}/pull/7#r2"},
            {"id": 3, "user": "bob", "user_type": "User", "state": "CHANGES_REQUESTED", "commit_id": HEAD_SHA, "body": "please fix", "submitted_at": "2026-12-03T00:00:00Z",
             "html_url": f"{URL}/pull/7#r3"}])
        self.assertEqual(json.loads(self.sh(PR_PERMISSION, {**BASE, "login": "alice"}).stdout), {"permission": "write", "role_name": "maintain"})
        self.assertIn("HTTP 404", self.sh(PR_PERMISSION, {**BASE, "login": "carol"}, ok=False).stderr)
        self.assertEqual([request[:3] for request in self.gh.requests()], [("GET", f"{REPO}/pulls/7/reviews", {"per_page": 100}),
                                                                          ("GET", f"{REPO}/collaborators/alice/permission", {}), ("GET", f"{REPO}/collaborators/carol/permission", {})])

    @runs(PR_LINE_COMMENTS)
    def test_line_comments(self):  # 「行のコメント」: a thread's first comment has no in_reply_to_id, its replies point at it
        def comment(number, login, kind, reply_to=None):
            entry = {"id": number, "user": {"login": login, "type": kind}, "body": f"c{number}", "path": "a.py", "line": 3, "created_at": "2026-12-01T00:00:00Z",
                     "updated_at": "2026-12-02T00:00:00Z", "html_url": f"{URL}/pull/7#discussion_r{number}", "commit_id": HEAD_SHA}
            if reply_to:
                entry["in_reply_to_id"] = reply_to
            return entry

        self.gh.serve({f"GET {REPO}/pulls/7/comments": {"pages": [[comment(201, "alice", "User"), comment(202, ME, "User", 201)], [comment(203, "lint-bot", "Bot")]]}})
        got = rows(self.sh(PR_LINE_COMMENTS, {**BASE, "N": "7"}).stdout)
        self.assertEqual([(item["id"], item["in_reply_to_id"], item["user"], item["user_type"]) for item in got],
                         [(201, None, "alice", "User"), (202, 201, ME, "User"), (203, None, "lint-bot", "Bot")])
        self.assertEqual(got[0], {"id": 201, "in_reply_to_id": None, "user": "alice", "user_type": "User", "body": "c201", "path": "a.py", "line": 3,
                                  "created_at": "2026-12-01T00:00:00Z", "updated_at": "2026-12-02T00:00:00Z", "html_url": f"{URL}/pull/7#discussion_r201"})
        self.assertEqual(self.gh.requests(), [("GET", f"{REPO}/pulls/7/comments", {"per_page": 100})])

    @runs(PR_COMMENTS_READ, PR_COMMENT_WRITE)
    def test_conversation_comments(self):  # 「会話のコメント」: read (an app writing for a person, or none) and write from a file
        def comment(number, app="absent"):
            entry = {"id": number, "user": {"login": "alice", "type": "User"}, "body": f"c{number}", "created_at": "2026-12-01T00:00:00Z",
                     "updated_at": "2026-12-01T00:00:00Z", "html_url": f"{URL}/pull/7#issuecomment-{number}"}
            if app != "absent":
                entry["performed_via_github_app"] = app
            return entry

        body = "止めました。\n\n<!-- auto:task -->\n"
        path = self.file("comment.md", body)
        self.gh.serve({f"GET {REPO}/issues/7/comments": {"pages": [[comment(301, None), comment(302, {"slug": "renovate", "id": 2})], [comment(303)]]},
                       f"POST {REPO}/issues/7/comments": {"status": 201, "json": {"id": 304, "html_url": f"{URL}/pull/7#issuecomment-304"}}})
        got = rows(self.sh(PR_COMMENTS_READ, {**BASE, "N": "7"}).stdout)
        self.assertEqual([(item["id"], item["app"]) for item in got], [(301, None), (302, "renovate"), (303, None)])
        self.assertEqual(got[1], {"id": 302, "user": "alice", "user_type": "User", "app": "renovate", "body": "c302", "created_at": "2026-12-01T00:00:00Z",
                                  "updated_at": "2026-12-01T00:00:00Z", "html_url": f"{URL}/pull/7#issuecomment-302"})
        self.assertEqual(self.sh(PR_COMMENT_WRITE, {**BASE, "N": "7", "本文のファイル": sq(path)}).stdout, f"{URL}/pull/7#issuecomment-304\n")
        self.assertEqual(self.gh.requests(), [("GET", f"{REPO}/issues/7/comments", {"per_page": 100}), ("POST", f"{REPO}/issues/7/comments", {"body": body})])

    @runs(PR_REPLY)
    def test_reply(self):  # 「返信」: to the thread's first comment
        body = "直しました <!-- auto:task -->\n"
        path = self.file("reply.md", body)
        self.gh.serve({f"POST {REPO}/pulls/7/comments/201/replies": {"status": 201, "json": {"id": 205, "html_url": f"{URL}/pull/7#discussion_r205"}}})
        self.assertEqual(self.sh(PR_REPLY, {**BASE, "N": "7", "スレッドの先頭の id": "201", "本文のファイル": sq(path)}).stdout, f"{URL}/pull/7#discussion_r205\n")
        self.assertEqual(self.gh.requests(), [("POST", f"{REPO}/pulls/7/comments/201/replies", {"body": body})])

    @runs(PR_REQUEST_REVIEW)
    def test_request_a_review(self):  # 「レビューの依頼」: one person at a time; one who can't be asked is refused with 422
        self.gh.serve({f"POST {REPO}/pulls/7/requested_reviewers": [
            {"when": {"reviewers": ["alice"]}, "status": 201, "json": {"number": 7, "requested_reviewers": [{"login": "bob"}, {"login": "alice"}]}},
            {"when": {"reviewers": ["carol"]}, "status": 422, "json": {"message": "Reviews may only be requested from collaborators."}}]})
        self.assertEqual(self.sh(PR_REQUEST_REVIEW, {**BASE, "N": "7", "login": "alice"}).stdout, '["bob","alice"]\n')
        self.assertIn("HTTP 422", self.sh(PR_REQUEST_REVIEW, {**BASE, "N": "7", "login": "carol"}, ok=False).stderr)
        self.assertEqual(self.gh.requests(), [("POST", f"{REPO}/pulls/7/requested_reviewers", {"reviewers": ["alice"]}),
                                              ("POST", f"{REPO}/pulls/7/requested_reviewers", {"reviewers": ["carol"]})])

    @runs(PR_LABEL_ADD, PR_LABEL_REMOVE)
    def test_label(self):  # 「ラベル」: through the issue of the same number
        self.gh.serve({f"POST {REPO}/issues/7/labels": {"json": [{"name": "bug"}, {"name": "auto-task-done"}]},
                       f"DELETE {REPO}/issues/7/labels/auto-task-done": {"json": [{"name": "bug"}]}})
        self.sh(PR_LABEL_ADD, {**BASE, "N": "7"})
        self.sh(PR_LABEL_REMOVE, {**BASE, "N": "7"})
        self.assertEqual(self.gh.requests(), [("POST", f"{REPO}/issues/7/labels", {"labels": ["auto-task-done"]}),
                                              ("DELETE", f"{REPO}/issues/7/labels/auto-task-done", {})])

    @runs(PR_UPDATE_BRANCH)
    def test_update_the_branch(self):  # 「ブランチの更新」: 202 for the head checked; another head is refused with 422
        self.gh.serve({f"PUT {REPO}/pulls/7/update-branch": [
            {"when": {"expected_head_sha": HEAD_SHA}, "status": 202, "json": {"message": "Updating pull request branch.", "url": f"{URL}/pull/7"}},
            {"status": 422, "json": {"message": "expected head sha didn't match current head ref."}}]})
        self.sh(PR_UPDATE_BRANCH, {**BASE, "N": "7", "head の sha": HEAD_SHA})
        self.sh(PR_UPDATE_BRANCH, {**BASE, "N": "7", "head の sha": BASE_SHA}, ok=False)
        self.assertEqual(self.gh.requests(), [("PUT", f"{REPO}/pulls/7/update-branch", {"expected_head_sha": HEAD_SHA}),
                                              ("PUT", f"{REPO}/pulls/7/update-branch", {"expected_head_sha": BASE_SHA})])

    @runs(PR_MERGE)
    def test_merge(self):  # 「マージ」: each method, only for the head checked; a refusal (405) fails the command
        merged = "m" * 40
        self.gh.serve({f"PUT {REPO}/pulls/7/merge": [
            {"when": {"sha": HEAD_SHA}, "json": {"merged": True, "sha": merged, "message": "Pull Request successfully merged"}},
            {"status": 405, "json": {"message": "Merge commits are not allowed on this repository."}}]})
        for method in ("squash", "merge", "rebase"):
            with self.subTest(method=method):
                out = self.sh(PR_MERGE, {**BASE, "N": "7", "squash | merge | rebase": method, "head の sha": HEAD_SHA}).stdout
                self.assertEqual(json.loads(out), {"merged": True, "sha": merged, "message": "Pull Request successfully merged"})
                self.assertEqual(self.gh.requests()[-1], ("PUT", f"{REPO}/pulls/7/merge", {"merge_method": method, "sha": HEAD_SHA}))
        self.assertIn("HTTP 405", self.sh(PR_MERGE, {**BASE, "N": "7", "squash | merge | rebase": "merge", "head の sha": BASE_SHA}, ok=False).stderr)


@needs("bash", "jq")
class ChecksTest(DocCase):
    """checks.md's gh commands through the fake gh (its two `git rev-parse` run in HistoryTest)."""

    def encoded(self, name: str) -> str:
        """The base as git.md's 「共通」 encodes it for a path."""
        return self.sh(GIT_ENCODE, {"名前": sq(name)}).stdout.strip()

    @runs(CHECKS_ACTIVITY)
    def test_push_times(self):  # 「push の時刻」: every activity of the branch, so the push of the head can be found
        def activity(kind, before, after, at):
            return {"id": at, "activity_type": kind, "ref": "refs/heads/claude/proj-1--fix", "before": before, "after": after, "timestamp": at,
                    "actor": {"login": ME, "type": "User"}}

        zero = "0" * 40
        pages = [[activity("push", BASE_SHA, HEAD_SHA, "2026-12-02T10:00:00Z"), activity("branch_deletion", HEAD_SHA, zero, "2026-12-02T09:00:00Z")],
                 [activity("force_push", "f" * 40, HEAD_SHA, "2026-12-01T10:00:00Z"), activity("branch_creation", zero, BASE_SHA, "2026-12-01T09:00:00Z")]]
        self.gh.serve({f"GET {REPO}/activity": {"when": {"ref": "refs/heads/claude/proj-1--fix"}, "pages": pages}})
        got = rows(self.sh(CHECKS_ACTIVITY, {**BASE, "PR のブランチ": "claude/proj-1--fix"}).stdout)
        self.assertEqual(got[0], {"activity_type": "push", "before": BASE_SHA, "after": HEAD_SHA, "timestamp": "2026-12-02T10:00:00Z", "actor": ME})
        self.assertEqual([item["activity_type"] for item in got], ["push", "branch_deletion", "force_push", "branch_creation"])
        pushed = max(item["timestamp"] for item in got if item["activity_type"] != "branch_deletion" and item["after"] == HEAD_SHA)
        self.assertEqual(pushed, "2026-12-02T10:00:00Z", "the newest push whose `after` is the head")
        self.assertEqual(self.gh.requests(), [("GET", f"{REPO}/activity", {"per_page": 100, "ref": "refs/heads/claude/proj-1--fix"})])
        self.assertTrue(self.gh.calls()[0]["paginate"])

    @runs(CHECKS_WORKFLOWS, CHECKS_WORKFLOW_RAW)
    def test_workflow_files(self):  # 「PR で走るチェックの定義」 1 (files only, at either sha; 404 is no workflow) and 2 (the text)
        listing = [{"type": "file", "path": ".github/workflows/ci.yml", "name": "ci.yml"}, {"type": "dir", "path": ".github/workflows/shared"},
                   {"type": "file", "path": ".github/workflows/release.yaml"}, {"type": "symlink", "path": ".github/workflows/link.yml"},
                   {"type": "submodule", "path": ".github/workflows/sub"}]
        text = "name: ci\non:\n  pull_request:\n    branches: [main]\n"
        self.gh.serve({f"GET {REPO}/contents/.github/workflows": [{"when": {"ref": HEAD_SHA}, "json": listing},
                                                                  {"when": {"ref": BASE_SHA}, "json": listing[:2]},
                                                                  {"status": 404, "json": {"message": "Not Found"}}],
                       f"GET {REPO}/contents/.github/workflows/ci.yml": {"when": {"ref": BASE_SHA}, "json": {"type": "file", "content": "bmFtZQ=="}, "raw": text}})
        sha = "head の sha | ベースの先頭の sha"
        self.assertEqual(self.sh(CHECKS_WORKFLOWS, {**BASE, sha: HEAD_SHA}).stdout, ".github/workflows/ci.yml\n.github/workflows/release.yaml\n")
        self.assertEqual(self.sh(CHECKS_WORKFLOWS, {**BASE, sha: BASE_SHA}).stdout, ".github/workflows/ci.yml\n")
        self.assertIn("HTTP 404", self.sh(CHECKS_WORKFLOWS, {**BASE, sha: "d" * 40}, ok=False).stderr)
        self.assertEqual(self.sh(CHECKS_WORKFLOW_RAW, {**BASE, "パス": ".github/workflows/ci.yml", sha: BASE_SHA}).stdout, text)
        self.assertEqual([(call["method"], call["path"], call["fields"]) for call in self.gh.calls()],
                         [("GET", f"{REPO}/contents/.github/workflows", {"ref": HEAD_SHA}), ("GET", f"{REPO}/contents/.github/workflows", {"ref": BASE_SHA}),
                          ("GET", f"{REPO}/contents/.github/workflows", {"ref": "d" * 40}), ("GET", f"{REPO}/contents/.github/workflows/ci.yml", {"ref": BASE_SHA})])
        self.assertEqual(self.gh.calls()[-1]["headers"], ["Accept: application/vnd.github.raw"])

    @runs(CHECKS_PROTECTION, GIT_ENCODE)
    def test_required_checks_of_the_protection(self):  # 3: the contexts when they are there, `[]` when the protection or the field is not
        cases = {"main": ({"protected": True, "protection": {"enabled": True, "required_status_checks": {"enforcement_level": "everyone", "contexts": ["ci/test", "lint"],
                                                                                                          "checks": [{"context": "ci/test", "app_id": 1}]}}},
                          '["ci/test","lint"]'),
                 "release/1.x": ({"protected": True, "protection": {"enabled": True, "required_status_checks": {"enforcement_level": "off", "contexts": []}}}, "[]"),
                 "dev": ({"protected": False}, "[]"),
                 "staging": ({"protected": True, "protection": {"enabled": True}}, "[]"),
                 "hotfix#1": ({"protected": True, "protection": {"enabled": True, "required_status_checks": None}}, "[]"),
                 "機能/新": ({"protected": True, "protection": {"enabled": True, "required_status_checks": {"enforcement_level": "everyone", "contexts": None}}}, "[]")}
        routes = {f"GET {REPO}/branches/{urllib.parse.quote(name, safe='')}": {"json": {"name": name, **body}} for name, (body, _) in cases.items()}
        self.gh.serve(routes)
        for name, (_, expected) in cases.items():
            with self.subTest(base=name):
                self.assertEqual(self.sh(CHECKS_PROTECTION, {**BASE, "URL エンコードしたベース": self.encoded(name)}).stdout, expected + "\n")
        self.assertEqual([call["path"] for call in self.gh.calls()], list(r.split(" ", 1)[1] for r in routes))

    @runs(CHECKS_RULES)
    def test_required_checks_of_the_rulesets(self):  # 4: the contexts of every required_status_checks rule, and nothing of other rules
        rules = [{"type": "deletion", "ruleset_id": 1},
                 {"type": "required_status_checks", "ruleset_id": 2, "parameters": {"strict_required_status_checks_policy": False,
                                                                                    "required_status_checks": [{"context": "ci/test"}, {"context": "build", "integration_id": 5}]}},
                 {"type": "pull_request", "ruleset_id": 2, "parameters": {"required_approving_review_count": 1}},
                 {"type": "required_status_checks", "ruleset_id": 3, "parameters": {"required_status_checks": [{"context": "e2e"}]}}]
        self.gh.serve({f"GET {REPO}/rules/branches/main": {"json": rules},
                       f"GET {REPO}/rules/branches/release%2F1.x": {"json": [rules[0], rules[2]]},
                       f"GET {REPO}/rules/branches/dev": {"json": []}})
        self.assertEqual(self.sh(CHECKS_RULES, {**BASE, "URL エンコードしたベース": "main"}).stdout, '["ci/test","build","e2e"]\n')
        self.assertEqual(self.sh(CHECKS_RULES, {**BASE, "URL エンコードしたベース": "release%2F1.x"}).stdout, "[]\n")
        self.assertEqual(self.sh(CHECKS_RULES, {**BASE, "URL エンコードしたベース": "dev"}).stdout, "[]\n")
        self.assertEqual([request[:3] for request in self.gh.requests()], [("GET", f"{REPO}/rules/branches/main", {}),
                                                                          ("GET", f"{REPO}/rules/branches/release%2F1.x", {}), ("GET", f"{REPO}/rules/branches/dev", {})])

    @runs(CHECKS_RUNS)
    def test_runs_of_a_commit(self):  # 「PR で走らない Actions」: each run's suite, event and workflow file, over every page
        def run(number, suite, event, path):
            return {"id": number, "name": f"w{number}", "check_suite_id": suite, "event": event, "path": path, "head_sha": BASE_SHA, "status": "completed"}

        pages = [{"total_count": 3, "workflow_runs": [run(1, 11, "push", ".github/workflows/a.yml"), run(2, 12, "schedule", ".github/workflows/nightly.yml")]},
                 {"total_count": 3, "workflow_runs": [run(3, 13, "dynamic", "dynamic/github-code-scanning/codeql")]}]
        self.gh.serve({f"GET {REPO}/actions/runs": {"when": {"head_sha": BASE_SHA}, "pages": pages}})
        self.assertEqual(rows(self.sh(CHECKS_RUNS, {**BASE, "比べるコミットの sha": BASE_SHA}).stdout),
                         [{"check_suite_id": 11, "event": "push", "path": ".github/workflows/a.yml"},
                          {"check_suite_id": 12, "event": "schedule", "path": ".github/workflows/nightly.yml"},
                          {"check_suite_id": 13, "event": "dynamic", "path": "dynamic/github-code-scanning/codeql"}])
        self.assertEqual(self.gh.requests(), [("GET", f"{REPO}/actions/runs", {"per_page": 100, "head_sha": BASE_SHA})])

    @runs(CHECKS_RUN_OUTPUT, CHECKS_JOB_LOGS)
    def test_what_failed(self):  # 「コードを直す失敗」: the check run's output, and the job's log for github-actions
        output = {"title": "2 failures", "summary": "tests failed", "text": None, "annotations_count": 2, "annotations_url": "u"}
        log = "2026-12-01T10:00:00.0Z ##[group]Run tests\n2026-12-01T10:00:01.0Z ##[error]test_a failed\n"
        self.gh.serve({f"GET {REPO}/check-runs/9001": {"json": {"id": 9001, "name": "test", "output": output, "app": {"slug": "github-actions"}}},
                       f"GET {REPO}/actions/jobs/9001/logs": {"raw": log}})
        self.assertEqual(json.loads(self.sh(CHECKS_RUN_OUTPUT, {**BASE, "id": "9001"}).stdout), output)
        self.assertEqual(self.sh(CHECKS_JOB_LOGS, {**BASE, "id": "9001"}).stdout, log)
        self.assertEqual(self.gh.requests(), [("GET", f"{REPO}/check-runs/9001", {}), ("GET", f"{REPO}/actions/jobs/9001/logs", {})])


@needs("bash", "jq")
class TrackerRestTest(DocCase):
    """The tracker's github-rest.md (the unattended GitHub reference), every command, through the fake gh: each names the host."""

    def assert_host(self):
        self.assertEqual({call["hostname"] for call in self.gh.calls()}, {HOST})

    @runs(REST_CONNECTION, PREPARE_REPO, SKILL_REPO)
    def test_connection(self):  # 「共通」: the host and the repository answer (and SKILL.md / prepare.md's `gh api repos/<owner>/<repo>`)
        repo = {"full_name": f"{OWNER}/{REPO_NAME}", "default_branch": "main", "allow_squash_merge": True}
        self.gh.serve({f"GET {REPO}": {"json": repo}})
        self.assertEqual(self.sh(REST_CONNECTION, BASE).stdout, f"{OWNER}/{REPO_NAME}\n")
        self.assert_host()
        for key in (PREPARE_REPO, SKILL_REPO):
            with self.subTest(file=key[0]):
                self.assertEqual(json.loads(self.sh(key, BASE).stdout), repo)
        self.assertEqual([request[:2] for request in self.gh.requests()], [("GET", REPO)] * 3)

    @runs(REST_SEARCH)
    def test_search(self):  # 「探す」: one page at a time, PRs left out of `issues` but counted in `count`
        def issue(number, pr=False, labels=("bug",)):
            entry = {"number": number, "title": f"t{number}", "state": "open", "labels": [{"name": name} for name in labels], "assignees": [{"login": ME}],
                     "created_at": "2026-12-01T00:00:00Z", "updated_at": "2026-12-02T00:00:00Z", "html_url": f"{URL}/issues/{number}", "body": "b"}
            if pr:
                entry["pull_request"] = {"url": "u"}
            return entry

        self.gh.serve({f"GET {REPO}/issues": {"pages": [[issue(1), issue(2, pr=True), issue(3, labels=())], [issue(4)]]}})
        combos = (("open", "created", "desc"), ("closed", "updated", "asc"), ("all", "created", "asc"))
        for state, sort, direction in combos:
            with self.subTest(state=state, sort=sort, direction=direction):
                table = {**BASE, "open | closed | all": state, "updated | created": sort, "desc | asc": direction}
                first = json.loads(self.sh(REST_SEARCH, {**table, "N": "1"}).stdout)
                self.assertEqual(first["count"], 3)
                self.assertEqual([item["number"] for item in first["issues"]], [1, 3])
                self.assertEqual(first["issues"][0], {"number": 1, "title": "t1", "state": "open", "labels": ["bug"], "assignees": [ME],
                                                      "created_at": "2026-12-01T00:00:00Z", "updated_at": "2026-12-02T00:00:00Z", "html_url": f"{URL}/issues/1"})
                self.assertEqual(json.loads(self.sh(REST_SEARCH, {**table, "N": "2"}).stdout), {"count": 1, "issues": [{
                    "number": 4, "title": "t4", "state": "open", "labels": ["bug"], "assignees": [ME], "created_at": "2026-12-01T00:00:00Z",
                    "updated_at": "2026-12-02T00:00:00Z", "html_url": f"{URL}/issues/4"}]})
                self.assertEqual(json.loads(self.sh(REST_SEARCH, {**table, "N": "3"}).stdout), {"count": 0, "issues": []}, "past the last page")
                self.assertEqual(self.gh.requests()[-3:], [("GET", f"{REPO}/issues", {"state": state, "sort": sort, "direction": direction, "per_page": 100, "page": n})
                                                           for n in (1, 2, 3)])
        self.assert_host()

    @runs(REST_VIEW, REST_COMMENTS)
    def test_view(self):  # 「見る」 1 and 2: the writer, and the app that wrote for a person (null when none)
        issue = {"id": 900, "number": 5, "title": "t", "body": "b", "user": {"login": "alice", "type": "User"}, "state": "closed", "state_reason": "completed",
                 "labels": [{"name": "bug"}], "assignees": [{"login": ME}], "updated_at": "2026-12-02T00:00:00Z", "html_url": f"{URL}/issues/5",
                 "performed_via_github_app": None}
        comments = [[{"id": 1, "user": {"login": "alice", "type": "User"}, "created_at": "c", "updated_at": "u", "body": "x", "html_url": "h1"},
                     {"id": 2, "user": {"login": "alice", "type": "User"}, "performed_via_github_app": {"slug": "linear"}, "created_at": "c", "updated_at": "u",
                      "body": "y", "html_url": "h2"}],
                    [{"id": 3, "user": {"login": "ci[bot]", "type": "Bot"}, "performed_via_github_app": None, "created_at": "c", "updated_at": "u", "body": "z",
                      "html_url": "h3"}]]
        self.gh.serve({f"GET {REPO}/issues/5": {"json": issue}, f"GET {REPO}/issues/6": {"json": {**issue, "number": 6, "performed_via_github_app": {"slug": "linear"}}},
                       f"GET {REPO}/issues/5/comments": {"pages": comments}})
        self.assertEqual(json.loads(self.sh(REST_VIEW, {**BASE, "N": "5"}).stdout),
                         {"id": 900, "number": 5, "title": "t", "body": "b", "author": "alice", "author_type": "User", "author_app": None, "state": "closed",
                          "state_reason": "completed", "labels": ["bug"], "assignees": [ME], "updated_at": "2026-12-02T00:00:00Z", "html_url": f"{URL}/issues/5"})
        self.assertEqual(json.loads(self.sh(REST_VIEW, {**BASE, "N": "6"}).stdout)["author_app"], "linear")
        got = rows(self.sh(REST_COMMENTS, {**BASE, "N": "5"}).stdout)
        self.assertEqual([(item["id"], item["user"], item["user_type"], item["app"]) for item in got],
                         [(1, "alice", "User", None), (2, "alice", "User", "linear"), (3, "ci[bot]", "Bot", None)])
        self.assertEqual(got[0], {"id": 1, "user": "alice", "user_type": "User", "app": None, "created_at": "c", "updated_at": "u", "body": "x", "html_url": "h1"})
        self.assertEqual([request[:3] for request in self.gh.requests()], [("GET", f"{REPO}/issues/5", {}), ("GET", f"{REPO}/issues/6", {}),
                                                                          ("GET", f"{REPO}/issues/5/comments", {"per_page": 100})])
        self.assert_host()

    @runs(REST_EVENTS)
    def test_events(self):  # 「見る」 3: labeled, unlabeled and renamed only, with the app when one acted for a person
        def event(number, kind, app=None, label=None, actor=("alice", "User")):
            entry = {"id": number, "event": kind, "actor": {"login": actor[0], "type": actor[1]}, "created_at": f"2026-12-0{number}T00:00:00Z",
                     "performed_via_github_app": app}
            if label:
                entry["label"] = {"name": label, "color": "fff"}
            return entry

        pages = [[event(1, "labeled", label="auto-stopped"), event(2, "assigned"), event(3, "unlabeled", app={"slug": "auto-labeler"}, label="auto-stopped"),
                  event(4, "closed")],
                 [{**event(5, "renamed"), "rename": {"from": "a", "to": "b"}}, event(6, "milestoned"), event(7, "labeled", label="bug", actor=("ci[bot]", "Bot")),
                  event(8, "referenced"), event(9, "unassigned")]]
        self.gh.serve({f"GET {REPO}/issues/5/events": {"pages": pages}})
        self.assertEqual(rows(self.sh(REST_EVENTS, {**BASE, "N": "5"}).stdout), [
            {"event": "labeled", "label": "auto-stopped", "actor": "alice", "actor_type": "User", "actor_app": None, "created_at": "2026-12-01T00:00:00Z"},
            {"event": "unlabeled", "label": "auto-stopped", "actor": "alice", "actor_type": "User", "actor_app": "auto-labeler", "created_at": "2026-12-03T00:00:00Z"},
            {"event": "renamed", "label": None, "actor": "alice", "actor_type": "User", "actor_app": None, "created_at": "2026-12-05T00:00:00Z"},
            {"event": "labeled", "label": "bug", "actor": "ci[bot]", "actor_type": "Bot", "actor_app": None, "created_at": "2026-12-07T00:00:00Z"}])
        self.assertEqual(self.gh.requests(), [("GET", f"{REPO}/issues/5/events", {"per_page": 100})])
        self.assertTrue(self.gh.calls()[0]["paginate"])
        self.assert_host()

    @runs(REST_COMMENT)
    def test_comment(self):  # 「コメント」: the body from a file outside the work tree
        body = "[auto:task] PR を作りました: https://x\n"
        path = os.path.join(self.tmp, "c.md")
        Path(path).write_text(body, encoding="utf-8")
        self.gh.serve({f"POST {REPO}/issues/5/comments": {"status": 201, "json": {"id": 1, "html_url": f"{URL}/issues/5#issuecomment-1"}}})
        self.assertEqual(self.sh(REST_COMMENT, {**BASE, "N": "5", "file": sq(path)}).stdout, f"{URL}/issues/5#issuecomment-1\n")
        self.assertEqual(self.gh.requests(), [("POST", f"{REPO}/issues/5/comments", {"body": body})])
        self.assert_host()

    @runs(REST_LABEL_ADD, REST_LABEL_REMOVE, REST_ENCODE)
    def test_labels(self):  # 「ラベル」: the name as a value, and encoded in the path to take it off
        for label in ("auto-stopped", "status: in review", "won't fix", "優先度/高", "a#b%c"):
            with self.subTest(label=label):
                encoded = self.sh(REST_ENCODE, {"ラベル": sq(label)}).stdout.strip()
                self.assertEqual(urllib.parse.unquote(encoded), label)
                self.gh.serve({f"POST {REPO}/issues/5/labels": {"json": [{"name": label}]}, f"DELETE {REPO}/issues/5/labels/{encoded}": {"json": []}})
                self.sh(REST_LABEL_ADD, {**BASE, "N": "5", "ラベル": sq(label)})
                self.sh(REST_LABEL_REMOVE, {**BASE, "N": "5", "URL エンコードしたラベル": encoded})
                self.assertEqual(self.gh.requests(), [("POST", f"{REPO}/issues/5/labels", {"labels": [label]}), ("DELETE", f"{REPO}/issues/5/labels/{encoded}", {})])
                self.assert_host()

    @runs(REST_CLOSE, REST_REOPEN)
    def test_state(self):  # 「状態を進める」: close with each reason, open again
        self.gh.serve({f"PATCH {REPO}/issues/5": {"json": {"number": 5}}})
        for reason in ("completed", "not_planned"):
            self.sh(REST_CLOSE, {**BASE, "N": "5", "completed | not_planned": reason})
        self.sh(REST_REOPEN, {**BASE, "N": "5"})
        self.assertEqual(self.gh.requests(), [("PATCH", f"{REPO}/issues/5", {"state": "closed", "state_reason": "completed"}),
                                              ("PATCH", f"{REPO}/issues/5", {"state": "closed", "state_reason": "not_planned"}),
                                              ("PATCH", f"{REPO}/issues/5", {"state": "open"})])
        self.assert_host()


class GitCase(DocCase):
    """A bare `origin` with a `main`, and `seed`, a repository that pushes to it."""

    def setUp(self):
        super().setUp()
        self.origin, self.seed, self.clone = (os.path.join(self.root, name) for name in ("origin.git", "seed", "clone"))
        self.git(None, "init", "-q", "--bare", "-b", "main", self.origin)
        self.git(None, "init", "-q", "-b", "main", self.seed)
        self.git(self.seed, "remote", "add", "origin", self.origin)
        self.base = self.commit(self.seed, {".gitignore": "/.env\nnode_modules/\n", "a.txt": "a\n"}, "base")
        self.git(self.seed, "push", "-q", "origin", "main")

    def git(self, where: str | None, *args: str) -> str:
        command = ["git", *(["-C", where] if where else []), *args]
        result = subprocess.run(command, cwd=self.root, capture_output=True, text=True, encoding="utf-8", env=self.env)
        if result.returncode != 0:
            raise AssertionError(f"{' '.join(command)}: {result.stderr}")
        return result.stdout

    def commit(self, where: str, files: dict[str, str | None], message: str) -> str:
        for name, text in files.items():
            path = Path(where, name)
            if text is None:
                path.unlink()
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
        self.git(where, "add", "-A")
        self.git(where, "commit", "-q", "-m", message)
        return self.sha(where, "HEAD")

    def sha(self, where: str, ref: str) -> str:
        return self.git(where, "rev-parse", ref).strip()

    def branch(self, name: str, files: dict[str, str | None], message: str, start: str = "main") -> str:
        """A commit on `name` (made from `start` in the seed) pushed to origin."""
        self.git(self.seed, "switch", "-q", "-C", name, start)
        made = self.commit(self.seed, files, message)
        self.git(self.seed, "push", "-q", "origin", f"HEAD:refs/heads/{name}")
        self.git(self.seed, "switch", "-q", "main")
        return made

    def worktree_lines(self) -> list[str]:
        return [line[len("worktree "):] for line in self.git(self.clone, "worktree", "list", "--porcelain").splitlines() if line.startswith("worktree ")]


@needs("git", "bash", "find", "xargs")
class PrepareTest(GitCase):
    """prepare.md: taking everything from origin (a full and a shallow clone), the person's checkout's mark, and the cleanup."""

    def setUp(self):
        super().setUp()
        self.commit(self.seed, {"b.txt": "b\n"}, "second")
        self.git(self.seed, "push", "-q", "origin", "main")
        self.fix = self.branch("claude/proj-1--fix", {"c.txt": "c\n"}, "fix\n\nAuto-Task: PROJ-1", start="main~1")

    @runs(PREPARE_IS_SHALLOW, PREPARE_FETCH, PREPARE_UNSHALLOW)
    def test_fetch_a_full_clone(self):  # 「取ってくる」: not shallow, so the 2nd takes every branch, new ones included
        self.git(None, "clone", "-q", self.origin, self.clone)
        late = self.branch("claude/proj-2--late", {"d.txt": "d\n"}, "late")
        moved = self.commit(self.seed, {"a.txt": "a2\n"}, "main moves")
        self.git(self.seed, "push", "-q", "origin", "main")
        self.assertEqual(self.sh(PREPARE_IS_SHALLOW, cwd=self.clone).stdout, "false\n")
        self.sh(PREPARE_FETCH, cwd=self.clone)
        self.assertEqual((self.sha(self.clone, "origin/main"), self.sha(self.clone, "origin/claude/proj-2--late"), self.sha(self.clone, "origin/claude/proj-1--fix")),
                         (moved, late, self.fix))
        # the 3rd is for a shallow clone only: on a full one git refuses it, so the 1st decides
        self.assertIn("unshallow", self.sh(PREPARE_UNSHALLOW, cwd=self.clone, ok=False).stderr)

    @runs(PREPARE_IS_SHALLOW, PREPARE_UNSHALLOW)
    def test_fetch_a_shallow_clone(self):  # 「取ってくる」: shallow, so the 3rd takes every branch and the whole history
        self.git(None, "clone", "-q", "--depth", "1", f"file://{self.origin}", self.clone)
        self.assertEqual(self.sh(PREPARE_IS_SHALLOW, cwd=self.clone).stdout, "true\n")
        self.assertNotIn("origin/claude/proj-1--fix", self.git(self.clone, "branch", "-r"), "a shallow clone takes the default branch only")
        self.sh(PREPARE_UNSHALLOW, cwd=self.clone)
        self.assertEqual(self.sh(PREPARE_IS_SHALLOW, cwd=self.clone).stdout, "false\n")
        self.assertEqual(self.sha(self.clone, "origin/claude/proj-1--fix"), self.fix)
        self.assertEqual(self.git(self.clone, "rev-list", "--count", "origin/main").strip(), "2")
        self.assertEqual(self.git(self.clone, "merge-base", "origin/main", "origin/claude/proj-1--fix").strip(), self.base, "the fork point can be read")

    @runs(PREPARE_TOPLEVEL, PREPARE_FINGERPRINT)
    def test_the_checkout_mark(self):  # 「手元のチェックアウトの印」 (light; test_auto_skill.py runs it in depth)
        self.git(None, "clone", "-q", self.origin, self.clone)
        sub = os.path.join(self.clone, "sub")
        os.makedirs(sub)
        self.assertEqual(self.sh(PREPARE_TOPLEVEL, cwd=sub).stdout.strip(), os.path.realpath(self.clone))
        mark = self.sh(PREPARE_FINGERPRINT, cwd=self.clone).stdout
        self.assertEqual(len(mark.splitlines()), 4, "HEAD, the status list, the tracked contents, the untracked contents")
        self.assertEqual(mark.splitlines()[0], self.sha(self.clone, "HEAD"))
        self.assertEqual(self.sh(PREPARE_FINGERPRINT, cwd=sub).stdout, mark, "from a subdirectory too, the whole checkout")
        Path(self.clone, "a.txt").write_text("changed\n", encoding="utf-8")
        changed = self.sh(PREPARE_FINGERPRINT, cwd=sub).stdout
        self.assertNotEqual(changed.splitlines()[2], mark.splitlines()[2])
        Path(self.clone, "new.txt").write_text("1\n", encoding="utf-8")
        before = self.sh(PREPARE_FINGERPRINT, cwd=sub).stdout
        Path(self.clone, "new.txt").write_text("2\n", encoding="utf-8")
        after = self.sh(PREPARE_FINGERPRINT, cwd=sub).stdout
        self.assertEqual(before.splitlines()[:3], after.splitlines()[:3])
        self.assertNotEqual(before.splitlines()[3], after.splitlines()[3], "an untracked file at the root, changed again")

    @runs(PREPARE_WORKTREES, PREPARE_FIND_OLD, PREPARE_REMOVE)
    def test_cleanup(self):  # 「前の実行の作業場所を片付ける」: `auto-task.` worktrees that are gone or older than a day, and nothing else
        self.git(None, "clone", "-q", self.origin, self.clone)

        def add(name: str) -> str:
            path = os.path.join(self.tmp, name)
            self.git(self.clone, "worktree", "add", "-q", "--detach", path, "origin/main")
            return path

        old, fresh, gone, other, nested = (add(name) for name in ("auto-task.old111", "auto-task.new222", "auto-task.gone33", "keep-me", "auto-task.box/inner"))
        shutil.rmtree(gone)
        two_days_ago = time.time() - 2 * 86400
        for path in (old, other, nested):
            os.utime(path, (two_days_ago, two_days_ago))
        listing = self.sh(PREPARE_WORKTREES, cwd=self.clone).stdout
        removed = []
        for group in listing.strip().split("\n\n"):
            lines = group.splitlines()
            self.assertTrue(lines[0].startswith("worktree "), group)
            path = lines[0][len("worktree "):]
            if not os.path.basename(path).startswith("auto-task."):
                continue
            prunable = any(line.split(" ", 1)[0] == "prunable" for line in lines[1:])
            found = self.sh(PREPARE_FIND_OLD, {"パス": sq(path)}, cwd=self.clone, ok=None).stdout
            if prunable or found.strip() == path:
                self.sh(PREPARE_REMOVE, {"パス": sq(path)}, cwd=self.clone)
                removed.append(os.path.basename(path))
        self.assertEqual(sorted(removed), ["auto-task.gone33", "auto-task.old111"])
        self.assertFalse(os.path.exists(old))
        left = sorted(os.path.realpath(path) for path in self.worktree_lines())
        self.assertEqual(left, sorted(os.path.realpath(path) for path in (self.clone, fresh, other, nested)))


@needs("git", "bash", "grep", "tr", "sed", "mktemp")
class WorktreeTest(GitCase):
    """git.md: the branch name, the names from outside, the worktree's life, and the files that go into review and the commit;
    with SKILL.md's merge base and log and subagents.md's `git -C '<作業場所>' <サブコマンド>` in the worktree."""

    def setUp(self):
        super().setUp()
        self.fork = self.base
        self.main = self.commit(self.seed, {"main.txt": "on main\n"}, "main moves\n\nAuto-Task: OLD-1")
        self.git(self.seed, "push", "-q", "origin", "main")
        self.pr_head = self.branch("claude/proj-1--fix", {"fix.txt": "fix\n"}, "PROJ-1: fix\n\nAuto-Task: PROJ-1", start=self.fork)
        self.wip_head = self.branch("claude/proj-2--wip", {"wip.txt": "wip\n"}, "PROJ-2: wip\n\nAuto-Task: PROJ-2")
        self.git(None, "clone", "-q", self.origin, self.clone)

    def form_passes(self, name: str) -> bool:
        return self.sh(GIT_FORM, {"ブランチ名": sq(name)}, ok=None).returncode == 0

    @runs(GIT_KEY, GIT_FORM)
    def test_branch_name(self):  # 「ブランチ名」: the key (lower case, one hyphen per run, none at the ends) and the form
        for key, expected in (("PROJ-12", "proj-12"), ("owner/repo#3", "owner-repo-3"), ("A__1-2", "a-1-2"), ("-x-", "x"), ("ÄB-1", "b-1"), ("Fix Login!", "fix-login")):
            with self.subTest(key=key):
                self.assertEqual(self.sh(GIT_KEY, {"キー": sq(key)}).stdout, expected)
        name = "claude/" + self.sh(GIT_KEY, {"キー": "owner/repo#3"}).stdout + "--" + self.sh(GIT_KEY, {"キー": "Fix Login!"}).stdout
        self.assertTrue(self.form_passes(name), name)
        for good in ("claude/proj-12--fix-login", "claude/a--b"):
            with self.subTest(good=good):
                self.assertTrue(self.form_passes(good))
        for bad in ("claude/proj-12-fix", "claude/a--b--c", "claude/a--b\nx", "claude/A--b", "main", "claude/--b", "claude/a--", "x/claude/a--b",
                    "claude/a--b\n", "claude/a/b--c", "claude/a--b'; touch pwned; '"):
            with self.subTest(bad=bad):
                self.assertFalse(self.form_passes(bad))
        self.assertFalse(os.path.exists(os.path.join(self.root, "pwned")))

    @needs("jq")
    @runs(GIT_CHECK_REF_FORMAT, GIT_ENCODE)
    def test_names_from_outside(self):  # 「共通」: a base passes when the check prints the name itself; the path gets it encoded
        self.git(self.clone, "switch", "-q", "-c", "other")
        self.git(self.clone, "switch", "-q", "main")
        for name in ("main", "release/1.x", "it's", "機能/新"):
            with self.subTest(name=name):
                result = self.sh(GIT_CHECK_REF_FORMAT, {"名前": sq(name)}, cwd=self.clone)
                self.assertEqual(result.stdout, name + "\n")
        for name in ("-x", "a..b", "x y", "@{-1}", "a\nb", ""):  # `@{-1}` passes but names another branch: the output is not the name
            with self.subTest(name=name):
                result = self.sh(GIT_CHECK_REF_FORMAT, {"名前": sq(name)}, cwd=self.clone, ok=None)
                self.assertFalse(result.returncode == 0 and result.stdout == name + "\n")
        # jq 1.6 leaves `!*'()` as they are and 1.7 encodes them, so `it's` is checked by what it means
        for name, expected in (("release/1.x", "release%2F1.x"), ("a b", "a%20b"), ("fix#1", "fix%231"), ("100%", "100%25"), ("機能/新", "%E6%A9%9F%E8%83%BD%2F%E6%96%B0"),
                               ("a?b&c", "a%3Fb%26c"), ("it's", None)):
            with self.subTest(encode=name):
                encoded = self.sh(GIT_ENCODE, {"名前": sq(name)}).stdout
                self.assertTrue(encoded.endswith("\n"))
                encoded = encoded[:-1]
                if expected is not None:
                    self.assertEqual(encoded, expected)
                self.assertEqual(urllib.parse.unquote(encoded), name)
                self.assertRegex(encoded, r"^[A-Za-z0-9._~%!*'()-]+$")
                self.assertNotRegex(encoded, r"%(?![0-9A-F]{2})", "a bare %")

    @runs(GIT_MKTEMP, GIT_WORKTREE_ADD, GIT_TOPLEVEL, SUBAGENTS_GIT_FORM, GIT_INSTALL, SKILL_MERGE_BASE, GIT_PUSH, SKILL_LOG, GIT_WORKTREE_REMOVE)
    def test_worktree_life(self):  # 「作業場所を作る・push する・消す」, from the default branch, a PR's branch and a branch without a PR
        starts = (("main", self.main, self.main, "claude/proj-3--add-x"), ("claude/proj-1--fix", self.pr_head, self.fork, "claude/proj-1--fix"),
                  ("claude/proj-2--wip", self.wip_head, self.main, "claude/proj-2--wip"))
        places = []
        for start, head, fork, target in starts:
            with self.subTest(start=start):
                # macOS sets TMPDIR with a `/` at the end, so mktemp prints `…//auto-task.…`; git's path for it is the clean one
                self.env["TMPDIR"] = self.tmp + ("/" if start == "main" else "")
                made = self.sh(GIT_MKTEMP, cwd=self.clone).stdout
                self.assertTrue(made.endswith("\n"))
                made = made[:-1]
                self.assertEqual(os.path.normpath(os.path.dirname(made)), self.tmp, "under TMPDIR")
                self.assertRegex(os.path.basename(made), r"^auto-task\.[A-Za-z0-9]{6}$")
                self.assertEqual(os.listdir(made), [])
                self.sh(GIT_WORKTREE_ADD, {"作業場所": sq(made), "既定のブランチ | PR のブランチ | PR の無いブランチ": start}, cwd=self.clone)
                place = self.sh(GIT_TOPLEVEL, {"作業場所": sq(made)}, cwd=self.clone).stdout.strip()
                self.assertEqual(place, os.path.realpath(made), "git's own path for the worktree (on macOS /private/var/…, not mktemp's /var/…)")
                places.append(place)
                self.assertEqual(self.sha(place, "HEAD"), head)
                self.assertNotEqual(subprocess.run(["git", "-C", place, "symbolic-ref", "-q", "HEAD"], env=self.env).returncode, 0, "detached: no local branch")
                for sub, expected in (("rev-parse --show-toplevel", place + "\n"), ("status --porcelain", "")):
                    self.assertEqual(self.sh(SUBAGENTS_GIT_FORM, {"作業場所": sq(place), "サブコマンド": sub}, cwd=self.clone).stdout, expected)
                installed = self.sh(GIT_INSTALL, {"作業場所": sq(place), "依存を入れるコマンド": "mkdir -p node_modules/dep && pwd -P"}, cwd=self.clone)
                self.assertEqual(installed.stdout, place + "\n", "the command runs in the worktree")
                self.assertTrue(os.path.isdir(os.path.join(place, "node_modules", "dep")))
                self.assertFalse(os.path.exists(os.path.join(self.clone, "node_modules")), "nothing lands in the person's checkout")
                self.assertEqual(self.sh(SKILL_MERGE_BASE, {"作業場所": sq(place), "ベース": "main"}, cwd=self.clone).stdout, fork + "\n")
                committed = self.commit(place, {f"{os.path.basename(made)}.txt": "work\n"}, f"{target}: work\n\nAuto-Task: PROJ-{len(places)}")
                self.sh(GIT_PUSH, {"作業場所": sq(place), "claude/<キー>--<短い名前> | PR のブランチ | PR の無いブランチ": target}, cwd=self.clone)
                self.assertEqual(self.sha(self.origin, f"refs/heads/{target}"), committed)
                log = self.sh(SKILL_LOG, {"作業場所": sq(place)}, cwd=self.clone).stdout
                self.assertTrue(log.startswith(f"commit {committed}\n"), log[:80])
                self.assertIn(f"    Auto-Task: PROJ-{len(places)}\n", log)
        # someone pushed to the PR's branch since: the push is refused as one the remote got ahead of (git.md 「断られたとき」)
        self.git(self.seed, "fetch", "-q", "origin")
        ahead = self.branch("claude/proj-1--fix", {"theirs.txt": "x\n"}, "someone else", start="origin/claude/proj-1--fix")
        self.commit(places[1], {"mine.txt": "y\n"}, "mine")
        refused = self.sh(GIT_PUSH, {"作業場所": sq(places[1]), "claude/<キー>--<短い名前> | PR のブランチ | PR の無いブランチ": "claude/proj-1--fix"},
                          cwd=self.clone, ok=False)
        self.assertRegex(refused.stderr, r"fetch first|non-fast-forward")
        self.assertEqual(self.sha(self.origin, "refs/heads/claude/proj-1--fix"), ahead, "nothing forced")
        for place in places:  # with changes left in it: --force removes it anyway
            Path(place, "left.txt").write_text("x\n", encoding="utf-8")
            self.sh(GIT_WORKTREE_REMOVE, {"作業場所": sq(place)}, cwd=self.clone)
            self.assertFalse(os.path.exists(place))
        self.assertEqual([os.path.realpath(path) for path in self.worktree_lines()], [os.path.realpath(self.clone)])

    @runs(GIT_MARK_GIVEN, GIT_MARK_EXACT, GIT_MARK_NEW, SKILL_MERGE_BASE, GIT_REVIEWED_MARK, GIT_STAGE, GIT_COMMIT, GIT_COMMITTED_MARK, SKILL_LOG)
    def test_files_for_review_and_commit(self):  # 「レビューとコミットに入れるファイル」, the seven lines in order
        self.commit(self.seed, {"changed.txt": "1\n", "gone.txt": "1\n", "moved.txt": "1\n", "keep.txt": "1\n"}, "files")
        self.git(self.seed, "push", "-q", "origin", "main")
        self.git(self.clone, "fetch", "-q", "origin")
        place = os.path.realpath(os.path.join(self.tmp, "auto-task.files"))
        self.git(self.clone, "worktree", "add", "-q", "--detach", place, "origin/main")
        Path(place, "changed.txt").write_text("2\n", encoding="utf-8")
        os.remove(os.path.join(place, "gone.txt"))  # gone from the work tree only
        self.git(place, "mv", "moved.txt", "moved-to.txt")  # gone from the index and the work tree
        new = ["a\nb.txt", "dir/新しい.txt", "it's.txt", "new [1].txt"]  # git's order
        for name in new + [".env", "left.txt"]:
            Path(place, name).parent.mkdir(parents=True, exist_ok=True)
            Path(place, name).write_text(f"{name}\n", encoding="utf-8")
        changed = ["changed.txt", "gone.txt", "moved.txt", "moved-to.txt", "new [1].txt", "dir/新しい.txt", "a\nb.txt", "it's.txt", ".env"]

        def given(paths):
            return {"'<パス>' '<パス>'": " ".join(f"'{sq(path)}'" for path in paths)}

        def pairs(paths):
            pair = "':(literal)<パス>' ':(exclude,literal)<パス>/'"
            return {f"{pair} {pair}": " ".join(f"':(literal){sq(path)}' ':(exclude,literal){sq(path)}/'" for path in paths)}

        def blob(data: bytes) -> str:
            return subprocess.run(["git", "hash-object", "--stdin"], input=data, cwd=self.root, capture_output=True, check=True,
                                  env=self.env).stdout.decode().strip()

        table = {"作業場所": sq(place)}
        listed = self.sh(GIT_MARK_GIVEN, table, spans=given(changed)).stdout.strip()
        exact = self.sh(GIT_MARK_EXACT, table, spans=pairs(changed)).stdout.strip()
        self.assertEqual(listed, exact, "every path given is a file: the two marks agree")
        self.assertEqual(exact, blob(b"".join(name.encode() + b"\0" for name in new)), "the new files only: no tracked, ignored or ungiven file")
        for paths in (["dir"], ["dir/"], ["."], ["changed.txt", "dir"]):  # a directory brings every file under it: the marks differ
            with self.subTest(paths=paths):
                self.assertNotEqual(self.sh(GIT_MARK_GIVEN, table, spans=given(paths)).stdout, self.sh(GIT_MARK_EXACT, table, spans=pairs(paths)).stdout)
        self.sh(GIT_MARK_NEW, table, spans=pairs(changed))
        tracked = set(filter(None, self.git(place, "ls-files", "-z").split("\0")))
        self.assertEqual(tracked & set(new), set(new), "the new files are marked")
        self.assertFalse(tracked & {".env", "left.txt"})
        self.assertEqual(self.git(place, "diff", "--cached", "--no-renames", "--name-only"), "moved-to.txt\nmoved.txt\n", "only `git mv` staged; the new files are intent-to-add")
        fork = self.sh(SKILL_MERGE_BASE, {**table, "ベース": "main"}, cwd=self.clone).stdout.strip()
        self.assertEqual(fork, self.sha(self.clone, "origin/main"))
        reviewed = self.sh(GIT_REVIEWED_MARK, {**table, "分岐点": fork}).stdout.strip()
        # what that mark covers: every change of the tracked files and the marked new ones, and nothing else
        status = self.git(place, "-c", "core.quotePath=false", "diff", "--no-renames", "--name-status", "-z", fork).split("\0")[:-1]
        self.assertEqual(sorted(zip(status[::2], status[1::2])), sorted([("M", "changed.txt"), ("D", "gone.txt"), ("D", "moved.txt"), ("A", "moved-to.txt")]
                                                                       + [("A", name) for name in new]))
        self.sh(GIT_STAGE, table)
        message = os.path.join(self.tmp, "message.txt")
        Path(message).write_text("PROJ-1: 直す\n\n本文\n\nAuto-Task: PROJ-1\n", encoding="utf-8")
        self.sh(GIT_COMMIT, {**table, "メッセージのファイル": sq(message)})
        self.assertEqual(self.sh(GIT_COMMITTED_MARK, {**table, "分岐点": fork}).stdout.strip(), reviewed, "what was committed is what was reviewed")
        self.assertEqual(self.git(place, "status", "--porcelain"), "?? left.txt\n", "nothing reviewed is left out; the ungiven file stays out")
        self.assertEqual(sorted(self.git(place, "-c", "core.quotePath=false", "diff", "--no-renames", "--name-only", "-z", fork, "HEAD").split("\0")[:-1]),
                         sorted(["changed.txt", "gone.txt", "moved.txt", "moved-to.txt"] + new))
        log = self.sh(SKILL_LOG, table, cwd=self.clone).stdout
        self.assertIn("    PROJ-1: 直す\n", log)
        self.assertIn("    Auto-Task: PROJ-1\n", log)
        # a change made after the review goes into the next commit: the two marks differ, so it is not pushed
        reviewed = self.sh(GIT_REVIEWED_MARK, {**table, "分岐点": fork}).stdout.strip()
        Path(place, "keep.txt").write_text("changed after the review\n", encoding="utf-8")
        self.sh(GIT_STAGE, table)
        self.sh(GIT_COMMIT, {**table, "メッセージのファイル": sq(message)})
        self.assertNotEqual(self.sh(GIT_COMMITTED_MARK, {**table, "分岐点": fork}).stdout.strip(), reviewed)


@needs("git", "bash", "grep", "tr", "sed")
class HistoryTest(GitCase):
    """git-history.md, SKILL.md's two `git ls-remote` and checks.md's two `git rev-parse`, in a clone of origin."""

    @runs(HISTORY_LS_CLAUDE, SKILL_LS_CLAUDE, GIT_FORM, HISTORY_TRAILERS)
    def test_branches_without_a_pr(self):  # 「PR の無いブランチを確かめる」: the branches, their form, and the key of the trailers
        self.commit(self.seed, {"old.txt": "o\n"}, "merged before\n\nAuto-Task: OLD-1")
        self.git(self.seed, "push", "-q", "origin", "main")
        one = [self.branch("claude/proj-1--fix", {"f1.txt": "1\n"}, "one\n\nAuto-Task: PROJ-1")]
        one.append(self.branch("claude/proj-1--fix", {"f2.txt": "2\n"}, "two\n\nAuto-Task: PROJ-1", start="claude/proj-1--fix"))
        mixed = [self.branch("claude/proj-2--mixed", {"m1.txt": "1\n"}, "one\n\nAuto-Task: PROJ-2")]
        mixed.append(self.branch("claude/proj-2--mixed", {"m2.txt": "2\n"}, "another session's commit", start="claude/proj-2--mixed"))
        two = self.branch("claude/proj-3--two", {"t.txt": "t\n"}, "two keys\n\nAuto-Task: PROJ-3\nAuto-Task: PROJ-9")
        none = self.branch("claude/proj-4--none", {"n.txt": "n\n"}, "no trailer")
        self.git(self.seed, "push", "-q", "origin", "main:refs/heads/claude/proj-5--empty")
        for name in ("claude/a/b", "claude/Bad--x", "x/refs/heads/claude/y", "feature/claude-x", "claudex/a", "claude-a"):
            self.git(self.seed, "push", "-q", "origin", f"main:refs/heads/{name}")
        self.git(self.seed, "push", "-q", "origin", "main:refs/tags/claude/v1")
        self.commit(self.seed, {"later.txt": "l\n"}, "main moves on\n\nAuto-Task: OLD-2")
        self.git(self.seed, "push", "-q", "origin", "main")
        self.git(None, "clone", "-q", self.origin, self.clone)
        ours = {"claude/proj-1--fix", "claude/proj-2--mixed", "claude/proj-3--two", "claude/proj-4--none", "claude/proj-5--empty"}
        for key in (HISTORY_LS_CLAUDE, SKILL_LS_CLAUDE):
            with self.subTest(file=key[0]):
                listed = {}
                for line in self.sh(key, cwd=self.clone).stdout.splitlines():
                    sha, ref = line.split("\t")
                    self.assertTrue(ref.startswith("refs/heads/"), ref)
                    listed[ref[len("refs/heads/"):]] = sha
                under = {name for name in listed if name.startswith("claude/")}
                self.assertEqual(under, ours | {"claude/a/b", "claude/Bad--x"}, "every branch under claude/, and no tag")
                self.assertEqual({name for name in listed if self.form_passes(name)}, ours, "the form check leaves this skill's branches only")
                self.assertEqual(listed["claude/proj-1--fix"], one[1])
        trailers = {}
        for name in sorted(ours):
            out = self.sh(HISTORY_TRAILERS, {"既定のブランチ": "main", "ブランチ": name}, cwd=self.clone).stdout
            trailers[name] = out.splitlines()
        self.assertEqual(trailers, {"claude/proj-1--fix": [f"{one[1]} PROJ-1", f"{one[0]} PROJ-1"],
                                    "claude/proj-2--mixed": [f"{mixed[1]} ", f"{mixed[0]} PROJ-2"],
                                    "claude/proj-3--two": [f"{two} PROJ-3,PROJ-9"],
                                    "claude/proj-4--none": [f"{none} "],
                                    "claude/proj-5--empty": []}, "the branch's own commits only, never main's (OLD-1, OLD-2)")

        def continued(lines: list[str]) -> str | None:  # one line or more, and every line's value the same one key
            values = {line.split(" ", 1)[1] for line in lines}
            if not lines or len(values) != 1:
                return None
            value = values.pop()
            return value if re.fullmatch(r"[A-Z][A-Z0-9]*-[0-9]+", value) else None

        self.assertEqual({name: continued(lines) for name, lines in trailers.items() if continued(lines)}, {"claude/proj-1--fix": "PROJ-1"})

    def form_passes(self, name: str) -> bool:
        return self.sh(GIT_FORM, {"ブランチ名": sq(name)}, ok=None).returncode == 0

    @runs(SKILL_LS_KEY, GIT_KEY)
    def test_branches_of_a_ticket(self):  # 「未着手」: the branches of one ticket's key and no other's; empty when there are none
        for name in ("claude/proj-1--fix", "claude/proj-1--other", "claude/proj-12--x", "claude/proj-1-x--y", "claude/owner-repo-3--a", "proj-1--z"):
            self.git(self.seed, "push", "-q", "origin", f"main:refs/heads/{name}")
        self.git(None, "clone", "-q", self.origin, self.clone)
        for ticket, expected in (("PROJ-1", ["refs/heads/claude/proj-1--fix", "refs/heads/claude/proj-1--other"]), ("owner/repo#3", ["refs/heads/claude/owner-repo-3--a"]),
                                 ("PROJ-7", [])):
            with self.subTest(ticket=ticket):
                key = self.sh(GIT_KEY, {"キー": sq(ticket)}).stdout
                result = self.sh(SKILL_LS_KEY, {"ブランチ名のキー": key}, cwd=self.clone)
                self.assertEqual([line.split("\t")[1] for line in result.stdout.splitlines()], expected)

    @runs(HISTORY_APPROVED_IS_ANCESTOR, HISTORY_AFTER_APPROVAL, HISTORY_PARENT_ON_BASE, HISTORY_MERGE_TREE, HISTORY_TREE)
    def test_only_the_base_taken_in(self):  # 「ブランチの更新だけかを確かめる」: a plain merge of the base passes, nothing else does
        if git_version() < (2, 38):
            self.skipTest("git merge-tree --write-tree は git 2.38 から")
        self.commit(self.seed, {"b.txt": "b\n", "c.txt": "c\n"}, "more")
        self.git(self.seed, "push", "-q", "origin", "main")
        self.git(None, "clone", "-q", self.origin, self.clone)
        clone = self.clone
        self.git(clone, "switch", "-q", "-c", "feature", "origin/main")
        approved = self.commit(clone, {"a.txt": "a by the PR\n"}, "the approved head")
        self.git(clone, "switch", "-q", "-c", "base", "origin/main")
        self.commit(clone, {"c.txt": "c moved on\n"}, "the base moves on")
        self.commit(clone, {"d.txt": "d\n"}, "the base moves on again")
        self.git(clone, "push", "-q", "origin", "base:main")
        self.git(clone, "fetch", "-q", "origin")

        def only_the_base(head: str) -> bool:  # the five lines and the rule that joins them, as git-history.md says
            table = {"承認の commit_id": approved, "head の sha": head, "ベース": "main"}
            if self.sh(HISTORY_APPROVED_IS_ANCESTOR, table, cwd=clone, ok=None).returncode != 0:
                return False
            after = self.sh(HISTORY_AFTER_APPROVAL, table, cwd=clone).stdout.splitlines()
            self.assertTrue(after)
            for line in after:
                commit, *parents = line.split()
                if len(parents) != 2:
                    return False
                if not any(self.sh(HISTORY_PARENT_ON_BASE, {"親": parent, "ベース": "main"}, cwd=clone, ok=None).returncode == 0 for parent in parents):
                    return False
                merged = self.sh(HISTORY_MERGE_TREE, {"親1": parents[0], "親2": parents[1]}, cwd=clone, ok=None)
                if merged.returncode != 0:
                    return False
                if merged.stdout.splitlines()[0] != self.sh(HISTORY_TREE, {"コミット": commit}, cwd=clone).stdout.strip():
                    return False
            return True

        def from_approved(*steps):
            self.git(clone, "switch", "-q", "-C", "feature", approved)
            for step in steps:
                step()
            return self.sha(clone, "HEAD")

        update = from_approved(lambda: self.git(clone, "merge", "-q", "--no-edit", "origin/main"))  # GitHub's branch update
        self.assertTrue(only_the_base(update))
        twice = from_approved(lambda: self.git(clone, "merge", "-q", "--no-edit", "origin/main~1"), lambda: self.git(clone, "merge", "-q", "--no-edit", "origin/main"))
        self.assertEqual(len(self.git(clone, "rev-list", "--merges", f"{approved}..{twice}").split()), 2)
        self.assertTrue(only_the_base(twice), "two updates, each a plain merge of the base")

        def hidden_edit():
            self.git(clone, "merge", "-q", "--no-commit", "origin/main")
            Path(clone, "a.txt").write_text("changed inside the merge\n", encoding="utf-8")
            self.git(clone, "commit", "-q", "-a", "--no-edit")

        self.assertFalse(only_the_base(from_approved(hidden_edit)), "an edit hidden in the merge gives another tree")
        self.assertFalse(only_the_base(from_approved(lambda: self.commit(clone, {"e.txt": "e\n"}, "after the approval"))), "one parent: not an update")
        self.git(clone, "switch", "-q", "-c", "side", "origin/main~1")
        self.commit(clone, {"s.txt": "s\n"}, "a branch that is not the base")
        side = self.sha(clone, "HEAD")
        self.assertFalse(only_the_base(from_approved(lambda: self.git(clone, "merge", "-q", "--no-edit", side))), "neither parent is on the base")
        self.git(clone, "switch", "-q", "-C", "rewritten", "origin/main")
        self.assertFalse(only_the_base(self.commit(clone, {"r.txt": "r\n"}, "the approval is not an ancestor")))
        # the base changes the line the PR changed: the merge needed a hand, so merge-tree reports a conflict
        self.git(clone, "switch", "-q", "base")
        self.commit(clone, {"a.txt": "a by the base\n"}, "the base changes a.txt")
        self.git(clone, "push", "-q", "origin", "base:main")
        self.git(clone, "fetch", "-q", "origin")

        def resolved_by_hand():
            subprocess.run(["git", "-C", clone, "merge", "-q", "origin/main"], capture_output=True, env=self.env)
            Path(clone, "a.txt").write_text("a by the base\n", encoding="utf-8")  # one side taken: the tree may even match a plain merge
            self.git(clone, "commit", "-q", "-a", "--no-edit")

        self.assertFalse(only_the_base(from_approved(resolved_by_hand)), "a conflict: merge-tree ends with 1")

    @runs(CHECKS_BASE_SHA, CHECKS_PARENT_SHA)
    def test_shas_the_checks_compare(self):  # checks.md 「チェックが無い」: the base's head, and the commit before the PR's head
        self.git(None, "clone", "-q", self.origin, self.clone)
        clone = self.clone
        self.git(clone, "switch", "-q", "-c", "feature", "origin/main")
        first = self.commit(clone, {"f.txt": "f\n"}, "the PR's first commit")
        self.assertEqual(self.sh(CHECKS_BASE_SHA, {"ベース": "main"}, cwd=clone).stdout, self.base + "\n")
        self.assertEqual(self.sh(CHECKS_PARENT_SHA, {"head の sha": first}, cwd=clone).stdout, self.base + "\n",
                         "a new PR's head: the commit before it is the base's head")
        self.git(clone, "switch", "-q", "-c", "base", "origin/main")
        moved = self.commit(clone, {"m.txt": "m\n"}, "the base moves on")
        self.git(clone, "push", "-q", "origin", "base:main")
        self.git(clone, "fetch", "-q", "origin")
        self.git(clone, "switch", "-q", "feature")
        self.git(clone, "merge", "-q", "--no-edit", "origin/main")
        merge = self.sha(clone, "HEAD")
        self.assertEqual(self.sh(CHECKS_BASE_SHA, {"ベース": "main"}, cwd=clone).stdout, moved + "\n")
        self.assertEqual(self.sh(CHECKS_PARENT_SHA, {"head の sha": merge}, cwd=clone).stdout, first + "\n", "a merge's first parent: the PR's side")


if __name__ == "__main__":
    unittest.main()
