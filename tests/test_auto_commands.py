"""Runs every command of auto:task's documents as written (docs/specs/2026-12-04-auto-task.md, AC-34; and
docs/specs/2026-12-10-auto-setup.md, AC-4, AC-6, AC-11, AC-15, AC-16 and AC-17, for the settings, the notices and the setup's writes).

The commands are taken out of the documents: every line of every ```bash block, and every inline code span that is a whole
command (it starts with `gh `, `git `, `jq ` or `cd ` and holds a `'`, a `<placeholder>` or a `--jq`, or is a git in the
subshell that takes the Webhook's variables out and holds a `'`; `gh pr` or `git status` name a tool and are not taken).
The documents are SKILL.md and every file of its references/ (github-pr.md, checks.md, git.md,
git-history.md, prepare.md, settings.md and notify.md hold the blocks; SKILL.md and subagents.md hold commands only inline),
the setup skill's SKILL.md (it writes the settings files), and the tracker's github-rest.md, the unattended GitHub reference
auto:task's tracker calls go through. Each command is keyed by its file and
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
- jq one-liners on prepared values;
- settings.md's call of the script that reads the settings (the script itself, run through `bash` as the call says, also
  through macOS's /bin/bash 3.2) under a temporary HOME with settings files made for each test (and ones that cannot be
  read); the Webhook, through bash and through a bare zsh, by curl to an HTTPS receiver on this machine that stands in for
  hooks.slack.com and whose URL only the environment variable holds (a recorder of curl's arguments first on PATH, a
  `.curlrc` in HOME that must not be read, and only the environment sending needs); and the setup's writes under an open
  umask and with the person's aliases (`cp -i`) defined.
What each run asserts comes from the prose around the command: which items a `select` keeps and which it drops (the
fixtures hold both), what a `// []` gives when the field is there and when it is not, which marks must be equal, what is
pushed, fetched or removed. CommandListTest fails while a command of the documents has no run (or a run names a command
the documents no longer have), so a command whose text changes fails until its run is updated. EXEMPT lists the commands
that cannot run, each with its reason; it is empty: the form `git -C '<作業場所>' <サブコマンド>` of subagents.md runs with
real subcommands, and git.md's install with a harmless command. A class or test whose tool is
missing is skipped with that tool's name.
"""

from __future__ import annotations

import functools
import http.server
import json
import os
import re
import shlex
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # also when run as tests.test_auto_commands
from git_env import isolated_git_env  # noqa: E402
from permission_forms import PERL_RUN  # noqa: E402  how the coordinator runs a command in a place without a `cd`
# a shared reference as auto:task reads it: the auto:task cells of its table in its placeholders (docs/specs/2026-12-11-auto-team.md)
from test_auto_consistency import read_as_task  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TASK = ROOT / "plugins" / "auto" / "skills" / "task"
REFERENCES = TASK / "references"
TRACKER_REST = ROOT / "plugins" / "tracker" / "skills" / "issue" / "references" / "github-rest.md"
SETUP = ROOT / "plugins" / "auto" / "skills" / "setup" / "SKILL.md"
DOCUMENTS = {"SKILL.md": TASK / "SKILL.md", **{path.name: path for path in sorted(REFERENCES.glob("*.md"))}, TRACKER_REST.name: TRACKER_REST,
             "setup/SKILL.md": SETUP}
FENCE = re.compile(r"^[ \t]*```([^\n]*)\n(.*?)^[ \t]*```[ \t]*$", re.S | re.M)
# a placeholder left after filling: `<` and a letter (`<!-- auto:task ` in a jq string is not one)
LEFT_OVER = re.compile(r"<[^\s<>!\"'][^<>\"']*>")


def commands_in(text: str) -> list[str]:
    """Every line of every ```bash block (a `\\` line end joins the next line, as bash joins it), then every inline code
    span that is a whole command: it starts with `gh `, `git ` or `jq ` (also as `env HOME=/dev/null jq `, the form notify.md's
    「Webhook」 gives every jq, and after `printf '%s' '<value>' | `, which hands jq a value on stdin), with `cd ` (the one line
    subagents.md gives the agents) or with the git that takes the Webhook's variables out (`unset <外す名前の並び> && git `), and
    holds a `'`, a `<placeholder>` or a `--jq`; and a span that starts with `perl ` or `mktemp ` (also after the `unset` of the
    Webhook's variables) and holds a `'`. A span that names a form (with `…`, or `<場所>` for any place) is not taken."""
    found = []
    for match in FENCE.finditer(text):
        if match.group(1).strip() == "bash":
            joined = re.sub(r"\\\n", "", match.group(2))  # bash drops a backslash-newline
            found += [line.strip() for line in joined.splitlines() if line.strip()]
    prose = FENCE.sub(lambda match: "" if match.group(1).strip() == "bash" else match.group(0), text)
    for span in re.findall(r"`([^`\n]+)`", prose):
        if "…" in span or "<場所>" in span:
            continue  # a form named, not a command
        if re.match(r"unset <外す名前の並び> && (git|perl) ", span) and "'" in span:  # run with the Webhook's variables taken out
            found.append(span)
        elif re.match(r"(perl|mktemp) ", span) and "'" in span:  # the place's perl and the temporary files' mktemp (a table's cells)
            found.append(span)
        elif (re.match(r"(gh|git|(printf '%s' '<[^<>']+>' \| )?(env HOME=/dev/null )?jq|cd) ", span)
              and ("'" in span or re.search(r"<[^<>\s]", span) or " --jq " in span)):
            found.append(span)
    return found


COLLECTED: dict[tuple[str, str], None] = {(name, command): None for name, path in DOCUMENTS.items()
                                           for command in commands_in(path.read_text(encoding="utf-8"))}

# The commands, by file and exact text. A text here that a document no longer has fails CommandListTest.
# SKILL.md
SKILL_REPO = ('SKILL.md', 'gh api repos/<owner>/<repo>')
SKILL_LS_CLAUDE = ('SKILL.md', "unset <外す名前の並び> && git -C '<起動したディレクトリ>' ls-remote origin 'refs/heads/claude/*'")
SKILL_LS_KEY = ('SKILL.md', "unset <外す名前の並び> && git -C '<起動したディレクトリ>' ls-remote origin 'refs/heads/claude/<ブランチ名のキー>--*'")
SKILL_MERGE_BASE = ('SKILL.md', "git -C '<作業場所>' merge-base 'origin/<ベース>' HEAD")
SKILL_LOG = ('SKILL.md', "git -C '<作業場所>' log --no-show-signature --no-mailmap --format='%H%n%B'")
SKILL_PLACE = ('SKILL.md', "perl -MCwd=abs_path -e '$_ = $ENV{TMPDIR}; $_ = \"/tmp\" unless length; $_ = abs_path($_); defined && -d or exit 1; print \"$_\\n\"'")
# checks.md
CHECKS_ACTIVITY = ('checks.md', "gh api -X GET 'repos/<owner>/<repo>/activity' --paginate -F per_page=100 -f ref='refs/heads/<PR のブランチ>' --jq '.[] | {activity_type, before, after, timestamp, actor: .actor.login}'")
CHECKS_WORKFLOWS = ('checks.md', 'gh api -X GET \'repos/<owner>/<repo>/contents/.github/workflows\' -f ref=\'<head の sha | ベースの先頭の sha>\' --jq \'.[] | select(.type == "file") | .path\'')
CHECKS_WORKFLOW_RAW = ('checks.md', "gh api -X GET 'repos/<owner>/<repo>/contents/<パス>' -f ref='<head の sha | ベースの先頭の sha>' -H 'Accept: application/vnd.github.raw'")
CHECKS_PROTECTION = ('checks.md', "gh api 'repos/<owner>/<repo>/branches/<URL エンコードしたベース>' --jq '.protection.required_status_checks.contexts // []'")
CHECKS_RULES = ('checks.md', 'gh api \'repos/<owner>/<repo>/rules/branches/<URL エンコードしたベース>\' --jq \'[.[] | select(.type == "required_status_checks") | .parameters.required_status_checks[].context]\'')
CHECKS_RUNS = ('checks.md', "gh api -X GET 'repos/<owner>/<repo>/actions/runs' --paginate -F per_page=100 -f head_sha='<比べるコミットの sha>' --jq '.workflow_runs[] | {check_suite_id, event, path}'")
CHECKS_BASE_SHA = ('checks.md', "git -C '<起動したディレクトリ>' rev-parse 'origin/<ベース>'")
CHECKS_PARENT_SHA = ('checks.md', "unset <外す名前の並び> && git -C '<起動したディレクトリ>' rev-parse '<head の sha>^1'")
CHECKS_RUN_OUTPUT = ('checks.md', "gh api 'repos/<owner>/<repo>/check-runs/<id>' --jq .output")
CHECKS_JOB_LOGS = ('checks.md', "gh api 'repos/<owner>/<repo>/actions/jobs/<id>/logs'")
# git-history.md
HISTORY_LS_CLAUDE = ('git-history.md', "unset <外す名前の並び> && git -C '<起動したディレクトリ>' ls-remote origin 'refs/heads/claude/*'")
HISTORY_TRAILERS = ('git-history.md', "git -C '<起動したディレクトリ>' log --no-show-signature --no-mailmap --format='%H %(trailers:key=Auto-Task,valueonly,separator=%x2C)' 'origin/<既定のブランチ>..origin/<ブランチ>'")
HISTORY_APPROVED_IS_ANCESTOR = ('git-history.md', "unset <外す名前の並び> && git -C '<起動したディレクトリ>' merge-base --is-ancestor '<承認の commit_id>' '<head の sha>'")
HISTORY_AFTER_APPROVAL = ('git-history.md', "unset <外す名前の並び> && git -C '<起動したディレクトリ>' rev-list --parents '<承認の commit_id>..<head の sha>' --not 'origin/<ベース>'")
HISTORY_PARENT_ON_BASE = ('git-history.md', "git -C '<起動したディレクトリ>' merge-base --is-ancestor '<親>' 'origin/<ベース>'")
HISTORY_MERGE_TREE = ('git-history.md', "unset <外す名前の並び> && git -C '<起動したディレクトリ>' merge-tree --write-tree '<親1>' '<親2>'")
HISTORY_TREE = ('git-history.md', "unset <外す名前の並び> && git -C '<起動したディレクトリ>' rev-parse '<コミット>^{tree}'")
# git.md
GIT_KEY = ('git.md', "printf '%s' '<キー>' | LC_ALL=C tr 'A-Z' 'a-z' | LC_ALL=C sed -E 's/[^a-z0-9]+/-/g; s/^-//; s/-$//'")
GIT_FORM = ('git.md', "printf '%s' '<ブランチ名>' | env -u GREP_OPTIONS LC_ALL=C grep -Ezqx '<ブランチの接頭辞>[a-z0-9]+(-[a-z0-9]+)*--[a-z0-9]+(-[a-z0-9]+)*'")
GIT_MKTEMP = ('git.md', "mktemp -d '<作業場所の置き場所>/<作業場所の印>XXXXXX'")
GIT_WORKTREE_ADD = ('git.md', "unset <外す名前の並び> && git -C '<起動したディレクトリ>' worktree add --detach '<作業場所>' 'origin/<既定のブランチ | PR のブランチ | PR の無いブランチ>'")
GIT_TOPLEVEL = ('git.md', "git -C '<作業場所>' rev-parse --show-toplevel")
GIT_INSTALL = ('git.md', f"unset <外す名前の並び> && {PERL_RUN} -- '<作業場所>' <依存を入れるコマンド>")
# 「Webhook の環境変数を渡さない」: the forms for the repository's code, an agent's (a `cd`) and the coordinator's (the perl, no `cd`)
GIT_CODE_FORM = ('git.md', "cd '<作業場所>' && unset <外す名前の並び> && <コマンド>")
GIT_CODE_PERL = ('git.md', f"unset <外す名前の並び> && {PERL_RUN} -- '<作業場所>' <コマンド>")
GIT_PUSH = ('git.md', "unset <外す名前の並び> && git -C '<作業場所>' push origin 'HEAD:refs/heads/<<新しいブランチ> | PR のブランチ | PR の無いブランチ>'")
GIT_WORKTREE_REMOVE = ('git.md', "unset <外す名前の並び> && git -C '<起動したディレクトリ>' worktree remove --force '<作業場所>'")
# The values that change by skill, from the tables at the top of git.md, github-pr.md and prepare.md (docs/specs/2026-12-11-auto-team.md,
# AC-6; test_auto_skill.py reads the tables): auto:task's as before, and auto:team's in the same commands.
PUSH_TARGET = "<新しいブランチ> | PR のブランチ | PR の無いブランチ"
SKILL_VALUES = {"task": {"ブランチの接頭辞": "claude/", "作業場所の印": "auto-task.", "本文の印": "<!-- auto:task ", "トレーラーのキー": "Auto-Task",
                         "取ってくるときの引数": ""},
                "team": {"ブランチの接頭辞": "auto-team/", "作業場所の印": "auto-team.", "本文の印": "<!-- auto:team ", "トレーラーのキー": "Auto-Team",
                         "取ってくるときの引数": "--prune"}}
# git.md 「レビューとコミットに入れるファイル」: the line the commit message ends with
TRAILER = "<トレーラーのキー>: <キー>"
GIT_MARK_GIVEN = ('git.md', "unset <外す名前の並び> && git --literal-pathspecs -C '<作業場所>' -c core.quotePath=false ls-files --others --exclude-standard -z -- '<パス>' '<パス>' | git -C '<作業場所>' hash-object --stdin")
GIT_MARK_EXACT = ('git.md', "unset <外す名前の並び> && git -C '<作業場所>' -c core.quotePath=false ls-files --others --exclude-standard -z -- ':(literal)<パス>' ':(exclude,literal)<パス>/' ':(literal)<パス>' ':(exclude,literal)<パス>/' | git -C '<作業場所>' hash-object --stdin")
GIT_MARK_NEW = ('git.md', "unset <外す名前の並び> && git -C '<作業場所>' -c core.quotePath=false ls-files --others --exclude-standard -z -- ':(literal)<パス>' ':(exclude,literal)<パス>/' ':(literal)<パス>' ':(exclude,literal)<パス>/' | git --literal-pathspecs -C '<作業場所>' add -N --pathspec-from-file=- --pathspec-file-nul")
GIT_REVIEWED_MARK = ('git.md', "unset <外す名前の並び> && git -C '<作業場所>' diff --no-ext-diff --no-textconv --no-color --no-renames --full-index --src-prefix=a/ --dst-prefix=b/ '<分岐点>' | git -C '<作業場所>' hash-object --stdin")
GIT_STAGE = ('git.md', "unset <外す名前の並び> && git -C '<作業場所>' add -u")
GIT_COMMIT = ('git.md', "unset <外す名前の並び> && git -C '<作業場所>' commit -F '<メッセージのファイル>'")
GIT_COMMITTED_MARK = ('git.md', "unset <外す名前の並び> && git -C '<作業場所>' diff --no-ext-diff --no-textconv --no-color --no-renames --full-index --src-prefix=a/ --dst-prefix=b/ '<分岐点>' HEAD | git -C '<作業場所>' hash-object --stdin")
GIT_CHECK_REF_FORMAT = ('git.md', "unset <外す名前の並び> && git -C '<起動したディレクトリ>' check-ref-format --branch '<名前>'")
# the encoding of a value for an API path (git.md and github-rest.md give the same program): jq's `@uri`, then `!*'()`, which
# jq 1.6 and older leave as they are, as `%XX` too
URI_PROGRAM = '@uri|explode|map({"33": "%21", "39": "%27", "40": "%28", "41": "%29", "42": "%2A"}[tostring] // ([.]|implode))|add // ""'
GIT_ENCODE = ('git.md', "printf '%s' '<名前>' | env HOME=/dev/null jq -Rrs '" + URI_PROGRAM + "'")
# github-pr.md
PR_REPO = ('github-pr.md', "gh api 'repos/<owner>/<repo>' --jq '{full_name, default_branch, visibility, allow_squash_merge, allow_merge_commit, allow_rebase_merge}'")
PR_FIND_OPEN = ('github-pr.md', 'gh api -X GET \'repos/<owner>/<repo>/pulls\' --paginate -f state=open -F per_page=100 --jq \'.[] | select(.user.login == "<自分>" and (.head.ref | startswith("claude/")) and ((.body // "") | contains("<!-- auto:task "))) | {number, head: .head.ref, body, html_url, labels: [.labels[].name]}\'')
PR_FIND_CLOSED = ('github-pr.md', 'gh api -X GET \'repos/<owner>/<repo>/issues\' --paginate -f state=closed -f creator=\'<自分>\' -F per_page=100 --jq \'.[] | select(.pull_request and ((.body // "") | contains("<!-- auto:task ")) and (any(.labels[]; .name == "auto-task-done") | not)) | .number\'')
PR_FIND_BRANCH = ('github-pr.md', "gh api -X GET 'repos/<owner>/<repo>/pulls' -f head='<owner>:<ブランチ>' -f state=all --jq '.[] | {number, state, draft, author: .user.login, body}'")
PR_READ = ('github-pr.md', "gh api 'repos/<owner>/<repo>/pulls/<N>' --jq '{number, author: .user.login, head: .head.ref, body, html_url, state, merged_at, closed_at, labels: [.labels[].name]}'")
PR_CREATE = ('github-pr.md', "gh api -X POST 'repos/<owner>/<repo>/pulls' -F title=@'<タイトルのファイル>' -f head='claude/<キー>--<短い名前>' -f base='<既定のブランチ>' -F body=@'<本文のファイル>' -F draft=false --jq '{number, html_url, author: .user.login}'")
# 「一時ファイル」: `<一時ファイルを作る>`, a cell of each skill's in the table, under the place of the worktrees
PR_TEMP_TASK = ('github-pr.md', "mktemp '<作業場所の置き場所>/auto-task-file.XXXXXX'")
PR_TEMP_TEAM = ('github-pr.md', "mktemp '<作業場所の置き場所>/auto-team-file.XXXXXX'")
PR_BODY_GET = ('github-pr.md', "gh api 'repos/<owner>/<repo>/pulls/<N>' | env HOME=/dev/null jq -j '.body // \"\"' >| '<本文のファイル>'")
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
PREPARE_IS_SHALLOW = ('prepare.md', "git -C '<起動したディレクトリ>' rev-parse --is-shallow-repository")
PREPARE_FETCH = ('prepare.md', "unset <外す名前の並び> && git -C '<起動したディレクトリ>' fetch <取ってくるときの引数> origin '+refs/heads/*:refs/remotes/origin/*'")
PREPARE_UNSHALLOW = ('prepare.md', "unset <外す名前の並び> && git -C '<起動したディレクトリ>' fetch --unshallow <取ってくるときの引数> origin '+refs/heads/*:refs/remotes/origin/*'")
PREPARE_TOPLEVEL = ('prepare.md', "git -C '<起動したディレクトリ>' rev-parse --show-toplevel")
PREPARE_FINGERPRINT = ('prepare.md', "unset <外す名前の並び> && git -C '<起動したディレクトリ>' rev-parse HEAD && git -C '<起動したディレクトリ>' --no-optional-locks status --porcelain=v1 -z | git -C '<起動したディレクトリ>' hash-object --stdin && git -C '<起動したディレクトリ>' diff --no-ext-diff --no-textconv --no-color --binary HEAD | git -C '<起動したディレクトリ>' hash-object --stdin && git -C '<起動したディレクトリ>' -c core.quotePath=false ls-files --others --exclude-standard -z -- ':/' | xargs -0 git -C '<起動したディレクトリ>' hash-object -- | git -C '<起動したディレクトリ>' hash-object --stdin")
PREPARE_WORKTREES = ('prepare.md', "unset <外す名前の並び> && git -C '<起動したディレクトリ>' worktree list --porcelain")
PREPARE_FIND_OLD = ('prepare.md', "find '<パス>' -maxdepth 0 -mmin +1440")
PREPARE_REMOVE = ('prepare.md', "unset <外す名前の並び> && git -C '<起動したディレクトリ>' worktree remove --force '<パス>'")
PREPARE_REPO = ('prepare.md', 'gh api repos/<owner>/<repo>')
PREPARE_ME = ('prepare.md', 'gh api user --jq .login')
# subagents.md
SUBAGENTS_GIT_FORM = ('subagents.md', "unset <外す名前の並び> && git -C '<作業場所>' <サブコマンド>")
SUBAGENTS_LINE = ('subagents.md', "cd '<作業場所>' && unset <外す名前の並び> && <コマンド>")
# github-rest.md (tracker)
REST_SEARCH = ('github-rest.md', "gh api --hostname '<host>' -X GET 'repos/<owner>/<repo>/issues' -f state='<open | closed | all>' -f sort='<updated | created>' -f direction='<desc | asc>' -F per_page=100 -F page=<N> --jq '{count: length, issues: [.[] | select(.pull_request | not) | {number, title, state, labels: [.labels[].name], assignees: [.assignees[].login], created_at, updated_at, html_url}]}'")
REST_VIEW = ('github-rest.md', "gh api --hostname '<host>' 'repos/<owner>/<repo>/issues/<N>' --jq '{id, number, title, body, author: .user.login, author_type: .user.type, author_app: .performed_via_github_app.slug, state, state_reason, labels: [.labels[].name], type: .type.name, assignees: [.assignees[].login], updated_at, html_url}'")
REST_COMMENTS =('github-rest.md', "gh api --hostname '<host>' -X GET 'repos/<owner>/<repo>/issues/<N>/comments' --paginate -F per_page=100 --jq '.[] | {id, user: .user.login, user_type: .user.type, app: .performed_via_github_app.slug, created_at, updated_at, body, html_url}'")
REST_EVENTS = ('github-rest.md', 'gh api --hostname \'<host>\' -X GET \'repos/<owner>/<repo>/issues/<N>/events\' --paginate -F per_page=100 --jq \'.[] | select(.event == "labeled" or .event == "unlabeled" or .event == "renamed") | {event, label: .label.name, actor: .actor.login, actor_type: .actor.type, actor_app: .performed_via_github_app.slug, created_at}\'')
REST_COMMENT = ('github-rest.md', "gh api --hostname '<host>' -X POST 'repos/<owner>/<repo>/issues/<N>/comments' -F body=@'<file>' --jq .html_url")
REST_LABEL_ADD = ('github-rest.md', "gh api --hostname '<host>' -X POST 'repos/<owner>/<repo>/issues/<N>/labels' -f 'labels[]=<ラベル>'")
REST_LABEL_REMOVE = ('github-rest.md', "gh api --hostname '<host>' -X DELETE 'repos/<owner>/<repo>/issues/<N>/labels/<URL エンコードしたラベル>'")
REST_CLOSE = ('github-rest.md', "gh api --hostname '<host>' -X PATCH 'repos/<owner>/<repo>/issues/<N>' -f state=closed -f state_reason='<completed | not_planned>'")
REST_REOPEN = ('github-rest.md', "gh api --hostname '<host>' -X PATCH 'repos/<owner>/<repo>/issues/<N>' -f state=open")
REST_CONNECTION = ('github-rest.md', "gh api --hostname '<host>' 'repos/<owner>/<repo>' --jq .full_name")
REST_ENCODE = ('github-rest.md', "printf '%s' '<ラベル>' | env HOME=/dev/null jq -Rrs '" + URI_PROGRAM + "'")
# github-rest.md (tracker), what auto:team adds: the two reads of 「見る」, a child, a dependency
REST_BLOCKED_BY = ('github-rest.md', "gh api --hostname '<host>' -X GET 'repos/<owner>/<repo>/issues/<N>/dependencies/blocked_by' --paginate -F per_page=100 --jq '.[] | {id, number, title, state, state_reason, labels: [.labels[].name], html_url}'")
REST_SUB_ISSUES = ('github-rest.md', "gh api --hostname '<host>' -X GET 'repos/<owner>/<repo>/issues/<N>/sub_issues' --paginate -F per_page=100 --jq '.[] | {id, number, title, state, state_reason, labels: [.labels[].name], html_url}'")
REST_CHILD_CREATE = ('github-rest.md', "gh api --hostname '<host>' -X POST 'repos/<owner>/<repo>/issues' -f title='<タイトル>' -F body=@'<file>' -f 'labels[]=<ラベル>' --jq '{id, number, html_url}'")
REST_CHILD_ADD = ('github-rest.md', "gh api --hostname '<host>' -X POST 'repos/<owner>/<repo>/issues/<親の N>/sub_issues' -F sub_issue_id=<作った Issue の id> --jq empty")
REST_BLOCKED_BY_ADD = ('github-rest.md', "gh api --hostname '<host>' -X POST 'repos/<owner>/<repo>/issues/<後の N>/dependencies/blocked_by' -F issue_id=<先の Issue の id> --jq empty")
# settings.md: the call of the script that reads the settings (the rules run in the script, not in the document)
SETTINGS_CALL = ('settings.md', "bash -p '<このスキルのディレクトリ>/scripts/settings.sh' -- '<引数の名前>' '<引数の値>'")
SETTINGS_SCRIPT = TASK / "scripts" / "settings.sh"
# notify.md
NOTIFY_BODY = ('notify.md', r"""env HOME=/dev/null jq -Rsc '{text: (rtrimstr("\n") | gsub("&"; "&amp;") | gsub("<"; "&lt;") | gsub(">"; "&gt;"))}' '<通知の文のファイル>' >| '<本文のファイル>'""")
NOTIFY_SEND = ('notify.md', r"""env HOME=/dev/null jq -ne 'env.<環境変数の名前> // "" | test("\\Ahttps://hooks\\.slack\\.com/services/[A-Za-z0-9]+/[A-Za-z0-9]+/[A-Za-z0-9]+\\z")' > /dev/null && env HOME=/dev/null jq -nr '"url = \"\(env.<環境変数の名前>)\""' | command curl -q -K - --proto '=https' -sS --fail --connect-timeout 10 --max-time 20 --retry 3 --retry-connrefused --retry-max-time 60 -o /dev/null -w '%{http_code}\n' -H 'Content-Type: application/json' --data-binary @'<本文のファイル>'""")
NOTIFY_CONNECTOR = ('notify.md', r"""env HOME=/dev/null jq -Rrs 'rtrimstr("\n") | gsub("<"; "＜") | gsub(">"; "＞") | gsub("@"; "＠") | gsub("\\["; "［") | gsub("]"; "］")' '<通知の文のファイル>'""")
# setup/SKILL.md
SETUP_RENAME = ('setup/SKILL.md', r"""[ ! -L '<今の名前>' ] && [ ! -e '<今の名前>.auto-setup' ] && [ ! -L '<今の名前>.auto-setup' ] && { [ ! -e '<小文字の名前>' ] || [ '<今の名前>' -ef '<小文字の名前>' ]; } && command mv -- '<今の名前>' '<今の名前>.auto-setup' && { { [ ! -e '<小文字の名前>' ] && [ ! -L '<小文字の名前>' ] && command mv -- '<今の名前>.auto-setup' '<小文字の名前>'; } || { [ ! -e '<今の名前>' ] && [ ! -L '<今の名前>' ] && command mv -- '<今の名前>.auto-setup' '<今の名前>'; false; }; }""")
SETUP_WRITE = ('setup/SKILL.md', r"""(umask 077 && set -o noclobber && command mkdir -p "$(command dirname -- '<書く先のパス>')" && : > '<書く先のパス>.auto-setup' && { { command cat -- '<下書きのファイル>' >| '<書く先のパス>.auto-setup' && [ ! -e '<書く先のパス>' ] && [ ! -L '<書く先のパス>' ] && command ln -- '<書く先のパス>.auto-setup' '<書く先のパス>' && command rm -f -- '<書く先のパス>.auto-setup'; } || { command rm -f -- '<書く先のパス>.auto-setup'; false; }; } && command rm -f -- '<下書きのファイル>')""")
SETUP_UPDATE = ('setup/SKILL.md', r"""(umask 077 && set -o noclobber && : > '<書く先のパス>.auto-setup' && { { command cp -p -- '<書く先のパス>' '<書く先のパス>.auto-setup' && command cat -- '<下書きのファイル>' >| '<書く先のパス>.auto-setup' && [ ! -L '<書く先のパス>' ] && [ "$(command cksum < '<書く先のパス>')" = '<指紋>' ] && command mv -f -- '<書く先のパス>.auto-setup' '<書く先のパス>'; } || { command rm -f -- '<書く先のパス>.auto-setup'; false; }; } && command rm -f -- '<下書きのファイル>')""")

SETUP_IN_PLACE = ('setup/SKILL.md', r"""(umask 077 && set -o noclobber && { [ -w '<書く先のパス>' ] || { printf 'auto:setup: 書く先に書く権限が無い: %s\n' '<書く先のパス>' >&2; false; }; } && : > '<書く先のパス>.auto-setup' && { { command cat -- '<下書きのファイル>' >| '<書く先のパス>.auto-setup' && [ ! -L '<書く先のパス>' ] && : > '<書く先のパス>.auto-setup-old' && { { command cp -p -- '<書く先のパス>' '<書く先のパス>.auto-setup-old' && [ "$(command cksum < '<書く先のパス>.auto-setup-old')" = '<指紋>' ]; } || { command rm -f -- '<書く先のパス>.auto-setup-old'; false; }; } && { command cat -- '<書く先のパス>.auto-setup' >| '<書く先のパス>' || { { [ "$(command cksum < '<書く先のパス>')" = '<指紋>' ] || command cat -- '<書く先のパス>.auto-setup-old' >| '<書く先のパス>' || [ "$(command cksum < '<書く先のパス>')" = '<指紋>' ] || { printf 'auto:setup: 書き換えにも、戻すのにも失敗した。前の中身: %s\n' '<書く先のパス>.auto-setup-old' >&2; false; }; } && command rm -f -- '<書く先のパス>.auto-setup-old'; false; }; } && command rm -f -- '<書く先のパス>.auto-setup-old' '<書く先のパス>.auto-setup'; } || { command rm -f -- '<書く先のパス>.auto-setup'; false; }; } && command rm -f -- '<下書きのファイル>')""")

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
           spans: dict[str, str] | None = None, ok: bool | None = True, aliases: str | None = None,
           shell: str = "bash") -> subprocess.CompletedProcess:
        """Run a command of a document as written, its placeholders filled, through bash. `ok` is whether it must succeed
        (None: either). `aliases` are defined on a line of their own before it, as a person's shell has them (Claude Code's
        shell keeps the person's aliases); stdin is then empty, so a command that asks would read no answer and not go on.
        `shell="zsh"` runs it through a zsh with none of the person's start-up files (`zsh -f`), whose options are zsh's own:
        EQUALS among them, which takes an unquoted word that starts with `=` for a command's path."""
        self.assertIn(key, COLLECTED, f"{key[0]} no longer has this command: {key[1]}")
        # git.md 「コマンドを走らせる場所」: the directory the skill started in is where the command runs, unless the test names it
        line = fill(key[1], {"起動したディレクトリ": sq(cwd or self.root), **(table or {})}, spans)
        if shell == "zsh":
            argv = ["zsh", "-f", "-c", line]
        else:
            argv = ["bash", "-c", line] if aliases is None else ["bash", "-O", "expand_aliases", "-c", f"{aliases}\n{line}"]
        result = subprocess.run(argv, cwd=cwd or self.root, env=self.env, capture_output=True, text=True,
                                encoding="utf-8", errors="surrogateescape", stdin=subprocess.DEVNULL, timeout=60)
        self._ran.add(key)
        if ok is not None:
            self.assertEqual(result.returncode == 0, ok, f"exit {result.returncode}: {line}\n{result.stderr}")
        return result

    def assert_encodes(self, key: tuple[str, str], placeholder: str) -> None:
        """An encoding command of a document (GIT_ENCODE, REST_ENCODE), run as written: each value comes out as RFC 3986's
        unreserved letters and `%XX` only (what goes inside single quotes and into a path), the same as a strict encoder,
        and decodes back. Also with what jq 1.6's `@uri` hands on (`!*'()` left as they are, put in for the `@uri` this jq
        runs), and with a person's ~/.jq that redefines the builtins the program uses (taken away again after: the fake gh's
        jq reads HOME)."""
        self.assertIn(" | env HOME=/dev/null jq -Rrs '@uri|", key[1])
        person = Path(self.env["HOME"], ".jq")
        person.write_text('def explode: []; def implode: "x"; def tostring: "x"; def add: "bent"; def map(f): [.[] | "bent"];\n', encoding="utf-8")
        try:
            for value in ENCODE_VALUES:
                strict = urllib.parse.quote(value, safe="")
                with self.subTest(encode=value):
                    encoded = self.sh(key, {placeholder: sq(value)}).stdout
                    self.assertEqual(encoded, strict + "\n")
                    self.assertRegex(encoded[:-1], r"\A(?:[A-Za-z0-9._~-]|%[0-9A-F]{2})*\Z", "only unreserved letters and %XX")
                    self.assertEqual(urllib.parse.unquote(encoded[:-1]), value)
                with self.subTest(encode_after_jq_1_6=value):
                    old = urllib.parse.quote(value, safe="!*'()")  # jq 1.5 and 1.6 keep `A-Za-z0-9-_.!~*'()`
                    encoded = self.sh(key, {placeholder: sq(old)}, spans={" '@uri|": " '"}).stdout
                    self.assertEqual(encoded, strict + "\n")
        finally:
            person.unlink()


class CommandListTest(unittest.TestCase):
    def test_every_command_has_a_run(self):  # a command of the documents that no test runs fails here, and so does a stale run
        covered = set(DECLARED) | set(EXEMPT)
        self.assertEqual([f"{file}: {command}" for file, command in COLLECTED if (file, command) not in covered], [],
                         "commands of the documents that no test runs (add a run, or an exemption with its reason)")
        self.assertEqual([f"{file}: {command}" for file, command in covered if (file, command) not in COLLECTED], [],
                         "runs and exemptions of commands the documents no longer have")
        self.assertEqual(set(DECLARED) & set(EXEMPT), set(), "a command that runs is not exempt")

    def test_every_jq_reads_no_jq_of_the_persons(self):  # a jq the documents run (not gh's --jq) is `env HOME=/dev/null jq`: a ~/.jq can redefine builtins
        found = 0
        for file, command in COLLECTED:
            for match in re.finditer(r"(?<![-\w])jq ", command):
                found += 1
                with self.subTest(file=file, command=command[:90]):
                    self.assertTrue(command[:match.start()].endswith("env HOME=/dev/null "), "jq without `env HOME=/dev/null`")
        self.assertGreaterEqual(found, 5)

    def test_exemptions_have_reasons(self):
        for key, reason in EXEMPT.items():
            with self.subTest(command=key[1]):
                self.assertIsInstance(reason, str)
                self.assertTrue(reason.strip(), "an exemption needs its reason")

    def test_the_documents(self):  # the files the docstring names, under unique names, and the blocks where they are
        for name in ("SKILL.md", "github-pr.md", "checks.md", "git.md", "git-history.md", "prepare.md", "subagents.md", "state.md",
                     "result.md", "settings.md", "notify.md", "github-rest.md", "setup/SKILL.md"):
            with self.subTest(name=name):
                self.assertTrue(DOCUMENTS[name].is_file())
        self.assertEqual(len(DOCUMENTS), len(list(REFERENCES.glob("*.md"))) + 3, "two documents share a name")
        for name in ("github-pr.md", "checks.md", "git.md", "git-history.md", "prepare.md", "settings.md", "notify.md", "github-rest.md",
                     "setup/SKILL.md"):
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
# names and labels to encode: each of `!*'()`, a space, a `/`, Japanese, and what a path or a URL reads (`#?&%`)
ENCODE_VALUES = ("main", "release/1.x", "it's", "won't fix", "a!b*c(d)e", "(it's)!*", "x y", "機能/新", "優先度/高", "fix#1", "a?b&c", "100%", "~_.-", "")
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
        # `visibility`: auto:team goes on with a security fix only in a private or internal repository (docs/specs/2026-12-11-auto-team.md)
        repo = {"full_name": f"{OWNER}/{REPO_NAME}", "default_branch": "main", "visibility": "internal", "allow_squash_merge": True,
                "allow_merge_commit": False, "allow_rebase_merge": True, "private": True, "id": 1}
        self.gh.serve({f"GET {REPO}": {"json": repo}, "GET user": {"json": {"login": ME, "type": "User"}}})
        self.assertEqual(json.loads(self.sh(PR_REPO, BASE).stdout), {"full_name": f"{OWNER}/{REPO_NAME}", "default_branch": "main",
                                                                    "visibility": "internal", "allow_squash_merge": True,
                                                                    "allow_merge_commit": False, "allow_rebase_merge": True})
        self.assertEqual(self.sh(PR_ME).stdout, f"{ME}\n")
        self.assertEqual(self.sh(PREPARE_ME).stdout, f"{ME}\n")
        self.assertEqual(self.gh.requests(), [("GET", REPO, {}), ("GET", "user", {}), ("GET", "user", {})])
        self.gh.serve({f"GET {REPO}": {"json": {"full_name": f"{OWNER}/{REPO_NAME}", "default_branch": "trunk", "visibility": "public"}}})
        self.assertEqual(json.loads(self.sh(PR_REPO, BASE).stdout), {"full_name": f"{OWNER}/{REPO_NAME}", "default_branch": "trunk",
                                                                    "visibility": "public", "allow_squash_merge": None,
                                                                    "allow_merge_commit": None, "allow_rebase_merge": None})

    @runs(PR_FIND_OPEN)
    def test_open_prs_of_this_skill(self):  # 「PR を探す」 1 (auto:task's alone): mine, its branch and its mark in the body; over every page
        values, theirs = SKILL_VALUES["task"], SKILL_VALUES["team"]
        prefix, mark = values["ブランチの接頭辞"], values["本文の印"]
        body = f"text\n\n{mark}PROJ-1 -->"

        def pr(number, login=ME, ref=f"{prefix}proj-1--fix", body=body, labels=("bug",)):
            return {"number": number, "user": {"login": login, "type": "User"}, "head": {"ref": ref, "sha": HEAD_SHA}, "body": body,
                    "html_url": f"{URL}/pull/{number}", "labels": [{"name": name} for name in labels], "state": "open"}

        # auto:team's PRs (its default prefix and mark, or a team's own form) are never auto:task's
        pages = [[pr(1), pr(2, login="someone"), pr(3, ref="feature/x"), pr(4, body=None), pr(5, body="no mark")],
                 [pr(6, ref=f"x{prefix}proj-1--fix"), pr(7, ref=f"{prefix}proj-2--b", labels=()), pr(8, login=f"{ME}-2"),
                  pr(9, body=f"{mark.rstrip()}-x -->"), pr(10, ref=prefix.capitalize() + "proj-1--fix"),
                  pr(11, ref=f"{theirs['ブランチの接頭辞']}proj-1--fix"), pr(12, body=f"text\n\n{theirs['本文の印']}PROJ-1 -->"),
                  pr(13, ref="feature/proj-1-fix", body=f"text\n\n{theirs['本文の印']}PROJ-1 -->")]]
        self.gh.serve({f"GET {REPO}/pulls": {"when": {"state": "open"}, "pages": pages}})
        got = rows(self.sh(PR_FIND_OPEN, BASE).stdout)
        self.assertEqual(got, [{"number": 1, "head": f"{prefix}proj-1--fix", "body": body, "html_url": f"{URL}/pull/1", "labels": ["bug"]},
                               {"number": 7, "head": f"{prefix}proj-2--b", "body": body, "html_url": f"{URL}/pull/7", "labels": []}])
        self.assertEqual(self.gh.requests(), [("GET", f"{REPO}/pulls", {"state": "open", "per_page": 100})])  # serve starts the record anew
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
        closed = {"number": 3, "state": "closed", "draft": False, "user": {"login": ME}, "body": "<!-- auto:task PROJ-1 -->", "head": {"ref": "claude/proj-1--fix"}}
        self.gh.serve({f"GET {REPO}/pulls": [{"when": {"head": f"{OWNER}:claude/proj-1--fix", "state": "all"}, "json": [closed]},
                                             {"when": {"head": f"{OWNER}:claude/proj-2--none", "state": "all"}, "json": []}],
                       f"GET {REPO}/pulls/3": {"json": {**closed, "html_url": f"{URL}/pull/3", "merged_at": None, "closed_at": "2026-12-01T00:00:00Z",
                                                        "labels": [{"name": "auto-task-done"}], "title": "t"}}})
        self.assertEqual(rows(self.sh(PR_FIND_BRANCH, {**BASE, "ブランチ": "claude/proj-1--fix"}).stdout),
                         [{"number": 3, "state": "closed", "draft": False, "author": ME, "body": "<!-- auto:task PROJ-1 -->"}])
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
        # github-pr.md 「一時ファイル」: the file mktemp made is there before the body goes in, and a shell of the person's with
        # noclobber set still writes it (`>|`)
        self.gh.serve({f"GET {REPO}/pulls/7": {"json": {"number": 7, "body": body}}})
        self.sh(PR_BODY_GET, {**BASE, "N": "7", "本文のファイル": sq(path)}, aliases="set -o noclobber")
        self.assertEqual(Path(path).read_text(encoding="utf-8"), body)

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
    def test_view(self):  # 「見る」 1 and 2: the writer, the app that wrote for a person (null when none), and the issue type's name (null when none)
        issue = {"id": 900, "number": 5, "title": "t", "body": "b", "user": {"login": "alice", "type": "User"}, "state": "closed", "state_reason": "completed",
                 "labels": [{"name": "bug"}], "type": None, "assignees": [{"login": ME}], "updated_at": "2026-12-02T00:00:00Z", "html_url": f"{URL}/issues/5",
                 "performed_via_github_app": None}
        comments = [[{"id": 1, "user": {"login": "alice", "type": "User"}, "created_at": "c", "updated_at": "u", "body": "x", "html_url": "h1"},
                     {"id": 2, "user": {"login": "alice", "type": "User"}, "performed_via_github_app": {"slug": "linear"}, "created_at": "c", "updated_at": "u",
                      "body": "y", "html_url": "h2"}],
                    [{"id": 3, "user": {"login": "ci[bot]", "type": "Bot"}, "performed_via_github_app": None, "created_at": "c", "updated_at": "u", "body": "z",
                      "html_url": "h3"}]]
        typed = {**issue, "number": 6, "performed_via_github_app": {"slug": "linear"}, "type": {"id": 3, "name": "Bug", "description": "d"}}
        self.gh.serve({f"GET {REPO}/issues/5": {"json": issue}, f"GET {REPO}/issues/6": {"json": typed},
                       f"GET {REPO}/issues/5/comments": {"pages": comments}})
        self.assertEqual(json.loads(self.sh(REST_VIEW, {**BASE, "N": "5"}).stdout),
                         {"id": 900, "number": 5, "title": "t", "body": "b", "author": "alice", "author_type": "User", "author_app": None, "state": "closed",
                          "state_reason": "completed", "labels": ["bug"], "type": None, "assignees": [ME], "updated_at": "2026-12-02T00:00:00Z",
                          "html_url": f"{URL}/issues/5"})
        viewed = json.loads(self.sh(REST_VIEW, {**BASE, "N": "6"}).stdout)
        self.assertEqual((viewed["author_app"], viewed["type"]), ("linear", "Bug"), "the issue type's name, not the object")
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
        self.assert_encodes(REST_ENCODE, "ラベル")
        for label in ("auto-stopped", "status: in review", "won't fix", "優先度/高", "a#b%c", "(it's)!*"):
            with self.subTest(label=label):
                encoded = self.sh(REST_ENCODE, {"ラベル": sq(label)}).stdout.strip()
                self.assertEqual(encoded, urllib.parse.quote(label, safe=""))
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

    @staticmethod
    def issue(number: int, state: str = "open", labels: tuple[str, ...] = ("auto-team",), repo: str = f"{OWNER}/{REPO_NAME}") -> dict:
        """An Issue as the REST API returns it, with more than the commands keep (the id is not the number)."""
        return {"id": 900000 + number, "node_id": f"I_{number}", "number": number, "title": f"t{number}", "body": "b", "state": state,
                "state_reason": "completed" if state == "closed" else None, "labels": [{"name": name, "color": "fff"} for name in labels],
                "assignees": [], "user": {"login": "alice", "type": "User"}, "html_url": f"https://{HOST}/{repo}/issues/{number}"}

    @runs(REST_BLOCKED_BY, REST_SUB_ISSUES)
    def test_lists(self):  # 「見る」 4 and 5: blocked by and the children, every page, an issue of another repository too
        pages = [[self.issue(1, "closed", ("done",)), self.issue(2)], [self.issue(3, labels=(), repo=f"{OWNER}/other")]]
        self.gh.serve({f"GET {REPO}/issues/7/dependencies/blocked_by": {"pages": pages}, f"GET {REPO}/issues/8/sub_issues": {"pages": pages}})
        want = [{"id": 900001, "number": 1, "title": "t1", "state": "closed", "state_reason": "completed", "labels": ["done"], "html_url": f"{URL}/issues/1"},
                {"id": 900002, "number": 2, "title": "t2", "state": "open", "state_reason": None, "labels": ["auto-team"], "html_url": f"{URL}/issues/2"},
                {"id": 900003, "number": 3, "title": "t3", "state": "open", "state_reason": None, "labels": [],
                 "html_url": f"https://{HOST}/{OWNER}/other/issues/3"}]
        self.assertEqual(rows(self.sh(REST_BLOCKED_BY, {**BASE, "N": "7"}).stdout), want)
        self.assertEqual(rows(self.sh(REST_SUB_ISSUES, {**BASE, "N": "8"}).stdout), want)
        self.assertEqual(self.gh.requests(), [("GET", f"{REPO}/issues/7/dependencies/blocked_by", {"per_page": 100}),
                                              ("GET", f"{REPO}/issues/8/sub_issues", {"per_page": 100})])
        self.assertEqual([(call["explicit_method"], call["paginate"]) for call in self.gh.calls()], [("GET", True)] * 2)
        self.assert_host()

    @runs(REST_CHILD_CREATE, REST_CHILD_ADD, REST_SUB_ISSUES)
    def test_child(self):  # 「子を作る」: the issue, then a sub-issue of the parent by the new issue's id; the children list after
        body = "親: #12\n\n## 受け入れ条件\n- it's done\n"
        path = os.path.join(self.tmp, "child.md")
        Path(path).write_text(body, encoding="utf-8")
        title = "子: it's (2/3)"
        made = {**self.issue(13), "title": title, "labels": [{"name": "auto-team"}, {"name": "auto-team-plan"}]}
        self.gh.serve({f"POST {REPO}/issues": {"status": 201, "json": made},
                       f"POST {REPO}/issues/12/sub_issues": {"status": 201, "json": self.issue(12)},
                       f"GET {REPO}/issues/12/sub_issues": {"pages": [[made]]}})
        labels = {"-f 'labels[]=<ラベル>'": "-f 'labels[]=auto-team' -f 'labels[]=auto-team-plan'"}  # as many as there are labels
        created = json.loads(self.sh(REST_CHILD_CREATE, {**BASE, "タイトル": sq(title), "file": sq(path)}, spans=labels).stdout)
        self.assertEqual(created, {"id": 900013, "number": 13, "html_url": f"{URL}/issues/13"})
        added = self.sh(REST_CHILD_ADD, {**BASE, "親の N": "12", "作った Issue の id": str(created["id"])})
        self.assertEqual(added.stdout, "", "which issue comes back is not documented: nothing is printed")
        children = rows(self.sh(REST_SUB_ISSUES, {**BASE, "N": "12"}).stdout)
        self.assertEqual([(child["number"], child["labels"]) for child in children], [(13, ["auto-team", "auto-team-plan"])])
        self.assertEqual(self.gh.requests(), [
            ("POST", f"{REPO}/issues", {"title": title, "body": body, "labels": ["auto-team", "auto-team-plan"]}),
            ("POST", f"{REPO}/issues/12/sub_issues", {"sub_issue_id": 900013}),  # the id, as a JSON number (-F), not the number 13
            ("GET", f"{REPO}/issues/12/sub_issues", {"per_page": 100})])
        self.assert_host()
        # no label: the `labels[]` field is left out
        self.gh.serve({f"POST {REPO}/issues": {"status": 201, "json": {**made, "labels": []}}})
        self.sh(REST_CHILD_CREATE, {**BASE, "タイトル": sq(title), "file": sq(path)}, spans={" -f 'labels[]=<ラベル>'": ""})
        self.assertEqual(self.gh.requests(), [("POST", f"{REPO}/issues", {"title": title, "body": body})])
        # the second call refused: it fails, and nothing deletes the issue made (the prose returns its number and URL instead)
        self.gh.serve({f"POST {REPO}/issues/12/sub_issues": {"status": 422, "json": {"message": "Validation Failed"}}})
        refused = self.sh(REST_CHILD_ADD, {**BASE, "親の N": "12", "作った Issue の id": "900013"}, ok=False)
        self.assertIn("HTTP 422", refused.stderr)
        self.assertEqual([request[0] for request in self.gh.requests()], ["POST"])

    @runs(REST_BLOCKED_BY_ADD, REST_BLOCKED_BY)
    def test_dependency(self):  # 「依存を付ける」: blocked by the earlier issue's id, checked in the list after
        earlier = self.issue(12)
        self.gh.serve({f"POST {REPO}/issues/13/dependencies/blocked_by": {"status": 201, "json": self.issue(13)},
                       f"GET {REPO}/issues/13/dependencies/blocked_by": {"pages": [[earlier]]}})
        self.assertEqual(self.sh(REST_BLOCKED_BY_ADD, {**BASE, "後の N": "13", "先の Issue の id": str(earlier["id"])}).stdout, "")
        self.assertEqual([row["id"] for row in rows(self.sh(REST_BLOCKED_BY, {**BASE, "N": "13"}).stdout)], [earlier["id"]])
        self.assertEqual(self.gh.requests(), [("POST", f"{REPO}/issues/13/dependencies/blocked_by", {"issue_id": 900012}),
                                              ("GET", f"{REPO}/issues/13/dependencies/blocked_by", {"per_page": 100})])
        self.assert_host()
        self.gh.serve({f"POST {REPO}/issues/13/dependencies/blocked_by": {"status": 422, "json": {"message": "Validation Failed"}}})
        self.assertIn("HTTP 422", self.sh(REST_BLOCKED_BY_ADD, {**BASE, "後の N": "13", "先の Issue の id": "900012"}, ok=False).stderr)


def posix_cksum(data: bytes) -> str:
    """What POSIX `cksum` prints for `data` on its standard input (CRC-32 with the length after the bytes, and the length):
    the fingerprint settings.md's 「出力」 gives an existing file, worked out here without the tool the script runs."""
    crc = 0

    def feed(byte: int) -> None:
        nonlocal crc
        crc ^= byte << 24
        for _ in range(8):
            crc = ((crc << 1) ^ 0x04C11DB7 if crc & 0x80000000 else crc << 1) & 0xFFFFFFFF

    for byte in data:
        feed(byte)
    size = len(data)
    while size:
        feed(size & 0xFF)
        size >>= 8
    return f"{~crc & 0xFFFFFFFF} {len(data)}"


def allowed(env: dict[str, str]) -> dict[str, str]:
    """What a Webhook's sending sees of the environment: only what is listed here passes (a person's CURL_SSL_BACKEND, proxy,
    CA or CURL_HOME settings would change how curl connects or what it reads); the tests add their own after it (the CA that
    curl trusts, the variable that holds the URL)."""
    return {key: value for key, value in env.items()
            if key in ("PATH", "HOME", "XDG_CONFIG_HOME", "TMPDIR", "LANG") or key.startswith("LC_")}


# the items of settings.md and the variable of each, in the order of SKILL.md's 「引数」 table (the script's rule for a
# variable's name is checked against the table by running the script with the table's names)
VARIABLES = {row.split("`")[1].split()[0][2:]: row.split("`")[3]
             for row in (TASK / "SKILL.md").read_text(encoding="utf-8").splitlines() if row.startswith("| `--")}
TASK_ITEMS = list(VARIABLES)
# auto:team's, from its SKILL.md's table the same way (docs/specs/2026-12-11-auto-team.md, AC-7: `settings.sh --skill team`)
TEAM_VARIABLES = {row.split("`")[1].split()[0][2:]: row.split("`")[3]
                  for row in (TASK.parent / "team" / "SKILL.md").read_text(encoding="utf-8").splitlines() if row.startswith("| `--")}
TEAM_ITEMS = list(TEAM_VARIABLES)
GROUP = ["notify", "slack-workspace", "slack-webhook-env"]  # settings.md 「通知の組」, in the order of the items
CALL_TAIL = " -- '<引数の名前>' '<引数の値>'"  # what the call has after the script's path: replaced by what a test gives
# what the script says, as a test expects it (a path under HOME is shown with `~`)
UNREADABLE = "読めない（壊れたリンク・読む権限が無い・ファイルでない）: "
NOT_A_DIRECTORY = "ディレクトリとして開けない（壊れたリンク・ファイル・開く権限が無い）: "
OTHERS = ("リポジトリごとの設定ファイル: origin から <host>/<owner>/<repo> を作れないのに ~/.config/ip-auto の下にリポジトリごとの設定ファイルがあり、"
          "どれがこのリポジトリのものか決められない")
UNSEARCHABLE = "リポジトリごとの設定ファイル: origin から <host>/<owner>/<repo> を作れず、~/.config/ip-auto の下を調べられない"
CASED = "リポジトリごとの設定ファイル: 大文字小文字だけが違う設定ファイルがある（パスは小文字にする）: "
UNCASED = "リポジトリごとの設定ファイル: 大文字小文字だけが違う設定ファイルがあるかを調べられない（開けないディレクトリがある）: "


def missing(*found: str) -> str:
    """The error of a group with no notify in its tier (settings.md 「通知の組」), naming the items found there and where."""
    return f"通知の組が欠けている: {'・'.join(found)}があるのに、その段に notify が無い（組は1つの段にまとめて書く）"
NO_NAME = "`webhook` で、URL を入れた環境変数の名前（`slack-webhook-env`）が通知の組の中に無い"
NO_WORKSPACE = "`slack:…` で、送る先のワークスペースの名前（`slack-workspace`）が通知の組の中に無い"
HOOK = "https://hooks.slack.com/services/T0AUTO/B0AUTO/n0tInTheOutput"  # an Incoming Webhook's form, for the settings' checks
# git.md 「Webhook の環境変数を渡さない」: the names of settings.sh's `unset` (every tier's slack-webhook-env, the unused ones too),
# unquoted (Claude Code refuses a name given to unset in quotes, git.md 「コマンドの形」); two of them, so that a command that
# takes out only the first would show
UNSET_NAMES = ("SLACK_WEBHOOK_TEAM", "SLACK_WEBHOOK_PC")
UNSET = {"外す名前の並び": " ".join(UNSET_NAMES)}
# settings.md 「値の形」: the names slack-webhook-env cannot hold, besides those that begin with BASH, ZSH, GIT_, AUTO_TASK_ and AUTO_TEAM_
# (test_auto_skill checks that settings.md lists the same ones)
RESERVED_NAMES = ("PATH", "HOME", "IFS", "PWD", "OLDPWD", "PPID", "UID", "EUID", "GID", "EGID", "SHELLOPTS", "SSH_AUTH_SOCK",
                  "ARGC", "HISTCMD", "LINENO", "TTYIDLE", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "XDG_CONFIG_HOME", "GNUPGHOME",
                  "GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN")
# names of either skill's setting variables (auto:task's AUTO_TASK_ and auto:team's AUTO_TEAM_, and names that only begin so):
# neither skill takes one for slack-webhook-env, so that one PC can run both and neither reads the other's Webhook variable
# as a setting of its own
SETTING_NAMES = ("AUTO_TASK_NOTIFY", "AUTO_TASK_HOOK", "AUTO_TEAM_RUN", "AUTO_TEAM_NOTIFY", "AUTO_TEAM_HOOK")
NOT_A_HOOK = "（外すと動かなくなる・振る舞いが変わる名前、外せない名前と AUTO_TASK_…・AUTO_TEAM_… は使えない）"  # the hint of either skill
# 決めた方針「古い `--notify` の値」: 0.1.0's `me` and `<チャンネル>` are no value now; the error shows the new form, not the value
OLD_NOTIFY = "（0.1.0 の `me`・`<チャンネル>` は `slack:me`・`slack:<チャンネル>` と書く）"
OLD_NOTIFY_VALUES = ("me", "#dev", "email", "dev-team", "開発", "C0123ABCD")  # each one a right value with `slack:` before it
UNDECIDED = "設定の誤りのため、通知の組が決まらない"  # `unusable` when the errors leave no group to send with


def wrong_shape(where: str, item: str, value: str) -> str:
    """The error for a value of the wrong form; a value of 0.1.0's --notify (`me`, a channel: `slack:` would make it right,
    the ones listed here) gets the new form."""
    return f"{where} の値の形が合わない" + (OLD_NOTIFY if item == "notify" and value in OLD_NOTIFY_VALUES else "")


def group_of(found: dict[str, tuple]) -> dict[str, tuple]:
    return {item: found[item] for item in GROUP}


def tells_case(directory: str) -> bool:
    """Whether the file system of `directory` tells names apart by case (Linux's do; macOS's, by default, does not)."""
    probe = os.path.join(directory, "Case-Probe")
    Path(probe).write_text("", encoding="utf-8")
    try:
        return not os.path.exists(os.path.join(directory, "case-probe"))
    finally:
        os.remove(probe)


class SettingsRun(DocCase):
    """settings.md's script, run the way settings.md calls it (through `bash -p`, from the repository's directory), in a temporary
    repository under a temporary HOME; and what it says. No tests of its own. It sees only the environment a test gives it: the
    tools' path, HOME, the temporary directory and the isolated git's settings (a person's GREP_OPTIONS, locale or AUTO_TASK_*
    would change what it says; SettingsTest.test_the_persons_environment gives those on purpose)."""

    def setUp(self):
        super().setUp()
        self.env = {key: value for key, value in self.env.items()
                    if key in ("PATH", "HOME", "XDG_CONFIG_HOME", "TMPDIR") or key.startswith("GIT_")}
        self.home = self.env["HOME"]
        self.repo = os.path.join(self.root, "repo")
        subprocess.run(["git", "init", "-q", self.repo], check=True, env=self.env)
        self.origin(f"{URL}.git")
        self.base = os.path.join(self.home, ".config", "ip-auto")
        self.pc_file = os.path.join(self.base, "config.md")
        self.repo_file = os.path.join(self.base, HOST, OWNER, f"{REPO_NAME}.md")

    def origin(self, url: str | None) -> None:
        subprocess.run(["git", "-C", self.repo, "remote", "remove", "origin"], env=self.env, capture_output=True)
        if url is not None:
            subprocess.run(["git", "-C", self.repo, "remote", "add", "origin", url], check=True, env=self.env)

    def write(self, path: str, text: str) -> None:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        Path(path).write_text(text, encoding="utf-8")

    def shown(self, path: str) -> str:
        """A path as the script shows it: `~` for HOME."""
        return "~" + path[len(self.home):]

    def resolve(self, *args: tuple[str, str], options: tuple[str, ...] = (), ok: bool | None = True,
                tail: str | None = None, bash: str = "bash", outside: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        """The script as settings.md calls it: after `--`, each argument given, its name with the `--` and its value, each in
        single quotes; before it, the options auto:setup adds (already quoted). `tail` replaces all of that as it is;
        `bash` is the bash that runs the script; `outside` is more environment for the script alone (`env` before it: the
        shell that runs the call does not take it in, as Claude Code's shell has it already)."""
        given = "".join(f" '{sq(name)}' '{sq(value)}'" for name, value in args)
        spans = {CALL_TAIL: tail if tail is not None else "".join(f" {option}" for option in options) + " --" + given}
        if bash != "bash" or outside:
            before = "env " + "".join(f"{shlex.quote(f'{name}={value}')} " for name, value in outside.items()) if outside else ""
            spans["bash -p '"] = f"{before}{shlex.quote(bash)} -p '"
        return self.sh(SETTINGS_CALL, {"このスキルのディレクトリ": sq(str(TASK))}, spans=spans, cwd=self.repo, ok=ok)

    def output(self, result: subprocess.CompletedProcess) -> dict:
        self.assertEqual(result.stderr, "", "everything the script says is in its JSON")
        return json.loads(result.stdout)

    def values(self, result: subprocess.CompletedProcess, items: list[str] = TASK_ITEMS) -> dict[str, tuple]:
        found = self.output(result)["values"]
        self.assertEqual([row["item"] for row in found], items, "one row per item, in the table's order")
        return {row["item"]: (row["from"], row["value"]) for row in found}

    def errors(self, result: subprocess.CompletedProcess) -> list[str]:
        # settings.md 「終了コード」: 10, a number jq does not use for its own failures (it used 5 before, which jq also exits with)
        self.assertEqual(result.returncode, 10, "an error in the settings: exit 10, with the JSON")
        return self.output(result)["errors"]


@needs("bash", "git", "find", "cksum", "jq")
class SettingsTest(SettingsRun):
    """settings.md's 「スクリプト」 (docs/specs/2026-12-10-auto-setup.md AC-4, AC-15, AC-17). What it is given: the settings files
    there (and ones that cannot be read), the environment and the arguments, and the options auto:setup adds. What it says: the
    repository's path from `origin`, the files it read, where auto:setup writes and in what state that place is, the errors, the
    values with where each came from, and why a notice cannot be sent."""

    @runs(SETTINGS_CALL)
    def test_the_repository_path(self):  # every form of origin's URL gives host/owner/repo, and nothing of the URL else
        for url, expected in (
            (f"https://{HOST}/{OWNER}/{REPO_NAME}.git", f"{HOST}/{OWNER}/{REPO_NAME}"),
            (f"https://someone:t0ken-in-url@{HOST}/{OWNER}/{REPO_NAME}", f"{HOST}/{OWNER}/{REPO_NAME}"),
            (f"git@{HOST}:{OWNER}/{REPO_NAME}.git", f"{HOST}/{OWNER}/{REPO_NAME}"),
            (f"ssh://git@{HOST}:22/{OWNER}/{REPO_NAME}.git", f"{HOST}/{OWNER}/{REPO_NAME}"),
            (f"https://{HOST}:8443/{OWNER}/{REPO_NAME}/", f"{HOST}/{OWNER}/{REPO_NAME}"),
            (f"https://{HOST}/{OWNER}/.github.git", f"{HOST}/{OWNER}/.github"),
            # an Enterprise Managed Users owner (`<名前>_<短い名前>`), and the 39 characters a login may have
            (f"https://{HOST}/octo-cat_acme/{REPO_NAME}.git", f"{HOST}/octo-cat_acme/{REPO_NAME}"),
            (f"https://{HOST}/{'a' * 39}/{REPO_NAME}", f"{HOST}/{'a' * 39}/{REPO_NAME}"),
            # GitHub takes names without case, and ssh.github.com is its SSH on port 443: one path for every clone
            ("https://GitHub.com/Octo/Hello-World.git", "github.com/octo/hello-world"),
            ("git@github.com:OCTO/hello-world.GIT", "github.com/octo/hello-world"),
            ("ssh://git@ssh.github.com:443/Octo/Hello-World.git", "github.com/octo/hello-world"),
            ("git@ssh.github.com:octo/Hello-World.git", "github.com/octo/hello-world"),
            # the forms with no host/owner/repo of their own give nothing: no path is made from them
            (f"https://{HOST}/{'a' * 40}/{REPO_NAME}", None),
            (f"https://{HOST}/_octo/{REPO_NAME}", None),
            (f"https://{HOST}/octo_/{REPO_NAME}", None),
            (f"http://local_proxy@127.0.0.1:41234/git/{OWNER}/{REPO_NAME}", None),
            (f"/srv/git/{OWNER}/{REPO_NAME}.git", None),
            (f"file:///{OWNER}/{REPO_NAME}", None),
            (f"https://{HOST}/{OWNER}/..", None),
            (f"https://{HOST}/{OWNER}/{REPO_NAME}/extra", None),
            (None, None),
        ):
            with self.subTest(url=url):
                self.origin(url)
                result = self.resolve()
                self.assertEqual(self.output(result)["repository"], expected)
                self.assertNotIn("t0ken-in-url", result.stdout + result.stderr)
                self.assertNotIn("someone", result.stdout + result.stderr)

    @runs(SETTINGS_CALL)
    def test_an_origin_of_more_lines(self):  # an origin set to more than one line (git config takes it) makes no path at all
        self.write(self.repo_file, "# auto:task の設定\n- notify: webhook\n")
        subprocess.run(["git", "-C", self.repo, "config", "remote.origin.url", f"{URL}\n{URL}-other"], check=True, env=self.env)
        result = self.resolve(ok=False)
        self.assertIsNone(self.output(result)["repository"], "each line has the form, but together they are no one repository")
        self.assertEqual(self.errors(result), [OTHERS], "so a repository's file there is one that cannot be told whose")

    @runs(SETTINGS_CALL)
    def test_one_file_for_every_clone(self):  # the file auto:setup writes from one clone is the one every clone reads (Linux tells case)
        self.write(os.path.join(self.base, "github.com", "octo", "hello-world.md"), "# auto:task の設定\n- max-new: 2\n")
        for url in ("https://github.com/octo/hello-world", "https://GitHub.com/Octo/Hello-World.git", "git@github.com:OCTO/HELLO-WORLD.git",
                    "ssh://git@ssh.github.com:443/Octo/Hello-World.git"):
            with self.subTest(url=url):
                self.origin(url)
                result = self.resolve()
                self.assertEqual(self.output(result)["read"], ["~/.config/ip-auto/github.com/octo/hello-world.md"])
                self.assertEqual(self.values(result)["max-new"], ("リポジトリごと", "2"))

    @runs(SETTINGS_CALL)
    def test_a_file_named_in_other_case(self):  # 「置き場所」: macOS would read it and Linux would not, so it is an error on both
        self.write(self.pc_file, "# auto:task の設定\n- notify: webhook\n- slack-webhook-env: PC_HOOK\n")
        for parts in ((HOST, "Octo", f"{REPO_NAME}.md"), (HOST, OWNER, "Hello-World.md"), (HOST.upper(), OWNER, f"{REPO_NAME}.md"),
                      (HOST, OWNER, f"{REPO_NAME}.MD")):
            with self.subTest(parts=parts):
                cased = os.path.join(self.base, *parts)
                self.write(cased, "# auto:task の設定\n- notify: slack:dev\n- slack-workspace: Acme\n")
                try:
                    for options in ((), (f"--draft repo '{sq(cased)}'",)):  # auto:setup is told before it writes the lower-case one
                        result = self.resolve(options=options, ok=False)
                        self.assertEqual(self.errors(result), [CASED + self.shown(cased)])
                        self.assertEqual(self.output(result)["read"], [self.shown(self.pc_file)], "not read, on either kind of file system")
                        self.assertEqual(self.output(result)["values"], [], "nor the PC's Webhook used below it")
                        # where auto:setup would write is that file on macOS: never "new", even with the draft in its place
                        self.assertEqual(self.output(result)["files"]["repo"], {"path": self.repo_file, "state": "cased", "found": cased})
                finally:
                    shutil.rmtree(os.path.join(self.base, parts[0]))
        # names that only begin alike, other repositories and other hosts are not looked into
        for parts in ((HOST, OWNER, f"{REPO_NAME}-2.md"), (HOST, "Octo-2", f"{REPO_NAME}.md"), ("other.example", OWNER, f"{REPO_NAME}.md")):
            self.write(os.path.join(self.base, *parts), "# auto:task の設定\n")
        self.write(self.repo_file, "# auto:task の設定\n- max-new: 2\n")
        self.assertEqual(self.values(self.resolve())["max-new"], ("リポジトリごと", "2"))

    @runs(SETTINGS_CALL)
    def test_the_pcs_file_named_in_other_case(self):  # 「置き場所」: the PC's tier too, and an ip-auto named in other case for both
        pc_cased = "PC 全体の設定ファイル: 大文字小文字だけが違う設定ファイルがある（パスは小文字にする）: "
        config = os.path.dirname(self.base)
        for parts, tier in ((("ip-auto", "Config.md"), "pc"), (("IP-Auto", "config.md"), "pc"), (("Ip-auto", "CONFIG.MD"), "pc"),
                            (("IP-Auto", HOST, OWNER, f"{REPO_NAME}.md"), "repo")):
            with self.subTest(parts=parts):
                cased = os.path.join(config, *parts)
                self.write(cased, "# auto:task の設定\n- notify: slack:dev\n- slack-workspace: Acme\n")
                try:
                    for options in ((), (f"--draft {tier} '{sq(cased)}'",)) + ((("--setup-pc",),) if tier == "pc" else ()):
                        result = self.resolve(options=options, ok=False)
                        expected = (pc_cased if tier == "pc" else CASED) + self.shown(cased)
                        self.assertIn(expected, self.errors(result))
                        self.assertNotIn(self.shown(cased), self.output(result)["read"], "not read, on either kind of file system")
                        self.assertEqual(self.output(result)["files"][tier], {"path": self.pc_file if tier == "pc" else self.repo_file,
                                                                             "state": "cased", "found": cased})
                finally:
                    shutil.rmtree(os.path.join(config, parts[0]))
        # names that only begin alike are not looked into (auto:team's place among them), and the lower-case file is read
        for parts in (("ip-auto-old", "config.md"), ("ip-auto", "config.md.bak"), ("ip-auto", "config", "config.md"), ("ip-auto-team", "config.md")):
            self.write(os.path.join(config, *parts), "# auto:task の設定\n")
        self.write(self.pc_file, "# auto:task の設定\n- max-new: 3\n")
        self.assertEqual(self.values(self.resolve())["max-new"], ("PC 全体", "3"))

    @runs(SETTINGS_CALL)
    def test_a_search_in_other_case_that_fails(self):  # 「置き場所」: a search that fails is no "none there", on any file system
        self.write(self.pc_file, "# auto:task の設定\n- notify: webhook\n- slack-webhook-env: PC_HOOK\n")
        os.makedirs(self.base, exist_ok=True)
        # a find first on PATH that fails for the repository's search, as one that meets a directory it cannot open does (after
        # what it found elsewhere); the PC's search goes on to the real one
        failing = os.path.join(self.root, "failing-find")
        os.makedirs(failing)
        real = shutil.which("find", path=self.env["PATH"])
        Path(failing, "find").write_text(f"#!/bin/sh\ncase \" $* \" in *'/{REPO_NAME}.md '*) printf '%s\\n' './ip-auto/{HOST}/Octo/{REPO_NAME}.md'; "
                                         f"exit 1 ;; esac\nexec {shlex.quote(real)} \"$@\"\n", encoding="utf-8")
        os.chmod(os.path.join(failing, "find"), 0o755)
        self.env["PATH"] = failing + os.pathsep + self.env["PATH"]
        draft = os.path.join(self.tmp, "draft.md")
        Path(draft).write_text("# auto:task の設定\n", encoding="utf-8")
        for lower in (False, True):  # a lower-case file that is there may be one of two
            if lower:
                self.write(self.repo_file, "# auto:task の設定\n- max-new: 2\n")
            for options in ((), (f"--draft repo '{sq(draft)}'",)):
                with self.subTest(lower=lower, options=options):
                    result = self.resolve(options=options, ok=False)
                    self.assertEqual(self.errors(result), [UNCASED + "~/.config/ip-auto"], "not what the failing search printed")
                    found = self.output(result)
                    self.assertEqual((found["read"], found["values"]), ([self.shown(self.pc_file)], []))
                    self.assertEqual(found["files"]["repo"], {"path": self.repo_file, "state": "blocked"}, "auto:setup does not write")

    @runs(SETTINGS_CALL)
    def test_a_directory_in_other_case_that_cannot_be_opened(self):  # the search above, failing on a real file system
        if os.geteuid() == 0:
            self.skipTest("root は読む権限の無いディレクトリも読めるので、find が失敗しない")
        os.makedirs(self.base)
        # the lower-case <host> that can be passed through but not listed (0o300): what it holds is not known, on any file
        # system; on one that tells case, also an upper-case one that cannot be opened at all, beside no lower-case one
        places = [(HOST, 0o300)] + ([(HOST.upper(), 0)] if tells_case(self.base) else [])
        for name, mode in places:
            with self.subTest(name=name, mode=oct(mode)):
                hidden = os.path.join(self.base, name)  # it may hide a file named in other case
                os.makedirs(hidden)
                os.chmod(hidden, mode)
                try:
                    result = self.resolve(ok=False)
                finally:
                    os.chmod(hidden, 0o700)
                    os.rmdir(hidden)
                self.assertEqual(self.errors(result), [UNCASED + "~/.config/ip-auto"])
                self.assertEqual(self.output(result)["files"]["repo"], {"path": self.repo_file, "state": "blocked"})

    @runs(SETTINGS_CALL)
    def test_where_auto_setup_writes(self):  # 「出力」 `files`: the place of each tier, and that place's own state, also with a draft
        draft = os.path.join(self.tmp, "draft.md")
        Path(draft).write_text("# auto:task の設定\n- max-new: 4\n", encoding="utf-8")

        def files(*options: str, ok: bool | None = True) -> dict:
            return self.output(self.resolve(options=options, ok=ok))["files"]

        none = {"pc": {"path": self.pc_file, "state": "new"}, "repo": {"path": self.repo_file, "state": "new"}}
        self.assertEqual(files(), none)
        self.assertEqual(files(f"--draft repo '{sq(draft)}'"), none, "the draft stands in for the file it checks, not for where it goes")
        self.write(self.pc_file, "# auto:task の設定\n")
        self.write(self.repo_file, "# auto:task の設定\n- max-new: 2\n")
        # an existing file has its fingerprint (cksum's line), the one auto:setup compares right before it writes
        there = {"pc": {"path": self.pc_file, "state": "exists", "fingerprint": posix_cksum("# auto:task の設定\n".encode())},
                 "repo": {"path": self.repo_file, "state": "exists", "fingerprint": posix_cksum("# auto:task の設定\n- max-new: 2\n".encode())}}
        self.assertNotEqual(there["pc"]["fingerprint"], there["repo"]["fingerprint"])
        for options in ((), (f"--draft pc '{sq(draft)}'",), (f"--draft repo '{sq(draft)}'",), ("--lines",)):
            with self.subTest(options=options):
                self.assertEqual(files(*options), there)
        # a link (a file kept elsewhere, as dotfiles do) is read, and auto:setup neither replaces it nor writes where it points
        kept = os.path.join(self.root, "kept.md")
        os.rename(self.pc_file, kept)
        os.symlink(kept, self.pc_file)
        for options in ((), (f"--draft pc '{sq(draft)}'",)):
            with self.subTest(linked=options):
                result = self.resolve(options=options)
                self.assertEqual(self.output(result)["files"]["pc"], {"path": self.pc_file, "state": "linked"})
                if not options:
                    self.assertIn(self.shown(self.pc_file), self.output(result)["read"])
        os.remove(self.pc_file)
        os.rename(kept, self.pc_file)
        # a file that cannot be read stays an error with the draft: it is not written over
        os.remove(self.repo_file)
        os.makedirs(self.repo_file)
        for options in ((), (f"--draft repo '{sq(draft)}'",)):
            with self.subTest(blocked=options):
                result = self.resolve(options=options, ok=False)
                self.assertEqual(self.errors(result), [f"リポジトリごとの設定ファイル: {UNREADABLE}{self.shown(self.repo_file)}"])
                self.assertEqual(self.output(result)["files"]["repo"], {"path": self.repo_file, "state": "blocked"})
        os.rmdir(self.repo_file)
        # no repository's tier to write: no path made, or auto:setup writing the PC's tier
        self.assertEqual(files("--setup-pc", f"--draft pc '{sq(draft)}'"), {"pc": there["pc"], "repo": None})
        self.origin(None)
        self.assertEqual(files(), {"pc": there["pc"], "repo": None})
        # where ~/.config is no directory, neither tier can be written
        os.rename(os.path.join(self.home, ".config"), os.path.join(self.home, ".config.kept"))
        Path(self.home, ".config").write_text("", encoding="utf-8")
        self.origin(f"{URL}.git")
        self.assertEqual(files(ok=False), {"pc": {"path": self.pc_file, "state": "blocked"}, "repo": {"path": self.repo_file, "state": "blocked"}})

    @runs(SETTINGS_CALL)
    def test_the_files_that_are_there(self):  # only readable files, the repository's first; with no path the PC's file is no repository's
        found = self.output(self.resolve())
        self.assertEqual((found["read"], found["errors"]), ([], []), "no directory: no file, and no failure")
        self.write(self.pc_file, "# auto:task の設定\n")
        self.assertEqual(self.output(self.resolve())["read"], [self.shown(self.pc_file)])
        self.write(self.repo_file, "# auto:task の設定\n")
        found = self.output(self.resolve())
        self.assertEqual(found["read"], [self.shown(self.repo_file), self.shown(self.pc_file)])
        self.assertEqual(found["errors"], [], "searchable directories are no error")
        os.remove(self.repo_file)
        self.origin(None)
        found = self.output(self.resolve())
        self.assertEqual((found["read"], found["errors"]), ([self.shown(self.pc_file)], []), "the PC's file is not a repository's")

    @runs(SETTINGS_CALL)
    def test_a_file_that_cannot_be_read(self):  # 決めた方針: never taken as no file; its tier is an error
        self.write(self.pc_file, "# auto:task の設定\n- notify: webhook\n- slack-webhook-env: PERSONAL_HOOK\n")
        os.makedirs(os.path.dirname(self.repo_file))
        unreadable = os.path.join(self.root, "unreadable.md")
        Path(unreadable).write_text("# auto:task の設定\n", encoding="utf-8")
        os.chmod(unreadable, 0)
        states = {"a broken link": os.path.join(self.root, "gone.md"), "a directory": self.root}
        if os.geteuid() != 0:  # root reads a file whatever its mode
            states["no permission to read"] = unreadable  # through a link, so the test can take it away again
        for state, target in states.items():
            with self.subTest(state=state):
                os.symlink(target, self.repo_file)
                result = self.resolve(ok=False)
                os.remove(self.repo_file)
                self.assertEqual(self.errors(result), [f"リポジトリごとの設定ファイル: {UNREADABLE}{self.shown(self.repo_file)}"], "not taken as no file")
                found = self.output(result)
                self.assertEqual(found["read"], [self.shown(self.pc_file)], "only the readable file is read")
                self.assertEqual(found["values"], [], "the PC's Webhook is below the tier that cannot be read: no notice")
        os.makedirs(self.repo_file)  # a directory where the file goes
        self.assertEqual(self.errors(self.resolve(ok=False)), [f"リポジトリごとの設定ファイル: {UNREADABLE}{self.shown(self.repo_file)}"])
        os.rmdir(self.repo_file)
        if os.geteuid() != 0:  # a directory that cannot be searched hides what is in it: that is no "no file" either
            owner_dir = os.path.dirname(self.repo_file)
            os.chmod(owner_dir, 0o600)
            self.addCleanup(os.chmod, owner_dir, 0o700)
            result = self.resolve(ok=False)
            self.assertEqual(self.errors(result), [f"リポジトリごとの設定ファイル: {NOT_A_DIRECTORY}{self.shown(owner_dir)}"])
            self.assertEqual(self.output(result)["read"], [self.shown(self.pc_file)])

    @runs(SETTINGS_CALL)
    def test_a_directory_that_is_not_one(self):  # something on the way that is no directory to enter is no "nothing there" either
        self.write(self.pc_file, "# auto:task の設定\n- notify: webhook\n- slack-webhook-env: PERSONAL_HOOK\n")
        self.write(self.repo_file, "# auto:task の設定\n- notify: slack:dev\n- slack-workspace: Acme\n")
        places = {"~/.config": os.path.join(self.home, ".config"), "ip-auto": self.base,
                  "<host>": os.path.join(self.base, HOST), "<owner>": os.path.join(self.base, HOST, OWNER)}
        for name, place in places.items():
            for what in ("a broken link", "a file"):
                with self.subTest(place=name, what=what):
                    os.rename(place, place + ".kept")
                    if what == "a broken link":
                        os.symlink(os.path.join(self.root, "gone"), place)
                    else:
                        Path(place).write_text("", encoding="utf-8")
                    result = self.resolve(ok=False)
                    os.remove(place)
                    os.rename(place + ".kept", place)
                    tiers = ("リポジトリごと", "PC 全体") if name in ("~/.config", "ip-auto") else ("リポジトリごと",)
                    self.assertEqual(self.errors(result), [f"{tier}の設定ファイル: {NOT_A_DIRECTORY}{self.shown(place)}" for tier in tiers])
                    # neither the PC's personal Webhook nor the defaults stand in for the repository's settings
                    self.assertEqual(self.output(result)["values"], [])

    @runs(SETTINGS_CALL)
    def test_linked_places(self):  # an ip-auto or a <host> linked in (dotfiles): the files behind the link are read, and found
        real = os.path.join(self.root, "dotfiles", "ip-auto")
        self.write(os.path.join(real, "config.md"), "# auto:task の設定\n- max-new: 2\n")
        self.write(os.path.join(real, HOST, OWNER, f"{REPO_NAME}.md"), "# auto:task の設定\n- max-new: 3\n")
        os.makedirs(os.path.dirname(self.base))
        os.symlink(real, self.base)  # ip-auto itself is a link
        self.assertEqual(self.values(self.resolve())["max-new"], ("リポジトリごと", "3"))
        self.origin(None)
        self.assertEqual(self.errors(self.resolve(ok=False)), [OTHERS], "no path: the repository's file behind the link is found")
        os.remove(self.base)
        os.makedirs(self.base)
        os.symlink(os.path.join(real, HOST), os.path.join(self.base, HOST))  # only <host> is a link
        self.write(self.pc_file, "# auto:task の設定\n- max-new: 2\n")
        self.assertEqual(self.errors(self.resolve(ok=False)), [OTHERS])
        self.origin(f"{URL}.git")
        self.assertEqual(self.values(self.resolve())["max-new"], ("リポジトリごと", "3"))
        # behind the linked <host>, a file named in other case and no lower-case one: found through the link as well
        os.remove(os.path.join(self.base, HOST))
        other = os.path.join(self.root, "dotfiles", "other-host")
        self.write(os.path.join(other, "Octo", f"{REPO_NAME}.md"), "# auto:task の設定\n- max-new: 4\n")
        os.symlink(other, os.path.join(self.base, HOST))
        cased = os.path.join(self.base, HOST, "Octo", f"{REPO_NAME}.md")
        result = self.resolve(ok=False)
        self.assertEqual(self.errors(result), [CASED + self.shown(cased)])
        self.assertEqual(self.output(result)["values"], [])

    @runs(SETTINGS_CALL)
    def test_no_path_with_a_repository_file(self):  # AC-15: no path from origin, and a repository's file there: an error
        self.origin(f"/srv/git/{OWNER}/{REPO_NAME}.git")
        self.write(self.pc_file, "# auto:task の設定\n- notify: webhook\n")
        result = self.resolve()
        self.assertIsNone(self.output(result)["repository"], "no path can be made")
        self.assertEqual(self.output(result)["read"], [self.shown(self.pc_file)], "no repository's file: the PC's is used")
        self.assertEqual(self.values(result)["notify"], ("PC 全体", "webhook"))
        self.write(self.repo_file, "# auto:task の設定\n- notify: slack:dev\n- slack-workspace: Acme\n")
        # which one is this repository's is not known, so the repository's tier is one that cannot be read: the PC's notify is not used, nor sent to
        result = self.resolve(ok=False)
        self.assertEqual(self.errors(result), [OTHERS])
        self.assertEqual(self.output(result)["values"], [], "the notice's group comes from below the error: no notice")
        # a notify given as an argument is above it: the run still tells that it stopped
        found = self.values(self.resolve(("--notify", "webhook"), ok=False), GROUP)
        self.assertEqual(found, {"notify": ("引数", "webhook"), "slack-workspace": ("既定", None), "slack-webhook-env": ("既定", None)})
        # 決めた方針「`origin` から…作れないとき」: auto:setup writing the PC's tier does not look (it may write outside a repository)
        self.assertEqual(self.values(self.resolve(options=("--setup-pc",)))["notify"], ("PC 全体", "webhook"))
        # only files of the place's form count (<host>/<owner>/<repo>.md, the third level): no other file is any repository's
        os.remove(self.repo_file)
        for parts in (("foo.md",), (HOST, "x.md"), (HOST, OWNER, REPO_NAME, "deeper.md"), (HOST, OWNER, "notes.txt")):
            with self.subTest(not_counted=parts):
                path = os.path.join(self.base, *parts)
                self.write(path, "# auto:task の設定\n")
                try:
                    self.assertEqual(self.values(self.resolve())["notify"], ("PC 全体", "webhook"))
                finally:
                    os.remove(path)
        other = os.path.join(self.base, "other.example", "someone", "else.md")  # any repository's, not only this host's
        self.write(other, "# auto:task の設定\n")
        self.assertEqual(self.errors(self.resolve(ok=False)), [OTHERS])
        shutil.rmtree(os.path.join(self.base, "other.example"))
        self.write(self.repo_file, "# auto:task の設定\n- notify: slack:dev\n- slack-workspace: Acme\n")
        if os.geteuid() != 0:  # a directory below that cannot be listed may hide one: that is no "none there" either
            hidden = os.path.dirname(self.repo_file)
            os.remove(self.repo_file)
            os.chmod(hidden, 0)
            self.addCleanup(os.chmod, hidden, 0o700)
            self.assertEqual(self.errors(self.resolve(ok=False)), [UNSEARCHABLE])

    @runs(SETTINGS_CALL)
    def test_the_order(self):  # AC-4: argument > environment > repository > PC > default, item by item, never mixed
        self.origin(f"https://someone:t0ken-in-url@{HOST}/{OWNER}/{REPO_NAME}.git")
        self.write(self.pc_file, "# auto:task の設定\n\n- notify: slack:team\n- slack-workspace: Acme 株式会社\n- reviewers: carol\n"
                                 "- max-new: 2\n- merge-method: merge\n")
        self.assertEqual(self.values(self.resolve())["notify"], ("PC 全体", "slack:team"), "no repository file: the PC's")
        self.write(self.repo_file, "# auto:task の設定\n- notify: webhook\n- reviewers: alice,bob\n- merge-method: squash\n")
        self.env.update(AUTO_TASK_MERGE_METHOD="rebase", AUTO_TASK_PICK="", AUTO_TASK_MAX_NEW="4")
        result = self.resolve(("--github-account", "Octo-Cat"), ("--max-new", "3"))
        self.assertEqual(self.output(result)["read"], [self.shown(self.repo_file), self.shown(self.pc_file)])
        self.assertEqual(self.values(result), {
            "pick": ("既定", None),  # an empty variable is no value
            "notify": ("リポジトリごと", "webhook"),
            "slack-workspace": ("既定", None),  # 「通知の組」: not from below the tier notify came from
            "slack-webhook-env": ("既定", None),
            "reviewers": ("リポジトリごと", "alice,bob"),  # the first found, not joined with the PC's carol
            "github-account": ("引数", "Octo-Cat"),
            "max-new": ("引数", "3"),
            "merge-method": ("環境変数", "rebase"),
            "trusted-bots": ("既定", None),
        })
        self.assertNotIn("t0ken-in-url", result.stdout)
        for name in ("AUTO_TASK_MERGE_METHOD", "AUTO_TASK_PICK", "AUTO_TASK_MAX_NEW"):
            del self.env[name]
        # with the repository's file read (no draft in its place), an item only the PC's file has comes from the PC's
        found = self.values(self.resolve())
        self.assertEqual((found["max-new"], found["merge-method"]), (("PC 全体", "2"), ("リポジトリごと", "squash")))
        os.remove(self.repo_file)
        os.remove(self.pc_file)
        self.assertEqual(set(self.values(self.resolve()).values()), {("既定", None)}, "nothing given: the defaults")

    @runs(SETTINGS_CALL)
    def test_the_notice_group(self):  # AC-15, AC-17, 決めた方針「通知の組」: all three from the top tier that has any of them
        for name in ("PERSONAL_HOOK", "TEAM_HOOK", "OTHER_HOOK"):
            self.env.pop(name, None)
        self.write(self.pc_file, "# auto:task の設定\n- notify: slack:home\n- slack-webhook-env: PERSONAL_HOOK\n- slack-workspace: Home\n")
        self.write(self.repo_file, "# auto:task の設定\n- notify: webhook\n")
        self.assertEqual(group_of(self.values(self.resolve())),
                         {"notify": ("リポジトリごと", "webhook"), "slack-workspace": ("既定", None), "slack-webhook-env": ("既定", None)},
                         "the PC's personal Webhook is never picked up for the repository's notify")
        os.remove(self.repo_file)
        self.assertEqual(group_of(self.values(self.resolve())),
                         {"notify": ("PC 全体", "slack:home"), "slack-workspace": ("PC 全体", "Home"), "slack-webhook-env": ("PC 全体", "PERSONAL_HOOK")})
        self.write(self.repo_file, "# auto:task の設定\n- notify: webhook\n")
        self.env["AUTO_TASK_NOTIFY"] = "webhook"  # from the environment: the repository's and the PC's names are below it
        self.assertEqual(group_of(self.values(self.resolve(("--slack-webhook-env", "TEAM_HOOK")))),
                         {"notify": ("環境変数", "webhook"), "slack-workspace": ("既定", None), "slack-webhook-env": ("引数", "TEAM_HOOK")})
        del self.env["AUTO_TASK_NOTIFY"]
        # the arguments and the environment are one tier for the group: notify as an argument takes the other two from the
        # environment (a cloud run may pass them so), and when both have one, the argument's is used
        self.env.update(AUTO_TASK_SLACK_WORKSPACE="Acme", AUTO_TASK_SLACK_WEBHOOK_ENV="TEAM_HOOK")
        self.assertEqual(group_of(self.values(self.resolve(("--notify", "slack:me")))),
                         {"notify": ("引数", "slack:me"), "slack-workspace": ("環境変数", "Acme"), "slack-webhook-env": ("環境変数", "TEAM_HOOK")})
        found = self.values(self.resolve(("--notify", "webhook"), ("--slack-webhook-env", "OTHER_HOOK"), ("--slack-workspace", "Other")))
        self.assertEqual(group_of(found),
                         {"notify": ("引数", "webhook"), "slack-workspace": ("引数", "Other"), "slack-webhook-env": ("引数", "OTHER_HOOK")})
        del self.env["AUTO_TASK_SLACK_WORKSPACE"], self.env["AUTO_TASK_SLACK_WEBHOOK_ENV"]
        # the files' tiers stay apart: a notify from an argument does not take the names from a file
        self.assertEqual(self.values(self.resolve(("--notify", "webhook")))["slack-webhook-env"], ("既定", None))
        self.write(self.repo_file, "# auto:task の設定\n- reviewers: alice\n")  # no notify for the repository: the PC's group whole
        self.assertEqual(self.values(self.resolve())["slack-webhook-env"], ("PC 全体", "PERSONAL_HOOK"))
        # a part of the group above the tier with notify does not stand in for that tier's names: the group is missing its notify
        self.write(self.repo_file, "# auto:task の設定\n- notify: webhook\n- slack-webhook-env: TEAM_HOOK\n")
        for case, (args, environment, found) in {
            # the repository's Webhook was for work; a variable left from another run would send it to another workspace
            "a variable over a file's group": ((), {"AUTO_TASK_SLACK_WEBHOOK_ENV": "PERSONAL_HOOK"}, "slack-webhook-env（環境変数）"),
            "an argument over a file's group": ((("--slack-workspace", "Home"),), {}, "slack-workspace（引数）"),
            "both of the top tier": ((("--slack-workspace", "Home"),), {"AUTO_TASK_SLACK_WEBHOOK_ENV": "PERSONAL_HOOK"},
                                     "slack-workspace（引数）・slack-webhook-env（環境変数）"),
        }.items():
            with self.subTest(case=case):
                self.env.update(environment)
                try:
                    result = self.resolve(*args, ok=False)
                finally:
                    for name in environment:
                        del self.env[name]
                self.assertEqual(self.errors(result), [missing(found)])
                self.assertEqual(self.output(result)["values"], [], "a group that is missing its notify decides no notice")
        os.remove(self.repo_file)
        self.write(self.repo_file, "# auto:task の設定\n- slack-webhook-env: TEAM_HOOK\n")  # a part in a file above a whole group
        result = self.resolve(ok=False)
        self.assertEqual(self.errors(result), [missing("slack-webhook-env（リポジトリごと）")], "the PC's group below is not used")
        self.assertEqual(self.output(result)["values"], [])

    @runs(SETTINGS_CALL)
    def test_a_notice_that_cannot_be_sent(self):  # AC-17, 決めた方針「Webhook で送るとき」: no default name, and the variable checked
        for name in ("PC_HOOK", "TEAM_HOOK", "AUTO_TASK_SLACK_WEBHOOK"):
            self.env.pop(name, None)

        def unusable(*args: tuple[str, str], ok: bool | None = True):
            result = self.resolve(*args, ok=ok)
            self.assertNotIn("n0tInTheOutput", result.stdout, "the variable's value is never shown")
            return self.output(result)["unusable"]

        self.assertIsNone(unusable(), "none: nothing to send")
        self.assertEqual(unusable(("--notify", "webhook")), NO_NAME, "slack-webhook-env has no default name")
        self.env["AUTO_TASK_SLACK_WEBHOOK"] = HOOK  # the name that was the default is no default now
        self.assertEqual(unusable(("--notify", "webhook")), NO_NAME)
        del self.env["AUTO_TASK_SLACK_WEBHOOK"]
        self.write(self.pc_file, "# auto:task の設定\n- slack-webhook-env: PC_HOOK\n")  # a name below notify's tier is not the group's
        self.env["PC_HOOK"] = HOOK
        self.assertEqual(unusable(("--notify", "webhook")), NO_NAME)
        os.remove(self.pc_file)
        for value, reason in ((None, "が無いか空"), ("", "が無いか空"), ("https://hooks.slack.com/workflows/T0/A0/1/x", "の値が Incoming Webhook の URL の形でない"),
                              (HOOK + "\nverbose", "の値が Incoming Webhook の URL の形でない"), (HOOK, None)):
            with self.subTest(value=value):
                self.env.pop("TEAM_HOOK", None)
                if value is not None:
                    self.env["TEAM_HOOK"] = value
                self.assertEqual(unusable(("--notify", "webhook"), ("--slack-webhook-env", "TEAM_HOOK")),
                                 None if reason is None else f"`webhook` で、環境変数 TEAM_HOOK {reason}")
        # the connector's: slack-workspace in the group (the profile is read after, by the connector)
        self.assertEqual(unusable(("--notify", "slack:me")), NO_WORKSPACE)
        self.assertIsNone(unusable(("--notify", "slack:dev"), ("--slack-workspace", "Acme")))
        # with an error elsewhere, the group decided from error-free values is still checked (it would tell that the run stopped)
        self.write(self.pc_file, "# auto:task の設定\n- max-new: 0\n")
        self.assertEqual(unusable(("--notify", "webhook"), ok=False), NO_NAME)

    @runs(SETTINGS_CALL)
    def test_a_wrong_file_is_an_error(self):  # 決めた方針「値の確かめ」: the whole file is an error, named by line, without values
        for text, errors in (
            ("# auto:task の設定\n- notify: webhook\n- foo: x\n", ["3 行目の foo は知らない項目"]),
            ("# auto:task の設定\n- notify: webhook\n- notify: none\n", ["notify が2回ある"]),
            ("# auto:task の設定\nnotify: webhook\n", ["2 行目の形が崩れている"]),
            ("# auto:task の設定\n* notify: webhook\n", ["2 行目の形が崩れている"]),
            ("- notify: webhook\n", ["1つ目の空でない行が見出しでない"]),
            ("", ["1つ目の空でない行が見出しでない"]),
            ("# auto:task の設定\n- notify: https://hooks.slack.com/services/T0/B0/n0tInTheOutput\n", ["2 行目の notify の値の形が合わない"]),
            ("# auto:task の設定\n- notify: slack:dev\n- slack-workspace: https://hooks.slack.com/services/T0/B0/n0tInTheOutput\n",
             ["3 行目の slack-workspace の値の形が合わない"]),  # with its notify: 「通知の組」 is whole
            ("# auto:task の設定\n- max-new: 0\n- reviewers: alice, bob\n", ["2 行目の max-new の値の形が合わない", "3 行目の reviewers の値の形が合わない"]),
        ):
            with self.subTest(text=text):
                self.write(self.repo_file, text)
                result = self.resolve(ok=False)
                self.assertEqual(self.errors(result), [f"リポジトリごとの設定ファイル: {error}" for error in errors])
                self.assertEqual(self.output(result)["values"], [], "no value is used from a wrong file, not even the notice's group")
                self.assertNotIn("n0tInTheOutput", result.stdout + result.stderr)
        os.remove(self.repo_file)
        self.write(self.pc_file, "# auto:task の設定\r\n\r\n- notify:   slack:me  \r\n")  # CRLF and spaces around the value
        self.assertEqual(self.values(self.resolve())["notify"], ("PC 全体", "slack:me"))
        # a tier that is not used is checked too: the argument decides max-new, the PC's wrong max-new is still an error
        self.write(self.pc_file, "# auto:task の設定\n- max-new: 0\n")
        self.assertEqual(self.errors(self.resolve(("--max-new", "3"), ok=False)), ["PC 全体の設定ファイル: 2 行目の max-new の値の形が合わない"])
        # a file gone between the listing and the reading (a jq that removes it first stands in for the race): jq fails on its
        # own, which is no error in the settings but a script that could not run, with no value out. The script runs jq before
        # it lists the files too (its version, origin's URL): the stand-in removes the file only for the jq that reads it
        self.write(self.pc_file, "# auto:task の設定\n- notify: webhook\n")
        racer = os.path.join(self.root, "racer")
        os.makedirs(racer)
        Path(racer, "jq").write_text(f"#!/bin/sh\ncase \" $* \" in *' pc_text '*) rm -f {shlex.quote(self.pc_file)} ;; esac\n"
                                     f"exec {shlex.quote(shutil.which('jq'))} \"$@\"\n", encoding="utf-8")
        os.chmod(os.path.join(racer, "jq"), 0o755)
        self.env["PATH"] = racer + os.pathsep + self.env["PATH"]
        result = self.resolve(("--notify", "webhook"), ok=False)
        self.assertFalse(os.path.exists(self.pc_file), "the stand-in removed it")
        self.assertNotIn(result.returncode, (0, 10, 11), "settings.md 「終了コード」: the script could not run")
        self.assertEqual(result.stdout, "", "nothing comes out to be used")

    @runs(SETTINGS_CALL)
    def test_errors_and_the_notice_group(self):  # AC-16: with an error, the group is given only when error-free values decide it
        self.write(self.pc_file, "# auto:task の設定\n- notify: webhook\n- slack-webhook-env: PC_HOOK\n- max-new: 0\n")
        group = {"notify": ("引数", "webhook"), "slack-workspace": ("既定", None), "slack-webhook-env": ("既定", None)}
        repository = {"notify": ("リポジトリごと", "slack:dev"), "slack-workspace": ("リポジトリごと", "Acme"), "slack-webhook-env": ("既定", None)}
        for case, (repo, args, environment, expected) in {
            # the PC's file is wrong; notify comes from an argument above it
            "argument above a wrong file": (False, (("--notify", "webhook"),), {}, group),
            # the PC's file is wrong; notify would come from it
            "from the wrong file": (False, (), {}, None),
            # the repository's file is right and above the wrong PC's
            "right file above the wrong one": (True, (), {}, repository),
            # an argument's or a variable's error is that item's only
            "an unknown argument": (True, (("--pc", ""), ("--repo", "x")), {}, repository),
            # the arguments and the environment are one tier for the group: a wrong variable of it is in the group's tier
            "a wrong variable beside the argument": (False, (("--notify", "webhook"),), {"AUTO_TASK_NOTIFY": "me"}, None),
            "a wrong variable of another item beside it": (False, (("--notify", "webhook"),), {"AUTO_TASK_MAX_NEW": "x"}, group),
            "a wrong argument of the group": (True, (("--slack-webhook-env", "my-hook"),), {}, None),
            "a wrong variable of another item": (True, (), {"AUTO_TASK_MAX_NEW": "x"}, repository),
            # a variable of the group that is wrong, with nothing above it (`me` was the old --notify's value): no notice
            "a wrong notify in the environment": (True, (), {"AUTO_TASK_NOTIFY": "me"}, None),
            "a wrong name in the environment": (True, (), {"AUTO_TASK_SLACK_WEBHOOK_ENV": "my-hook"}, None),
            "a wrong workspace in the environment": (True, (), {"AUTO_TASK_SLACK_WORKSPACE": " Acme"}, None),
        }.items():
            with self.subTest(case=case):
                if repo:
                    self.write(self.repo_file, "# auto:task の設定\n- notify: slack:dev\n- slack-workspace: Acme\n")
                elif os.path.exists(self.repo_file):
                    os.remove(self.repo_file)
                self.env.update(environment)
                try:
                    result = self.resolve(*args, ok=False)
                finally:
                    for name in environment:
                        del self.env[name]
                self.assertIn("PC 全体の設定ファイル: 4 行目の max-new の値の形が合わない", self.errors(result))
                if expected is None:
                    self.assertEqual(self.output(result)["values"], [], "a value from a tier with an error, or below it: no notice")
                else:
                    self.assertEqual(self.values(result, GROUP), expected)

    def assert_notice_kept(self, result: subprocess.CompletedProcess, item: str) -> None:
        """An argument's or a variable's wrong value is that item's error only: a wrong value of the group leaves no group to
        notify with, another item's leaves the group alone (to tell that the run stopped)."""
        found = [row["item"] for row in self.output(result)["values"]]
        self.assertEqual(found, [] if item in GROUP else GROUP)

    @runs(SETTINGS_CALL)
    def test_the_shapes_of_values(self):  # the same checks for an argument, a variable and a file
        url = "https://hooks.slack.com/services/T0/B0/n0tInTheOutput"
        # 「URL らしい値」: with no scheme, or in another case, it is still one, for every item
        bare, shouting = "hooks.slack.com/services/T0/B0/n0tInTheOutput", "HOOKS.Slack.COM/services/T0/B0/n0tInTheOutput"
        shapes = {
            "pick": (["ラベル bug で小さいもの", "hooks を直す", "slack.com の不具合"],
                     ["", " 前に空白", "後ろに空白 ", f"{url} のチケット", bare, f"{shouting} を見る", "HTTPS://x.example/n0tInTheOutput"]),
            "notify": (["none", "webhook", "slack:me", "slack:dev", "slack:#dev_team-2", "slack:開発", "slack:C0123ABCD", "slack:G01AB"],
                       ["me", "#dev", "slack:", "slack:a b", "slack:Dev", "slack:a.b", "slack:<!channel>", "slack:@here", "slack:" + "a" * 81,
                        "Webhook", "email", f"slack:{url}"]),
            "slack-workspace": (["Acme 株式会社"], ["", " Acme", url, bare, shouting]),
            "slack-webhook-env": (["SLACK_WEBHOOK_PERSONAL", "MY_HOOK_2", "_X"], ["my_hook", "A-B", "1A", "$(id)", "A B", url]),
            "reviewers": (["alice", "alice,bob-2", "A" * 39, "octo-cat_acme", "a_b,c"],
                          ["alice, bob", "-alice", "bob-", "_alice", "alice_", "a,,b", "A" * 40, "x[bot]", url]),
            "github-account": (["Octo-Cat", "octo_acme"], ["octo cat", "a,b", "octo/cat", "_octo", url, bare]),
            "max-new": (["1", "12"], ["0", "01", "-1", "1.5", "x"]),
            "merge-method": (["squash", "merge", "rebase"], ["fast-forward", "Squash"]),
            "trusted-bots": (["dependabot[bot]", "renovate,dependabot[bot]", "my_bot[bot]"], ["dependabot [bot]", "bot[bots]", url]),
        }
        self.assertEqual(list(shapes), TASK_ITEMS)
        for item, (good, bad) in shapes.items():
            variable = VARIABLES[item]  # the table's name: the script must read the variable the table names
            # 「通知の組」: the group's other two are given with a notify in the same tier, so that the group is whole
            beside = (("--notify", "webhook"),) if item in GROUP[1:] else ()
            for value in good + bad:
                with self.subTest(item=item, value=value):
                    want = value in good
                    results = [self.resolve(*beside, (f"--{item}", value), ok=want)]
                    self.assertEqual(self.output(results[-1])["errors"], [] if want else [wrong_shape(f"引数 --{item}", item, value)])
                    if not want:
                        self.assert_notice_kept(results[-1], item)
                    if value:  # an empty variable is no value; an empty value in a file is a wrong line
                        self.env[variable] = value
                        try:
                            results.append(self.resolve(*beside, ok=want))
                        finally:
                            del self.env[variable]
                        self.assertEqual(self.output(results[-1])["errors"], [] if want else [wrong_shape(f"環境変数 {variable}", item, value)])
                        if want:
                            self.assertEqual(self.values(results[-1])[item], ("環境変数", value), "the variable the table names is the one read")
                        else:
                            self.assert_notice_kept(results[-1], item)
                    # in a file, the spaces around a value are not part of it, and the rest is checked like an argument
                    trimmed = self.resolve(*beside, (f"--{item}", value.strip(" ")), ok=None).returncode == 0
                    self.write(self.pc_file, f"# auto:task の設定\n- {item}: {value}\n" + ("- notify: webhook\n" if beside else ""))
                    try:
                        results.append(self.resolve(ok=trimmed))
                    finally:
                        os.remove(self.pc_file)
                    if value.strip(" ") == value:
                        self.assertEqual(trimmed, want)
                    for result in results:
                        self.assertNotIn("n0tInTheOutput", result.stdout + result.stderr, "a URL is never printed back")
        # a newline anywhere in a value (at its end, at its start, in its middle) makes it no item's value, as an argument and in a
        # variable: a check that took each line alone, or let `$` match before a last newline, would pass it
        for item, (good, _) in shapes.items():
            variable, beside = VARIABLES[item], (("--notify", "webhook"),) if item in GROUP[1:] else ()
            for value in (good[0] + "\n", "\n" + good[0], good[0][:1] + "\n" + good[0][1:]):
                with self.subTest(item=item, newline=value):
                    self.assertEqual(self.errors(self.resolve(*beside, (f"--{item}", value), ok=False)), [f"引数 --{item} の値の形が合わない"])
                    self.env[variable] = value
                    try:
                        self.assertEqual(self.errors(self.resolve(*beside, ok=False)), [f"環境変数 {variable} の値の形が合わない"])
                    finally:
                        del self.env[variable]
        # the settings files have names of their own: `--pc` and `--repo` given to auto:task are unknown arguments
        self.write(self.repo_file, "# auto:task の設定\n- notify: webhook\n")
        result = self.resolve(("--colour", "x"), ("--notify", "me"), ("--pc", ""), ("--repo", "x"), ("--dry-run", "y"), ok=False)
        self.assertEqual(self.errors(result), ["引数 --colour は知らない引数", "引数 --notify の値の形が合わない" + OLD_NOTIFY, "引数 --pc は知らない引数",
                                               "引数 --repo は知らない引数", "引数 --dry-run は知らない引数"])
        # only a name in the form of an argument's (`--` and lower-case words joined by `-`) is printed: what stands in the name's
        # place otherwise may be a value (a token, a URL), and is not printed back
        for name in (f"--{url}", "pick", "xoxb-n0tInTheOutput-123", "n0tInTheOutput123", "--xoxb-n0tInTheOutput", "-p", "--Notify", "--a--b"):
            with self.subTest(name=name):
                result = self.resolve((name, "x"), ok=False)
                self.assertEqual(self.errors(result), ["引数 （形の崩れた名前） は知らない引数"], "an argument's name is not printed when it is not a name")
                self.assertNotIn("n0tInTheOutput", result.stdout + result.stderr)
        # 決めた方針「値の確かめ」: an argument given twice is that item's error, and neither value is used
        result = self.resolve(("--notify", "webhook"), ("--max-new", "2"), ("--max-new", f"{bare}"), ok=False)
        self.assertEqual(self.errors(result), ["引数 --max-new の値の形が合わない", "引数 --max-new が2回ある"])
        self.assertEqual([row["item"] for row in self.output(result)["values"]], GROUP, "another item's error leaves the group")
        self.assertNotIn("n0tInTheOutput", result.stdout)
        result = self.resolve(("--notify", "webhook"), ("--notify", "slack:me"), ok=False)
        self.assertEqual(self.errors(result), ["引数 --notify が2回ある"], "each value right, but which one is meant is not known")
        self.assertEqual(self.output(result)["values"], [], "so no notice")

    @runs(SETTINGS_CALL)
    def test_what_auto_setup_adds(self):  # --lines with what looks like a URL hidden, --draft in place of a tier's file, and wrong calls
        self.write(self.repo_file, "# auto:task の設定\n\n- notify: webhook\n- slack-webhook-env: https://hooks.slack.com/services/T0/B0/n0tInTheOutput\n"
                                   "- pick: HOOKS.SLACK.COM/services/T0/B0/n0tInTheOutput\nhttps://example.com/n0tInTheOutput\r\n")
        self.write(self.pc_file, "# auto:task の設定\n- max-new: 2\n")
        result = self.resolve(options=("--lines",), ok=False)
        self.assertEqual(self.output(result)["lines"], {
            "repo": ["# auto:task の設定", "", "- notify: webhook", "- slack-webhook-env: <URL らしい値を伏せた>", "- pick: <URL らしい値を伏せた>",
                     "<URL らしい値を含む行を伏せた>"],
            "pc": ["# auto:task の設定", "- max-new: 2"]})
        self.assertEqual(self.errors(result), ["リポジトリごとの設定ファイル: 4 行目の slack-webhook-env の値の形が合わない",
                                               "リポジトリごとの設定ファイル: 5 行目の pick の値の形が合わない",  # 「URL らしい値」, as hidden
                                               "リポジトリごとの設定ファイル: 6 行目の形が崩れている"], "by line and item, without values")
        self.assertNotIn("n0tInTheOutput", result.stdout)
        self.assertNotIn("lines", self.output(self.resolve(ok=False)), "only when asked for")
        draft = os.path.join(self.tmp, "draft.md")
        Path(draft).write_text("# auto:task の設定\n- notify: slack:dev\n- slack-workspace: Acme\n", encoding="utf-8")
        result = self.resolve(options=(f"--draft repo '{sq(draft)}'",))
        self.assertEqual(self.output(result)["read"], [self.shown(self.pc_file)], "the draft stands in for the repository's file")
        found = self.values(result)
        self.assertEqual(group_of(found), {"notify": ("リポジトリごと", "slack:dev"), "slack-workspace": ("リポジトリごと", "Acme"),
                                           "slack-webhook-env": ("既定", None)})
        self.assertEqual(found["max-new"], ("PC 全体", "2"))
        self.origin(None)  # outside a repository: the PC's draft, with --setup-pc not looking for the repositories' files
        self.assertEqual(self.values(self.resolve(options=("--setup-pc", f"--draft pc '{sq(draft)}'")))["notify"], ("PC 全体", "slack:dev"))
        for tail in (f" --draft repo '{sq(draft)}' --", " --draft pc --", f" --draft other '{sq(draft)}' --", " --colour --", " -- '--notify'",
                     " '--notify' 'webhook'"):
            with self.subTest(tail=tail):
                result = self.resolve(tail=tail, ok=False)
                self.assertEqual((result.returncode, result.stdout), (2, ""), "a wrong call: exit 2, and no JSON to use")
                self.assertTrue(result.stderr.startswith("settings.sh: "))

    @runs(SETTINGS_CALL)
    def test_no_inbox_of_its_own(self):  # 「URL らしい値」: only auto:team's inbox keeps the receiving box's URL; auto:task has no such item
        self.write(self.pc_file, "# auto:task の設定\n- inbox: https://claude.ai/artifact/x\n")
        result = self.resolve(options=("--lines",), ok=False)
        self.assertEqual(self.output(result)["lines"], {"pc": ["# auto:task の設定", "- inbox: <URL らしい値を伏せた>"]})
        self.assertEqual(self.errors(result), ["PC 全体の設定ファイル: 2 行目の inbox は知らない項目"])
        self.assertNotIn("claude.ai/artifact", result.stdout)

    @runs(SETTINGS_CALL)
    def test_without_jq_1_6(self):  # settings.md 「終了コード」: 11, told apart from an error in the settings, with nothing out
        tools = os.path.join(self.root, "tools")  # what the script runs, but jq
        os.makedirs(tools)
        for tool in ("bash", "git", "find", "cksum"):
            os.symlink(shutil.which(tool, path=self.env["PATH"]), os.path.join(tools, tool))
        self.write(self.pc_file, "# auto:task の設定\n- notify: webhook\n- max-new: 0\n")
        self.env["PATH"] = tools
        for case, jq in (("no jq", None), ("a jq with no --rawfile or $ARGS (1.5)", "#!/bin/sh\necho 'jq: Unknown arguments: --rawfile' >&2\nexit 2\n")):
            with self.subTest(case=case):
                if jq is not None:
                    Path(tools, "jq").write_text(jq, encoding="utf-8")
                    os.chmod(os.path.join(tools, "jq"), 0o755)
                result = self.resolve(("--notify", "webhook"), ok=False)
                self.assertEqual((result.returncode, result.stdout), (11, ""))
                self.assertEqual(result.stderr, "settings.sh: jq 1.6 以上が要る（無いか、古い）\n")

    @runs(SETTINGS_CALL)
    def test_the_bash_macos_ships(self):  # `bash` may be macOS's 3.2: the script keeps to what that bash has
        shells = sorted({path for path in (shutil.which("bash", path=self.env["PATH"]), "/bin/bash") if path and os.path.exists(path)})
        self.write(self.pc_file, "# auto:task の設定\n- notify: slack:team\n- slack-workspace: Acme\n- max-new: 2\n")
        self.write(self.repo_file, "# auto:task の設定\n- notify: webhook\n- slack-webhook-env: TEAM_HOOK\n")
        for bash in shells:
            with self.subTest(bash=bash):
                self.origin(f"{URL}.git")
                found = self.values(self.resolve(("--max-new", "3"), options=("--lines",), bash=bash))
                self.assertEqual(group_of(found), {"notify": ("リポジトリごと", "webhook"), "slack-workspace": ("既定", None),
                                                   "slack-webhook-env": ("リポジトリごと", "TEAM_HOOK")})
                self.assertEqual(found["max-new"], ("引数", "3"))
                self.origin(None)
                self.assertEqual(self.errors(self.resolve(bash=bash, ok=False)), [OTHERS])

    @runs(SETTINGS_CALL)
    def test_the_persons_environment(self):  # what a person's shell and tools take from the environment does not change what it says
        self.write(self.pc_file, "# auto:task の設定\n- notify: webhook\n- slack-webhook-env: PC_HOOK\n- max-new: 2\n")
        self.write(self.repo_file, "# auto:task の設定\n- reviewers: alice\n")
        self.write(os.path.join(self.base, "other.example", OWNER, "x.md"), "# auto:task の設定\n")
        start = os.path.join(self.root, "start.sh")  # a shell start-up file, and functions from the environment, that bend tools
        Path(start).write_text("echo started >&2\nfind() { echo ./x/y/z.md; }\ngit() { echo https://other.example/a/b; }\n", encoding="utf-8")
        persons = {"GREP_OPTIONS": "--color=always", "LC_ALL": "tr_TR.UTF-8", "LANG": "ja_JP.UTF-8", "CDPATH": self.root,
                   "BASH_ENV": start, "SHELLOPTS": "xtrace", "BASH_FUNC_find%%": "() { echo ./x/y/z.md; }",
                   "BASH_FUNC_jq%%": "() { echo '{}'; }", "BASH_FUNC_cksum%%": "() { echo 0 0; }"}
        shells = sorted({path for path in (shutil.which("bash", path=self.env["PATH"]), "/bin/bash") if path and os.path.exists(path)})
        for url, no_path in ((f"git@{HOST}:{OWNER}/{REPO_NAME}.git", False), (f"https://{HOST.upper()}/Octo/{REPO_NAME}/", False),
                             (f"/srv/git/{OWNER}/{REPO_NAME}.git", True)):
            self.origin(url)
            plain = self.resolve(ok=not no_path)
            for bash in shells:
                for name, value in (*persons.items(), ("all", None), ("GREP_OPTIONS", "-v")):
                    with self.subTest(url=url, bash=bash, name=name, value=value):
                        result = self.resolve(bash=bash, ok=not no_path, outside=persons if name == "all" else {name: value})
                        self.assertEqual(self.output(result), self.output(plain))
        self.assertIsNone(self.output(plain)["repository"])
        # it runs only as settings.md calls it: without -p, the start-up file and the functions would be taken in
        result = subprocess.run(["bash", str(TASK / "scripts" / "settings.sh"), "--"], cwd=self.repo, env=self.env, capture_output=True,
                                text=True, encoding="utf-8")
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertTrue(result.stderr.startswith("settings.sh: bash -p "))


    @runs(SETTINGS_CALL)
    def test_the_names_to_take_out(self):  # 「出力」 `unset`, 決めた方針「外す Webhook の環境変数の範囲」: every tier's name, used or not
        for name in ("AUTO_TASK_SLACK_WEBHOOK_ENV", "AUTO_TASK_NOTIFY"):
            self.env.pop(name, None)
        self.assertEqual(self.output(self.resolve())["unset"], [], "no name anywhere: nothing to take out")
        self.write(self.pc_file, "# auto:task の設定\n- notify: webhook\n- slack-webhook-env: PC_HOOK\n")
        self.write(self.repo_file, "# auto:task の設定\n- notify: webhook\n- slack-webhook-env: REPO_HOOK\n")
        self.env["AUTO_TASK_SLACK_WEBHOOK_ENV"] = "ENV_HOOK"
        result = self.output(self.resolve(("--notify", "webhook"), ("--slack-webhook-env", "ARG_HOOK")))
        self.assertEqual(self.values(self.resolve(("--notify", "webhook"), ("--slack-webhook-env", "ARG_HOOK")))["slack-webhook-env"],
                         ("引数", "ARG_HOOK"), "the run uses the argument's")
        self.assertEqual(sorted(result["unset"]), ["ARG_HOOK", "ENV_HOOK", "PC_HOOK", "REPO_HOOK"], "the tiers not chosen too")
        # one name in two tiers is there once; a name of the wrong form is no variable's (`unset` would fail on it), and a
        # tier with an error elsewhere still gives its name (the variable is there all the same)
        self.write(self.repo_file, "# auto:task の設定\n- notify: webhook\n- slack-webhook-env: PC_HOOK\n- max-new: 0\n")
        self.env["AUTO_TASK_SLACK_WEBHOOK_ENV"] = "my-hook"
        result = self.resolve(ok=False)
        self.assertEqual(self.output(result)["unset"], ["PC_HOOK"])
        self.assertIn("リポジトリごとの設定ファイル: 4 行目の max-new の値の形が合わない", self.errors(result))
        # a wrong file (the whole of it is an error) gives its well-formed name as well; a draft stands in for its tier's file
        del self.env["AUTO_TASK_SLACK_WEBHOOK_ENV"]
        self.write(self.pc_file, "# auto:task の設定\n- slack-webhook-env: PC_HOOK\n- colour: x\n")
        draft = os.path.join(self.tmp, "draft.md")
        Path(draft).write_text("# auto:task の設定\n- notify: webhook\n- slack-webhook-env: DRAFT_HOOK\n", encoding="utf-8")
        self.assertEqual(sorted(self.output(self.resolve(ok=False))["unset"]), ["PC_HOOK"])
        self.assertEqual(sorted(self.output(self.resolve(options=(f"--draft repo '{sq(draft)}'",), ok=False))["unset"]), ["DRAFT_HOOK", "PC_HOOK"])

    def test_one_list_of_names_that_cannot_be_taken_out(self):  # settings.md, the script's `reserved` and this test: the same names
        script = SETTINGS_SCRIPT.read_text(encoding="utf-8")
        body = re.search(r'(?ms)^def reserved: "\(\?:(.*?)\)";$', script)
        self.assertIsNotNone(body)
        in_script = set(re.sub(r'"\s*\+\s*"', "", body.group(1)).split("|"))
        rule = read_as_task((TASK / "references" / "settings.md").read_text(encoding="utf-8"))
        listed = re.search(r"(?s)外すと動かなくなる・振る舞いが変わる名前、外せない名前（(.*?)）と\n\s*`AUTO_TASK_…`・`AUTO_TEAM_…`、`gh` が読む (.*?) は、", rule)
        self.assertIsNotNone(listed)
        in_rule = set(re.findall(r"`([A-Z_]+)`", listed.group(1) + listed.group(2)))
        self.assertEqual(in_script, set(RESERVED_NAMES))
        self.assertEqual(in_rule, set(RESERVED_NAMES))
        # the prefixes are refused by the shape itself, in both: every skill's variables' prefix, not only the running one's
        # (settings.md's `<環境変数の接頭辞>` and `<もう一方の接頭辞>`, from the table at its top; the script's, from its table of
        # skills), so that auto:task and auto:team on one PC never read the other's Webhook variable as a setting of their own
        self.assertIn(r'"(?!\(reserved)\\z|BASH|ZSH|GIT_|\(prefixes | join("|")))', script)
        self.assertEqual(re.findall(r"(?m)^(?:task|team) \S+ \S+ (\S+) # ", script), ["AUTO_TASK_", "AUTO_TEAM_"])
        for prefix in ("`BASH…`", "`ZSH…`", "`GIT_…`", "`AUTO_TASK_…`", "`AUTO_TEAM_…`"):
            with self.subTest(prefix=prefix):
                self.assertIn(prefix, listed.group(0))

    @runs(SETTINGS_CALL)
    def test_names_that_cannot_be_taken_out(self):  # settings.md 「値の確かめ」: a name whose `unset` breaks the run, or fails, is an error
        for name in RESERVED_NAMES + ("BASH_ENV", "BASHOPTS", "ZSH_VERSION", "ZSH_SUBSHELL", "GIT_DIR", "GIT_SSH_COMMAND") + SETTING_NAMES:
            with self.subTest(name=name):
                result = self.resolve(("--notify", "webhook"), ("--slack-webhook-env", name), ok=False)
                self.assertEqual(self.errors(result), [f"引数 --slack-webhook-env の値の形が合わない{NOT_A_HOOK}"])
                self.assertEqual(self.output(result)["unset"], [], "never a name to take out")
                self.write(self.pc_file, f"# auto:task の設定\n- notify: webhook\n- slack-webhook-env: {name}\n")
                try:
                    self.assertEqual(self.errors(self.resolve(ok=False)), [f"PC 全体の設定ファイル: 3 行目の slack-webhook-env の値の形が合わない{NOT_A_HOOK}"])
                finally:
                    os.remove(self.pc_file)
        # zsh's read-only ones: `unset` fails there, so the command after it would never run
        for name in ("ARGC", "HISTCMD", "LINENO", "TTYIDLE"):
            if shutil.which("zsh"):
                with self.subTest(zsh=name):
                    self.assertNotEqual(subprocess.run(["zsh", "-f", "-c", f"unset {name}"], capture_output=True).returncode, 0)
        # a name that only starts like one of them is the person's own
        for name in ("PATHS_HOOK", "HOME_HOOK", "MY_GIT_HOOK", "SLACK_BASH_HOOK", "GH_TOKENS", "HTTP_PROXY_HOOK", "MY_NO_PROXY"):
            with self.subTest(name=name):
                self.assertEqual(self.output(self.resolve(("--notify", "webhook"), ("--slack-webhook-env", name), ok=None))["unset"], [name])

    @runs(SETTINGS_CALL)
    def test_names_left_unknown(self):  # prepare.md 「確かめること」: only exit 0 gives every tier's name; otherwise no hooked git runs
        self.write(self.pc_file, "# auto:task の設定\n- notify: webhook\n- slack-webhook-env: PC_HOOK\n")
        self.write(self.repo_file, "# auto:task の設定\n- notify: webhook\n- slack-webhook-env: REPO_HOOK\n")
        found = self.resolve()
        self.assertEqual((found.returncode, sorted(self.output(found)["unset"])), (0, ["PC_HOOK", "REPO_HOOK"]))
        os.chmod(self.repo_file, 0)  # the repository's file holds a name, and cannot be read: its name is not known
        self.addCleanup(os.chmod, self.repo_file, 0o600)
        if os.access(self.repo_file, os.R_OK):
            self.skipTest("a file without permissions is read here (root)")
        result = self.resolve(ok=False)
        self.assertEqual((result.returncode, self.output(result)["unset"]), (10, ["PC_HOOK"]), "a list with a name missing, told by the exit")

    @runs(SETTINGS_CALL)
    def test_old_notify_values(self):  # 決めた方針「古い `--notify` の値」: an error that shows the new form, never the value
        old = "n0tintheoutput-team"  # a 0.1.0 channel: `slack:` before it would make it right
        for case, args, environment, text, error in (
            ("argument", (("--notify", "me"),), {}, None, "引数 --notify の値の形が合わない"),
            ("argument, a channel", (("--notify", old),), {}, None, "引数 --notify の値の形が合わない"),
            ("environment", (), {"AUTO_TASK_NOTIFY": old}, None, "環境変数 AUTO_TASK_NOTIFY の値の形が合わない"),
            ("environment, me", (), {"AUTO_TASK_NOTIFY": "me"}, None, "環境変数 AUTO_TASK_NOTIFY の値の形が合わない"),
            ("file", (), {}, f"# auto:task の設定\n- notify: {old}\n", "PC 全体の設定ファイル: 2 行目の notify の値の形が合わない"),
        ):
            with self.subTest(case=case):
                if text is not None:
                    self.write(self.pc_file, text)
                self.env.update(environment)
                try:
                    result = self.resolve(*args, ok=False)
                finally:
                    for name in environment:
                        del self.env[name]
                    if text is not None:
                        os.remove(self.pc_file)
                self.assertEqual(self.errors(result), [error + OLD_NOTIFY])
                self.assertNotIn("n0tintheoutput", result.stdout + result.stderr, "the value is not shown back")
                self.assertEqual(self.output(result)["values"], [], "not read as the new form: no notice")
        # a value no `slack:` would make right gets no such hint
        self.assertEqual(self.errors(self.resolve(("--notify", "Webhook"), ok=False)), ["引数 --notify の値の形が合わない"])

    @runs(SETTINGS_CALL)
    def test_a_group_left_undecided(self):  # 「出力」 `unusable`: errors that decide no group are a reason too, never null
        self.write(self.pc_file, "# auto:task の設定\n- notify: webhook\n- slack-webhook-env: PC_HOOK\n- max-new: 0\n")
        result = self.resolve(ok=False)
        self.assertEqual(self.output(result)["values"], [], "the group would come from the wrong file")
        self.assertEqual(self.output(result)["unusable"], UNDECIDED)
        self.env["AUTO_TASK_NOTIFY"] = "me"  # a wrong variable of the group beside a right argument
        try:
            self.assertEqual(self.output(self.resolve(("--slack-workspace", "Acme"), ok=False))["unusable"], UNDECIDED)
        finally:
            del self.env["AUTO_TASK_NOTIFY"]
        # a group decided above the error is checked as it is: usable, or not with its own reason
        self.assertIsNone(self.output(self.resolve(("--notify", "none"), ok=False))["unusable"])
        self.assertEqual(self.output(self.resolve(("--notify", "slack:me"), ok=False))["unusable"], NO_WORKSPACE)
        os.remove(self.pc_file)
        self.assertIsNone(self.output(self.resolve())["unusable"], "no error, no notice set: nothing to send")

    @runs(SETTINGS_CALL)
    def test_places_behind_links(self):  # 「出力」 `redirected`, 決めた方針「書く先の途中のリンク」: where it really goes, told
        def files(ok: bool | None = True) -> dict:
            return self.output(self.resolve(ok=ok))["files"]

        def real(path: str) -> str:
            return os.path.realpath(path)

        def clear() -> None:
            config = os.path.join(self.home, ".config")
            if os.path.islink(config):
                os.remove(config)
            shutil.rmtree(config, ignore_errors=True)

        kept = os.path.join(self.root, "dotfiles")
        for linked, parts in (("~/.config", (".config",)), ("ip-auto", (".config", "ip-auto")),
                              ("<host>", (".config", "ip-auto", HOST)), ("<owner>", (".config", "ip-auto", HOST, OWNER))):
            with self.subTest(linked=linked):
                clear()
                shutil.rmtree(kept, ignore_errors=True)
                place = os.path.join(self.home, *parts)
                os.makedirs(os.path.dirname(place), exist_ok=True)
                os.makedirs(kept)
                os.symlink(kept, place)
                found = files()
                pc_behind = len(parts) <= 2
                self.assertEqual(found["pc"], {"path": self.pc_file, "state": "redirected", "real": real(self.pc_file)} if pc_behind
                                 else {"path": self.pc_file, "state": "new"})
                self.assertEqual(found["repo"], {"path": self.repo_file, "state": "redirected", "real": real(self.repo_file)})
                self.assertTrue(found["repo"]["real"].startswith(real(kept) + os.sep), "the place the link leads to")
                # a file behind it: the fingerprint too, the one Step 6 checks
                self.write(self.repo_file, "# auto:task の設定\n")
                self.assertEqual(files()["repo"], {"path": self.repo_file, "state": "redirected", "real": real(self.repo_file),
                                                   "fingerprint": posix_cksum("# auto:task の設定\n".encode())})
        clear()
        # a file of more links than one: written there, every name of it would change
        self.write(self.pc_file, "# auto:task の設定\n- max-new: 2\n")
        other = os.path.join(self.root, "other-name.md")
        os.link(self.pc_file, other)
        self.assertEqual(files()["pc"], {"path": self.pc_file, "state": "redirected", "real": real(self.pc_file),
                                         "fingerprint": posix_cksum("# auto:task の設定\n- max-new: 2\n".encode()), "hardlink": True})
        self.assertEqual(self.values(self.resolve())["max-new"], ("PC 全体", "2"), "and it is read as before")
        os.remove(other)
        self.assertEqual(files()["pc"]["state"], "exists")
        # a file that is itself a link stays `linked`, behind a linked directory too
        os.makedirs(os.path.dirname(self.repo_file))
        os.symlink(self.pc_file, self.repo_file)
        self.assertEqual(files()["repo"], {"path": self.repo_file, "state": "linked"})

    @runs(SETTINGS_CALL)
    def test_a_jq_of_the_persons(self):  # notify.md 「Webhook」: the person's ~/.jq does not bend the checks, the hiding or the paths
        self.write(self.pc_file, "# auto:task の設定\n- notify: webhook\n- slack-webhook-env: PC_HOOK\n- pick: label:auto\n")
        self.write(self.repo_file, "# auto:task の設定\n- pick: see https://hooks.slack.com/services/T0/B0/n0tInTheOutput\n")
        plain = [self.resolve(options=("--lines",), ok=False), self.resolve(("--notify", "me"), ("--max-new", "0"), ok=False)]
        Path(self.home, ".jq").write_text("def test($re): false; def test($re; $flags): false; def gsub($a; $b): .; def gsub($a; $b; $f): .;\n"
                                          "def ascii_downcase: .; def sub($a; $b): .; def ltrimstr($x): .; def rtrimstr($x): .;\n", encoding="utf-8")
        bent = [self.resolve(options=("--lines",), ok=False), self.resolve(("--notify", "me"), ("--max-new", "0"), ok=False)]
        for before, after in zip(plain, bent):
            self.assertEqual((after.returncode, self.output(after)), (before.returncode, self.output(before)))
            self.assertNotIn("n0tInTheOutput", after.stdout + after.stderr, "a URL is hidden still")
        self.assertIn("リポジトリごとの設定ファイル: 2 行目の pick の値の形が合わない", self.errors(bent[0]))


# docs/specs/2026-12-11-auto-team.md 「引数」: auto:team's items, in its order
SPEC_TEAM_ITEMS = ["run", "scope", "notify", "slack-workspace", "slack-webhook-env", "github-account", "dry-run", "max-units", "max-failures",
                   "daily-units", "max-waiting", "lock-hours", "inbox", "trusted-bots"]
INBOX_URL = "https://claude.ai/artifact/aB3_x-9"  # a receiving box's page (inbox:setup)
CLOUD_ONE_UNIT = "run（{}）が cloud なのに、max-units（{}）が 2 以上（クラウドは1回に1つの作業単位だけ進める）"
RUN_MISSING = "run がどの段にも無い（必須の項目）"  # settings.md 「`auto:team` の項目の形」: run has no default
RUN = ("--run", "local")  # given beside the items a test is about, since run is required


@needs("bash", "git", "find", "cksum", "jq")
class SettingsTeamTest(SettingsRun):
    """settings.md's 「スクリプト」 with `--skill team` (docs/specs/2026-12-11-auto-team.md AC-7): ~/.config/ip-auto-team/'s two tiers,
    the heading `# auto:team の設定`, auto:team's items and the AUTO_TEAM_ variables, with auto:task's order, notice group and checks,
    and the shapes of auto:team's own items. No `--skill` and `--skill task` say what auto:task's script says (SettingsTest, as before)."""

    TEAM = ("--skill team",)

    def setUp(self):
        super().setUp()
        self.task_pc_file = self.pc_file
        self.base = os.path.join(self.home, ".config", "ip-auto-team")
        self.pc_file = os.path.join(self.base, "config.md")
        self.repo_file = os.path.join(self.base, HOST, OWNER, f"{REPO_NAME}.md")

    def team(self, *args: tuple[str, str], options: tuple[str, ...] = (), ok: bool | None = True) -> subprocess.CompletedProcess:
        return self.resolve(*args, options=self.TEAM + options, ok=ok)

    def team_values(self, result: subprocess.CompletedProcess) -> dict[str, tuple]:
        return self.values(result, TEAM_ITEMS)

    def test_the_items(self):  # the script's items are the table's, in its order, and the spec's; the variables are AUTO_TEAM_<名前>
        self.assertEqual(TEAM_ITEMS, SPEC_TEAM_ITEMS)
        self.assertEqual(list(TEAM_VARIABLES.values()), ["AUTO_TEAM_" + item.upper().replace("-", "_") for item in TEAM_ITEMS])

    @runs(SETTINGS_CALL)
    def test_its_own_place(self):  # ~/.config/ip-auto-team/ only: auto:task's files and variables are not read
        self.write(self.task_pc_file, "# auto:task の設定\n- notify: slack:team\n- slack-workspace: Acme\n")
        self.env.update(AUTO_TASK_NOTIFY="webhook", AUTO_TASK_GITHUB_ACCOUNT="octo")
        result = self.team(RUN)
        self.assertEqual(self.output(result)["read"], [])
        self.assertEqual(self.output(result)["files"], {"pc": {"path": self.pc_file, "state": "new"}, "repo": {"path": self.repo_file, "state": "new"}})
        found = self.team_values(result)
        self.assertEqual(found.pop("run"), ("引数", "local"))
        self.assertEqual(set(found.values()), {("既定", None)}, "nothing else given: the defaults (the skill's table says them)")
        # a file with auto:task's heading is no auto:team file
        self.write(self.pc_file, "# auto:task の設定\n- run: local\n")
        self.assertEqual(self.errors(self.team(ok=False)), ["PC 全体の設定ファイル: 1つ目の空でない行が見出しでない"])
        # no path from origin, and a repository's file under ip-auto-team: its own place is named
        os.remove(self.pc_file)
        self.write(self.repo_file, "# auto:team の設定\n- run: local\n")
        self.origin(None)
        self.assertEqual(self.errors(self.team(RUN, ok=False)), [OTHERS.replace("~/.config/ip-auto ", "~/.config/ip-auto-team ")])
        # and auto:task's script, as before, does not read auto:team's
        self.origin(f"{URL}.git")
        os.remove(self.task_pc_file)
        self.assertEqual(self.output(self.resolve())["read"], [])

    @runs(SETTINGS_CALL)
    def test_a_file_named_in_other_case(self):  # 「置き場所」 in ip-auto-team: either tier's file named in other case is an error, as auto:task's
        pc_cased = "PC 全体の設定ファイル: 大文字小文字だけが違う設定ファイルがある（パスは小文字にする）: "
        config = os.path.dirname(self.base)
        for parts, tier in ((("IP-Auto-Team", "config.md"), "pc"), (("ip-auto-team", "Config.md"), "pc"),
                            (("ip-auto-team", HOST, "Octo", f"{REPO_NAME}.md"), "repo"), (("IP-Auto-Team", HOST, OWNER, f"{REPO_NAME}.md"), "repo")):
            with self.subTest(parts=parts):
                cased = os.path.join(config, *parts)
                self.write(cased, "# auto:team の設定\n- notify: slack:dev\n- slack-workspace: Acme\n")
                try:
                    for options in ((), (f"--draft {tier} '{sq(cased)}'",)) + ((("--setup-pc",),) if tier == "pc" else ()):
                        result = self.team(RUN, options=options, ok=False)
                        self.assertEqual(self.errors(result), [(pc_cased if tier == "pc" else CASED) + self.shown(cased)])
                        self.assertEqual(self.output(result)["read"], [], "not read, on either kind of file system")
                        self.assertEqual(self.output(result)["values"], [], "nor the defaults used in its place")
                        self.assertEqual(self.output(result)["files"][tier], {"path": self.pc_file if tier == "pc" else self.repo_file,
                                                                             "state": "cased", "found": cased})
                finally:
                    shutil.rmtree(os.path.join(config, parts[0]))
        # names that only begin alike (auto:task's place in other case among them) are not looked into, and the lower-case files are read
        for parts in (("ip-auto-team-old", "config.md"), ("IP-Auto", "config.md"), ("ip-auto-team", "config.md.bak"),
                      ("ip-auto-team", HOST, OWNER, f"{REPO_NAME}-2.md"), ("ip-auto-team", HOST, "Octo-2", f"{REPO_NAME}.md"),
                      ("ip-auto-team", "other.example", OWNER, f"{REPO_NAME}.md")):
            self.write(os.path.join(config, *parts), "# auto:team の設定\n")
        self.write(self.pc_file, "# auto:team の設定\n- run: local\n- max-units: 3\n")
        self.assertEqual(self.team_values(self.team())["max-units"], ("PC 全体", "3"))
        self.write(self.repo_file, "# auto:team の設定\n- max-units: 2\n")
        self.assertEqual(self.team_values(self.team())["max-units"], ("リポジトリごと", "2"))

    @runs(SETTINGS_CALL)
    def test_places_that_cannot_be_read(self):  # 「置き場所」 in ip-auto-team: what cannot be entered or read is no "nothing there", as auto:task's
        self.write(self.pc_file, "# auto:team の設定\n- run: local\n- notify: webhook\n- slack-webhook-env: PC_HOOK\n")
        self.write(self.repo_file, "# auto:team の設定\n- notify: slack:dev\n- slack-workspace: Acme\n")
        places = {"ip-auto-team": self.base, "<host>": os.path.join(self.base, HOST), "<owner>": os.path.join(self.base, HOST, OWNER)}
        for name, place in places.items():
            for what in ("a broken link", "a file"):
                with self.subTest(place=name, what=what):
                    os.rename(place, place + ".kept")
                    if what == "a broken link":
                        os.symlink(os.path.join(self.root, "gone"), place)
                    else:
                        Path(place).write_text("", encoding="utf-8")
                    result = self.team(RUN, ok=False)
                    os.remove(place)
                    os.rename(place + ".kept", place)
                    tiers = ("リポジトリごと", "PC 全体") if name == "ip-auto-team" else ("リポジトリごと",)
                    self.assertEqual(self.errors(result), [f"{tier}の設定ファイル: {NOT_A_DIRECTORY}{self.shown(place)}" for tier in tiers])
                    self.assertEqual(self.output(result)["values"], [], "neither the PC's Webhook nor the defaults stand in for it")
        # the tier's own file as a broken link
        kept = self.repo_file + ".kept"
        os.rename(self.repo_file, kept)
        os.symlink(os.path.join(self.root, "gone.md"), self.repo_file)
        result = self.team(RUN, ok=False)
        os.remove(self.repo_file)
        os.rename(kept, self.repo_file)
        self.assertEqual(self.errors(result), [f"リポジトリごとの設定ファイル: {UNREADABLE}{self.shown(self.repo_file)}"])
        self.assertEqual(self.output(result)["read"], [self.shown(self.pc_file)], "only the readable file is read")

    @runs(SETTINGS_CALL)
    def test_directories_that_cannot_be_listed(self):  # the searches in ip-auto-team that fail are no "none there" either, as auto:task's
        if os.geteuid() == 0:
            self.skipTest("root は読む権限の無いディレクトリも読めるので、find が失敗しない")
        self.write(self.pc_file, "# auto:team の設定\n- run: local\n")
        # the lower-case <host> that can be passed through but not listed (0o300): a file named in other case in it is not known;
        # on a file system that tells case, also an upper-case one that cannot be opened at all, beside no lower-case one
        places = [(HOST, 0o300)] + ([(HOST.upper(), 0)] if tells_case(self.base) else [])
        for name, mode in places:
            with self.subTest(name=name, mode=oct(mode)):
                hidden = os.path.join(self.base, name)
                os.makedirs(hidden)
                os.chmod(hidden, mode)
                try:
                    result = self.team(ok=False)
                finally:
                    os.chmod(hidden, 0o700)
                    os.rmdir(hidden)
                self.assertEqual(self.errors(result), [UNCASED + "~/.config/ip-auto-team"])
                self.assertEqual(self.output(result)["files"]["repo"], {"path": self.repo_file, "state": "blocked"})
        # no path from origin, and a directory under ip-auto-team that cannot be listed: it may hide this repository's file
        hidden = os.path.join(self.base, HOST, OWNER)
        os.makedirs(hidden)
        os.chmod(hidden, 0)
        self.addCleanup(os.chmod, hidden, 0o700)
        self.origin(None)
        result = self.team(ok=False)
        self.assertEqual(self.errors(result), [UNSEARCHABLE.replace("~/.config/ip-auto ", "~/.config/ip-auto-team ")])
        self.assertEqual(self.output(result)["read"], [self.shown(self.pc_file)])

    @runs(SETTINGS_CALL)
    def test_the_order(self):  # AC-7: argument > environment > repository > PC > default, item by item; the notice group from one tier
        self.write(self.pc_file, "# auto:team の設定\n- run: local\n- notify: webhook\n- slack-webhook-env: PC_HOOK\n- max-units: 2\n"
                                 "- daily-units: 5\n- inbox: 決め事\n")
        self.write(self.repo_file, "# auto:team の設定\n- scope: ラベル backend の課題\n- notify: slack:dev\n- slack-workspace: Acme\n"
                                   "- max-units: 3\n- trusted-bots: renovate[bot]\n")
        self.env.update(AUTO_TEAM_DAILY_UNITS="7", AUTO_TEAM_DRY_RUN="off", AUTO_TEAM_SCOPE="")
        result = self.team(("--max-units", "4"), ("--inbox", INBOX_URL))
        self.assertEqual(self.output(result)["read"], [self.shown(self.repo_file), self.shown(self.pc_file)])
        self.assertEqual(self.team_values(result), {
            "run": ("PC 全体", "local"),
            "scope": ("リポジトリごと", "ラベル backend の課題"),  # an empty variable is no value
            "notify": ("リポジトリごと", "slack:dev"),
            "slack-workspace": ("リポジトリごと", "Acme"),
            "slack-webhook-env": ("既定", None),  # 「通知の組」: not from below the tier notify came from
            "github-account": ("既定", None),
            "dry-run": ("環境変数", "off"),
            "max-units": ("引数", "4"),
            "max-failures": ("既定", None),
            "daily-units": ("環境変数", "7"),
            "max-waiting": ("既定", None),
            "lock-hours": ("既定", None),
            "inbox": ("引数", INBOX_URL),
            "trusted-bots": ("リポジトリごと", "renovate[bot]"),
        })
        self.assertEqual(self.output(result)["unset"], ["PC_HOOK"], "every tier's name, used or not")
        # every item's variable is the table's name
        os.remove(self.repo_file)
        os.remove(self.pc_file)
        given = {"run": "cloud", "scope": "PROJ の課題", "notify": "webhook", "slack-workspace": "Acme", "slack-webhook-env": "TEAM_HOOK",
                 "github-account": "octo-cat", "dry-run": "on", "max-units": "1", "max-failures": "3", "daily-units": "20", "max-waiting": "10",
                 "lock-hours": "6", "inbox": "決め事", "trusted-bots": "dependabot,renovate[bot]"}
        self.env.update({TEAM_VARIABLES[item]: value for item, value in given.items()})
        self.assertEqual(self.team_values(self.team()), {item: ("環境変数", value) for item, value in given.items()})

    @runs(SETTINGS_CALL)
    def test_the_shapes_of_values(self):  # AC-7: run, dry-run, the counts and inbox, the same for an argument, a variable and a file
        counts = ("max-units", "max-failures", "daily-units", "max-waiting", "lock-hours")
        good = {"run": ("cloud", "local"), "dry-run": ("on", "off"), "inbox": ("決め事", "my inbox", "a" * 40, "受け箱-2", INBOX_URL),
                "scope": ("ラベル auto-team-x の課題",), **{item: ("1", "12") for item in counts}}
        # inbox's name: no spaces around it, and nothing unseen in it (a tab, a zero-width space, a right-to-left override)
        unseen = ("a\tb", "a\u200bb", "a\u202eb")
        bad = {"run": ("Cloud", "remote", "cloud local", ""), "dry-run": ("yes", "ON", "true"),
               "inbox": ("a" * 41, "two  spaces", "back`tick", "a<b", "a&b", "x://y", "http://claude.ai/artifact/abc", INBOX_URL + "/x",
                         "https://claude.ai/artifact/", "https://example.com/abc", "see " + INBOX_URL, " a", "a ", *unseen),
               "scope": ("see https://example.com/x",), **{item: ("0", "-1", "1.5", "01", "x") for item in counts}}
        for item, values in good.items():
            beside = () if item == "run" else (RUN,)
            for value in values:
                with self.subTest(good=item, value=value):
                    self.assertEqual(self.team_values(self.team(*beside, (f"--{item}", value)))[item], ("引数", value))
                    self.env[TEAM_VARIABLES[item]] = value
                    self.assertEqual(self.team_values(self.team(*beside))[item], ("環境変数", value))
                    del self.env[TEAM_VARIABLES[item]]
                    self.write(self.pc_file, f"# auto:team の設定\n- {item}: {value}\n")
                    self.assertEqual(self.team_values(self.team(*beside))[item], ("PC 全体", value))
                    os.remove(self.pc_file)
        for item, values in bad.items():
            beside = () if item == "run" else (RUN,)
            for value in values:
                with self.subTest(bad=item, value=value):
                    if value:  # an empty argument is no value of a variable or a file's line
                        self.env[TEAM_VARIABLES[item]] = value
                        self.assertEqual(self.errors(self.team(*beside, ok=False)), [f"環境変数 {TEAM_VARIABLES[item]} の値の形が合わない"])
                        del self.env[TEAM_VARIABLES[item]]
                    if value and value == value.strip(" \t"):  # a file's line drops the spaces around its value: only what is inside is its own
                        self.write(self.pc_file, f"# auto:team の設定\n- {item}: {value}\n")
                        self.assertEqual(self.errors(self.team(*beside, ok=False)), [f"PC 全体の設定ファイル: 2 行目の {item} の値の形が合わない"])
                        os.remove(self.pc_file)
                    result = self.team(*beside, (f"--{item}", value), ok=False)
                    self.assertEqual(self.errors(result), [f"引数 --{item} の値の形が合わない"])
                    # with an error, only the notice group (settings.md 「出力」 `values`), so the run does not go on
                    self.assertEqual([row["item"] for row in self.output(result)["values"]], GROUP)
        self.assertTrue(all(value == value.strip(" \t") for value in unseen), "the unseen characters are checked in a file too")

    @runs(SETTINGS_CALL)
    def test_names_of_either_skills_variables(self):  # settings.md 「値の確かめ」: as auto:task's (SettingsTest), and auto:task's names too
        # the variable that holds the Webhook's URL is never a setting variable of either skill: with auto:task on the same PC,
        # AUTO_TASK_NOTIFY holding auto:team's URL would stop auto:task on every run (a URL-like value), and the other way round
        for name in SETTING_NAMES:
            with self.subTest(name=name):
                result = self.team(RUN, ("--notify", "webhook"), ("--slack-webhook-env", name), ok=False)
                self.assertEqual(self.errors(result), [f"引数 --slack-webhook-env の値の形が合わない{NOT_A_HOOK}"])
                self.assertEqual(self.output(result)["unset"], [], "never a name to take out")
                self.env[TEAM_VARIABLES["slack-webhook-env"]] = name
                self.assertEqual(self.errors(self.team(RUN, ("--notify", "webhook"), ok=False)),
                                 [f"環境変数 {TEAM_VARIABLES['slack-webhook-env']} の値の形が合わない{NOT_A_HOOK}"])
                del self.env[TEAM_VARIABLES["slack-webhook-env"]]
                self.write(self.pc_file, f"# auto:team の設定\n- notify: webhook\n- slack-webhook-env: {name}\n")
                try:
                    self.assertEqual(self.errors(self.team(RUN, ok=False)),
                                     [f"PC 全体の設定ファイル: 3 行目の slack-webhook-env の値の形が合わない{NOT_A_HOOK}"])
                finally:
                    os.remove(self.pc_file)
        # a name that only has one of them inside is the person's own
        for name in ("MY_AUTO_TASK_HOOK", "SLACK_AUTO_TEAM", "AUTO_TASKS_HOOK", "AUTO_TEAMS"):
            with self.subTest(name=name):
                self.assertEqual(self.output(self.team(RUN, ("--notify", "webhook"), ("--slack-webhook-env", name), ok=None))["unset"], [name])

    @runs(SETTINGS_CALL)
    def test_run_is_required(self):  # settings.md 「`auto:team` の項目の形」: no tier has run, an error as any other (the group only, exit 10)
        result = self.team(ok=False)
        self.assertEqual(self.errors(result), [RUN_MISSING])
        self.assertEqual([row["item"] for row in self.output(result)["values"]], GROUP, "the notice group only: no run with them")
        self.env["TEAM_HOOK"] = "https://hooks.slack.com/services/T0/B0/n0tInTheOutput"
        result = self.team(("--notify", "webhook"), ("--slack-webhook-env", "TEAM_HOOK"), ok=False)
        self.assertEqual(self.errors(result), [RUN_MISSING])
        self.assertEqual(self.values(result, GROUP), {"notify": ("引数", "webhook"), "slack-workspace": ("既定", None),
                                                      "slack-webhook-env": ("引数", "TEAM_HOOK")})
        self.assertIsNone(self.output(result)["unusable"])
        self.assertNotIn("n0tInTheOutput", result.stdout)
        # from any tier, it is there
        self.write(self.repo_file, "# auto:team の設定\n- run: cloud\n")
        self.assertEqual(self.team_values(self.team())["run"], ("リポジトリごと", "cloud"))
        os.remove(self.repo_file)
        self.write(self.pc_file, "# auto:team の設定\n- run: local\n")
        self.assertEqual(self.team_values(self.team())["run"], ("PC 全体", "local"))
        os.remove(self.pc_file)
        self.env["AUTO_TEAM_RUN"] = "local"
        self.assertEqual(self.team_values(self.team())["run"], ("環境変数", "local"))
        del self.env["AUTO_TEAM_RUN"]
        self.assertEqual(self.team_values(self.team(("--run", "cloud")))["run"], ("引数", "cloud"))
        # auto:task has no required item: nothing given is no error, as before
        self.assertEqual(self.output(self.resolve())["errors"], [])

    @runs(SETTINGS_CALL)
    def test_what_is_left_to_the_run(self):  # --no-required: auto:team-setup shows and checks settings that leave run to the arguments
        self.write(self.pc_file, "# auto:team の設定\n- dry-run: off\n- max-units: 2\n")
        result = self.team(options=("--no-required", "--lines"))
        self.assertEqual(self.output(result)["errors"], [])
        found = self.team_values(result)
        self.assertEqual((found["run"], found["dry-run"]), (("既定", None), ("PC 全体", "off")), "every item, with run not given")
        draft = os.path.join(self.tmp, "draft.md")
        Path(draft).write_text("# auto:team の設定\n- dry-run: on\n", encoding="utf-8")
        self.assertEqual(self.team_values(self.team(options=("--no-required", f"--draft pc '{sq(draft)}'")))["dry-run"], ("PC 全体", "on"))
        # only the required check is left out: the other errors stay, and so does the check across the items
        self.assertEqual(self.errors(self.team(("--dry-run", "yes"), options=("--no-required",), ok=False)), ["引数 --dry-run の値の形が合わない"])
        self.assertEqual(self.errors(self.team(("--run", "cloud"), options=("--no-required",), ok=False)),
                         [CLOUD_ONE_UNIT.format("引数", "PC 全体")])
        # auto:task has nothing required: the same with or without it
        plain, left = self.resolve(ok=None), self.resolve(options=("--no-required",), ok=None)
        self.assertEqual((left.returncode, left.stdout, left.stderr), (plain.returncode, plain.stdout, plain.stderr))

    @runs(SETTINGS_CALL)
    def test_only_inbox_keeps_a_url(self):  # 「URL らしい値」: the receiving box's URL in another item is hidden and refused like any URL
        self.write(self.pc_file, "# auto:team の設定\n- run: local\n- scope: https://claude.ai/artifact/x\n")
        result = self.team(options=("--lines",), ok=False)
        self.assertEqual(self.output(result)["lines"], {"pc": ["# auto:team の設定", "- run: local", "- scope: <URL らしい値を伏せた>"]})
        self.assertEqual(self.errors(result), ["PC 全体の設定ファイル: 3 行目の scope の値の形が合わない"])
        self.assertNotIn("claude.ai/artifact", result.stdout)
        # in inbox too, only a value that is all of a receiving box's URL is kept: a Webhook's URL, or a box's URL with more, is hidden
        for value in ("https://hooks.slack.com/services/T0/B0/n0tInTheOutput", INBOX_URL + "/x", "see " + INBOX_URL):
            with self.subTest(inbox=value):
                self.write(self.pc_file, f"# auto:team の設定\n- run: local\n- inbox: {value}\n")
                result = self.team(options=("--lines",), ok=False)
                self.assertEqual(self.output(result)["lines"], {"pc": ["# auto:team の設定", "- run: local", "- inbox: <URL らしい値を伏せた>"]})
                self.assertEqual(self.errors(result), ["PC 全体の設定ファイル: 3 行目の inbox の値の形が合わない"])
                for part in ("hooks.slack.com", "n0tInTheOutput", "claude.ai"):
                    self.assertNotIn(part, result.stdout)

    @runs(SETTINGS_CALL)
    def test_the_cloud_takes_one_unit(self):  # AC-7: `run` cloud with `max-units` 2 or more is an error naming both places, not values
        self.write(self.pc_file, "# auto:team の設定\n- run: cloud\n")
        self.write(self.repo_file, "# auto:team の設定\n- max-units: 2\n")
        for given, env, expected in (
            ((), {}, [CLOUD_ONE_UNIT.format("PC 全体", "リポジトリごと")]),
            ((("--run", "cloud"),), {"AUTO_TEAM_MAX_UNITS": "30"}, [CLOUD_ONE_UNIT.format("引数", "環境変数")]),
            ((("--max-units", "1"),), {}, []),
            ((("--run", "local"),), {}, []),
            ((("--max-units", "0"),), {}, ["引数 --max-units の値の形が合わない"]),  # a wrong count is its own error only
            ((("--run", "Cloud"),), {}, ["引数 --run の値の形が合わない"]),
        ):
            with self.subTest(given=given, env=env):
                self.env.update(env)
                result = self.team(*given, ok=None)
                for name in env:
                    del self.env[name]
                if expected:
                    self.assertEqual(self.errors(result), expected)
                    self.assertEqual([row["item"] for row in self.output(result)["values"]], GROUP, "the notice group only: no run with them")
                    self.assertNotIn("30", "".join(self.errors(result)))
                else:
                    self.assertEqual(result.returncode, 0)
                    self.assertEqual(self.output(result)["errors"], [])
        os.remove(self.repo_file)
        self.assertEqual(self.team_values(self.team())["max-units"], ("既定", None), "cloud, and the default of one unit: no error")

    @runs(SETTINGS_CALL)
    def test_what_auto_team_setup_adds(self):  # --lines keeps the receiving box's URL only; --draft and --setup-pc as auto:setup's
        hook = "https://hooks.slack.com/services/T0/B0/n0tInTheOutput"
        self.write(self.pc_file, f"# auto:team の設定\n- run: local\n- inbox: {INBOX_URL}\n- scope: {hook}\n- notify: none\n")
        result = self.team(options=("--lines",), ok=False)
        self.assertEqual(self.output(result)["lines"], {"pc": ["# auto:team の設定", "- run: local", f"- inbox: {INBOX_URL}",
                                                               "- scope: <URL らしい値を伏せた>", "- notify: none"]})
        self.assertEqual(self.errors(result), ["PC 全体の設定ファイル: 4 行目の scope の値の形が合わない"])
        self.assertNotIn("n0tInTheOutput", result.stdout)
        draft = os.path.join(self.tmp, "draft.md")
        Path(draft).write_text("# auto:team の設定\n- run: cloud\n- dry-run: off\n", encoding="utf-8")
        for options in ((f"--draft pc '{sq(draft)}'",), ("--setup-pc", f"--draft pc '{sq(draft)}'")):
            with self.subTest(options=options):
                found = self.team_values(self.team(options=options))
                self.assertEqual((found["run"], found["dry-run"]), (("PC 全体", "cloud"), ("PC 全体", "off")))
        Path(draft).write_text("# auto:task の設定\n- run: cloud\n", encoding="utf-8")
        self.assertEqual(self.errors(self.team(options=(f"--draft pc '{sq(draft)}'",), ok=False)),
                         ["PC 全体の設定ファイル: 1つ目の空でない行が見出しでない"])

    @runs(SETTINGS_CALL)
    def test_auto_task_as_before(self):  # AC-7: `--skill task` says what no `--skill` says, byte for byte
        self.write(self.task_pc_file, "# auto:task の設定\n- notify: webhook\n- slack-webhook-env: PC_HOOK\n- max-new: 2\n")
        self.write(self.pc_file, "# auto:team の設定\n- run: cloud\n")
        for args, options in (((), ()), ((("--max-new", "0"),), ()), ((), ("--lines",)), ((("--run", "cloud"),), ()),
                              ((("--slack-webhook-env", "AUTO_TEAM_HOOK"),), ())):
            with self.subTest(args=args, options=options):
                plain = self.resolve(*args, options=options, ok=None)
                task = self.resolve(*args, options=("--skill task",) + options, ok=None)
                self.assertEqual((task.returncode, task.stdout, task.stderr), (plain.returncode, plain.stdout, plain.stderr))
        self.assertEqual(self.values(self.resolve(options=("--skill task",)))["max-new"], ("PC 全体", "2"))
        self.assertEqual(self.errors(self.resolve(("--run", "cloud"), ok=False)), ["引数 --run は知らない引数"], "auto:team's items are not auto:task's")

    @runs(SETTINGS_CALL)
    def test_a_wrong_skill(self):  # only task and team; a wrong call says so on stderr with exit 2, and no JSON
        for tail in (" --skill other --", " --skill TEAM --", " --skill", " --skill team --skill --"):
            with self.subTest(tail=tail):
                result = self.resolve(tail=tail, ok=False)
                self.assertEqual((result.returncode, result.stdout), (2, ""))
                self.assertRegex(result.stderr, r"^settings\.sh: --skill")


class Receiver(http.server.BaseHTTPRequestHandler):
    """A Webhook's receiver on this machine: it records each request and answers with the server's `status`, or, when that is
    a list, with its statuses in turn (the last one for every request after)."""

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.server.received.append({"path": self.path, "type": self.headers.get("Content-Type"), "body": body.decode("utf-8")})
        statuses = self.server.status if isinstance(self.server.status, list) else [self.server.status]
        self.send_response(statuses.pop(0) if len(statuses) > 1 else statuses[0])
        # the body's length, so curl does not read to the end of the connection: Python closes it with no TLS close_notify,
        # which curl with OpenSSL 3.5 (Alpine's) takes for an error
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *args):
        pass


class TlsServer(http.server.ThreadingHTTPServer):
    """The receiver over HTTPS (notify.md sends with `--proto '=https'`), with a certificate for hooks.slack.com and 127.0.0.1
    that only the tests' curl trusts (CURL_CA_BUNDLE). A handshake a test makes fail is no error to print."""

    def handle_error(self, request, client_address):
        pass


WEBHOOK_HOST = "hooks.slack.com"
CERTIFICATE_CONFIG = f"""[req]
distinguished_name = dn
x509_extensions = ext
prompt = no
[dn]
CN = {WEBHOOK_HOST}
[ext]
subjectAltName = DNS:{WEBHOOK_HOST}, IP:127.0.0.1
basicConstraints = critical,CA:TRUE
keyUsage = critical,digitalSignature,keyCertSign
extendedKeyUsage = serverAuth
"""


def bare_zsh(case: unittest.TestCase, env: dict[str, str]) -> None:
    """Skip the subtest it is called in when there is no zsh."""
    if shutil.which("zsh", path=env["PATH"]) is None:
        case.skipTest("zsh が無い")


@needs("bash", "jq", "curl", "grep", "openssl")
class NotifyTest(DocCase):
    """notify.md's 「Webhook」 (docs/specs/2026-12-10-auto-setup.md AC-6, AC-16): the body made with jq, and the command that checks
    the value's form and only then sends, run as written through bash and through a bare zsh. The value is an Incoming
    Webhook's URL that only the environment variable holds; curl, after a recorder of its arguments (what `ps` would show),
    connects for hooks.slack.com to an HTTPS receiver on this machine (the recorder adds `--connect-to` after the command's own
    arguments: it stands in for the name's address). A `.curlrc` in HOME must not be read, and nothing goes out when the
    variable is missing or empty. The environment is only what sending needs (`allowed`)."""

    SECRET = "B0AUTO/n0tInAnyOutput"
    URL = f"https://{WEBHOOK_HOST}/services/T0AUTO/{SECRET}"

    @classmethod
    def setUpClass(cls):
        cls.certificates = tempfile.mkdtemp()
        config = os.path.join(cls.certificates, "openssl.cnf")
        Path(config).write_text(CERTIFICATE_CONFIG, encoding="utf-8")
        cls.cert, cls.key = os.path.join(cls.certificates, "cert.pem"), os.path.join(cls.certificates, "key.pem")
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-config", config,
                        "-keyout", cls.key, "-out", cls.cert], check=True, capture_output=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.certificates, True)

    def setUp(self):
        super().setUp()
        self.env = allowed(self.env)
        self.server = self.serve()
        self.env["CURL_CA_BUNDLE"] = self.cert
        # curl as the documents run it, after a recorder of its arguments
        self.arguments = os.path.join(self.root, "curl-arguments")
        self.recorder = os.path.join(self.root, "curl-bin")
        os.makedirs(self.recorder)
        self.route()
        self.env["PATH"] = self.recorder + os.pathsep + self.env["PATH"]
        # a `.curlrc` that would show the request and send to another path, were it read (HOME is also XDG_CONFIG_HOME here)
        Path(self.env["HOME"], ".curlrc").write_text(
            f'verbose\nurl = "https://127.0.0.1:{self.server.server_port}/curlrc/T0AUTO/{self.SECRET}"\n', encoding="utf-8")
        self.text = os.path.join(self.tmp, "notice.txt")
        self.body = os.path.join(self.tmp, "body.json")

    def serve(self, port: int = 0) -> TlsServer:
        """A receiver over HTTPS on this machine (on `port`, or on a free one), answering 200 until told otherwise."""
        server = TlsServer(("127.0.0.1", port), Receiver)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(self.cert, self.key)
        server.socket = context.wrap_socket(server.socket, server_side=True)
        server.received, server.status = [], 200
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def route(self, plain: int | None = None) -> None:
        """The recorder: it writes down curl's arguments, then runs curl with them, hooks.slack.com's HTTPS (and its plain HTTP,
        when `plain` is given) going to the receivers on this machine."""
        targets = [f"{WEBHOOK_HOST}:443:127.0.0.1:{self.server.server_port}"] + ([f"{WEBHOOK_HOST}:80:127.0.0.1:{plain}"] if plain else [])
        Path(self.recorder, "curl").write_text(f'#!/bin/sh\nprintf \'%s\\n\' "$*" >> {shlex.quote(self.arguments)}\n'
                                               f'exec {shlex.quote(shutil.which("curl"))} "$@"'
                                               + "".join(f" --connect-to {target}" for target in targets) + "\n", encoding="utf-8")
        os.chmod(os.path.join(self.recorder, "curl"), 0o755)

    def called(self) -> str:
        return Path(self.arguments).read_text(encoding="utf-8") if os.path.exists(self.arguments) else ""

    def make_body(self, text: str) -> dict:
        Path(self.text).write_text(text, encoding="utf-8")
        self.sh(NOTIFY_BODY, {"通知の文のファイル": sq(self.text), "本文のファイル": sq(self.body)})
        return json.loads(Path(self.body).read_text(encoding="utf-8"))

    def send(self, name: str, ok: bool, shell: str = "bash") -> subprocess.CompletedProcess:
        before = self.called()
        result = self.sh(NOTIFY_SEND, {"本文のファイル": sq(self.body), "環境変数の名前": name}, ok=ok, shell=shell)
        for output in (result.stdout, result.stderr):  # curl may name the host; the path is the key
            self.assertNotIn(self.SECRET, output)
            self.assertNotIn("T0AUTO", output)
        self.assertNotIn("> POST", result.stderr, "no `verbose` from a .curlrc")
        called = self.called()[len(before):]
        self.assertNotIn("T0AUTO", called, "the URL is never one of curl's arguments")
        self.assertNotIn("://", called)
        return result

    @runs(NOTIFY_BODY, NOTIFY_SEND)
    def test_the_text_arrives(self):  # AC-6: {"text": <the notice>} as JSON, and `200` when it went through
        body = self.make_body("[auto:task] octo/hello-world\n止めた: #12 <!channel> & <https://x.example|x>\n")
        # 「外の文」: Slack reads &, < and > as markup, so a mention or a link from the text outside becomes plain text
        self.assertEqual(body, {"text": "[auto:task] octo/hello-world\n止めた: #12 &lt;!channel&gt; &amp; &lt;https://x.example|x&gt;"})
        self.env["SLACK_WEBHOOK_TEAM"] = self.URL
        for shell in ("bash", "zsh"):  # a bare zsh takes an unquoted `=https` for a command's path: the command quotes it
            with self.subTest(shell=shell):
                if shell == "zsh":
                    bare_zsh(self, self.env)
                count = len(self.server.received)
                self.assertEqual(self.send("SLACK_WEBHOOK_TEAM", ok=True, shell=shell).stdout, "200\n")
                self.assertEqual(self.server.received[count:], [{"path": f"/services/T0AUTO/{self.SECRET}", "type": "application/json",
                                                                 "body": Path(self.body).read_text(encoding="utf-8")}],
                                 "one request, not the .curlrc's")
                self.assertEqual(json.loads(self.server.received[-1]["body"]), body)
        self.assertTrue(self.called(), "curl was run")
        self.env["MY_TEAM_HOOK"] = self.URL  # slack-webhook-env names another variable
        del self.env["SLACK_WEBHOOK_TEAM"]
        count = len(self.server.received)
        self.assertEqual(self.send("MY_TEAM_HOOK", ok=True).stdout, "200\n")
        self.assertEqual(len(self.server.received), count + 1)

    @runs(NOTIFY_BODY, NOTIFY_SEND)
    def test_a_missing_or_empty_variable_sends_nothing(self):  # AC-6: the failure shows, and nothing reaches the receiver
        self.make_body("[auto:task] octo/hello-world\n")
        for shell in ("bash", "zsh"):
            for value in (None, ""):
                with self.subTest(shell=shell, value=value):
                    if shell == "zsh":
                        bare_zsh(self, self.env)
                    self.env.pop("SLACK_WEBHOOK_TEAM", None)
                    if value is not None:
                        self.env["SLACK_WEBHOOK_TEAM"] = value
                    before = self.called()
                    result = self.send("SLACK_WEBHOOK_TEAM", ok=False, shell=shell)
                    # the check fails, so nothing is printed: no status, which tells it from a failure of sending
                    self.assertEqual((result.returncode, result.stdout, result.stderr), (1, "", ""))
                    self.assertEqual(self.called(), before, "curl is not even run")
                    self.assertEqual(self.server.received, [], "and no .curlrc's URL is sent to instead")

    @runs(NOTIFY_BODY, NOTIFY_SEND)
    def test_a_refusal_is_not_sent(self):  # a status the receiver refuses with, plain HTTP, and a receiver that is gone fail
        self.make_body("[auto:task] octo/hello-world\n")
        self.env["SLACK_WEBHOOK_TEAM"] = self.URL
        self.server.status = 404  # a refusal that is no passing failure is not sent again
        self.assertEqual(self.send("SLACK_WEBHOOK_TEAM", ok=False).stdout, "404\n", "a failure of sending shows its status")
        self.assertEqual(len(self.server.received), 1, "sent once")
        # a passing failure (503: the receiver is busy) is sent again, and the notice arrives; the status printed is the last one's
        self.server.status = [503, 200]
        self.assertEqual(self.send("SLACK_WEBHOOK_TEAM", ok=True).stdout, "200\n")
        self.assertEqual(len(self.server.received), 3)
        self.server.status = 200
        plain = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Receiver)  # a receiver that would take plain HTTP
        plain.received, plain.status = [], 200
        threading.Thread(target=plain.serve_forever, daemon=True).start()
        self.addCleanup(plain.server_close)
        self.addCleanup(plain.shutdown)
        self.route(plain=plain.server_port)
        self.env["SLACK_WEBHOOK_TEAM"] = f"http://{WEBHOOK_HOST}/services/T0AUTO/{self.SECRET}"
        self.assertEqual(self.send("SLACK_WEBHOOK_TEAM", ok=False).stdout, "", "not the form, so not sent: never over plain HTTP")
        self.assertEqual(plain.received, [], "nothing went out unencrypted")
        del self.env["CURL_CA_BUNDLE"]
        self.env["SLACK_WEBHOOK_TEAM"] = self.URL
        self.send("SLACK_WEBHOOK_TEAM", ok=False)  # a certificate curl does not trust
        self.assertEqual(len(self.server.received), 3, "only the three sent with a status reached it")
        self.server.shutdown()
        self.server.server_close()
        self.env["CURL_CA_BUNDLE"] = self.cert
        # a refused connection is sent again too: a receiver back within the first wait (curl waits a second) gets the notice
        port, back = self.server.server_port, []
        timer = threading.Timer(0.3, lambda: back.append(self.serve(port)))
        timer.start()
        self.addCleanup(timer.cancel)
        self.assertEqual(self.send("SLACK_WEBHOOK_TEAM", ok=True).stdout, "200\n")
        timer.join()
        self.assertEqual(len(back[0].received), 1, "it arrived, once")
        back[0].shutdown()
        back[0].server_close()
        self.assertEqual(self.send("SLACK_WEBHOOK_TEAM", ok=False).stdout, "000\n", "a receiver that is gone, after every try")


class NotifyTextTest(DocCase):
    """notify.md, what needs neither curl nor a receiver (docs/specs/2026-12-10-auto-setup.md AC-16): the connector's text with
    what Slack would read as a mention or a link made plain, and the sending command's check of the value's form, run with a
    stand-in for curl that only writes down that it ran and the configuration it was given on stdin."""

    @needs("bash", "jq")
    @runs(NOTIFY_CONNECTOR)
    def test_the_connectors_text(self):  # 「外の文」: what Slack would read as a mention or a link, made full-width
        text = os.path.join(self.tmp, "notice.txt")
        Path(text).write_text("[auto:task] octo/hello-world\n止めた: <!channel> @here [見て](https://x.example) <https://x.example|x>\n",
                              encoding="utf-8")
        result = self.sh(NOTIFY_CONNECTOR, {"通知の文のファイル": sq(text)})
        self.assertEqual(result.stdout, "［auto:task］ octo/hello-world\n止めた: ＜!channel＞ ＠here ［見て］(https://x.example) ＜https://x.example|x＞\n")

    @needs("bash", "jq")
    @runs(NOTIFY_CONNECTOR, NOTIFY_BODY)
    def test_a_jq_of_the_persons(self):  # 「Webhook」: a ~/.jq that redefines gsub does not leave a mention or a link in the text
        Path(self.env["HOME"], ".jq").write_text("def gsub($a; $b): .; def gsub($a; $b; $f): .; def rtrimstr($x): .;\n", encoding="utf-8")
        text, body = os.path.join(self.tmp, "notice.txt"), os.path.join(self.tmp, "body.json")
        Path(text).write_text("止めた: <!channel> @here [見て] & <https://x.example|x>\n", encoding="utf-8")
        self.assertEqual(self.sh(NOTIFY_CONNECTOR, {"通知の文のファイル": sq(text)}).stdout, "止めた: ＜!channel＞ ＠here ［見て］ & ＜https://x.example|x＞\n")
        self.sh(NOTIFY_BODY, {"通知の文のファイル": sq(text), "本文のファイル": sq(body)})
        self.assertEqual(json.loads(Path(body).read_text(encoding="utf-8")),
                         {"text": "止めた: &lt;!channel&gt; @here [見て] &amp; &lt;https://x.example|x&gt;"})

    @needs("bash", "zsh", "jq")
    @runs(NOTIFY_BODY)
    def test_a_shell_with_noclobber(self):  # the body file is made by mktemp first, so `>` would fail in a shell with noclobber
        text, body = os.path.join(self.tmp, "notice.txt"), os.path.join(self.tmp, "body.json")
        Path(text).write_text("止めた\n", encoding="utf-8")
        for shell in ("bash", "zsh"):
            with self.subTest(shell=shell):
                Path(body).write_text("", encoding="utf-8")  # as mktemp leaves it
                table = {"通知の文のファイル": sq(text), "本文のファイル": sq(body)}
                if shell == "bash":
                    self.sh(NOTIFY_BODY, table, aliases="set -o noclobber")
                else:
                    line = fill(NOTIFY_BODY[1], table)
                    subprocess.run(["zsh", "-f", "-o", "noclobber", "-c", line], env=self.env, check=True, capture_output=True, timeout=60)
                    self._ran.add(NOTIFY_BODY)
                self.assertEqual(json.loads(Path(body).read_text(encoding="utf-8")), {"text": "止めた"})

    @needs("bash", "grep")
    @runs(NOTIFY_SEND)
    def test_the_form_of_the_value(self):  # only an Incoming Webhook's URL is sent, and nothing of another value is shown
        stand_in = os.path.join(self.root, "curl-bin")
        config, ran = os.path.join(self.root, "curl-config"), os.path.join(self.root, "curl-ran")
        os.makedirs(stand_in)
        Path(stand_in, "curl").write_text(f"#!/bin/sh\ncat > {shlex.quote(config)}\necho ran >> {shlex.quote(ran)}\necho 200\n", encoding="utf-8")
        os.chmod(os.path.join(stand_in, "curl"), 0o755)
        self.env = allowed(self.env)
        self.env["PATH"] = stand_in + os.pathsep + self.env["PATH"]
        body = os.path.join(self.tmp, "body.json")
        Path(body).write_text('{"text": "x"}', encoding="utf-8")
        good = ["https://hooks.slack.com/services/T0123ABC/B0456DEF/abcDEF123xyz"]
        bad = [None, "", "http://hooks.slack.com/services/T0/B0/abc", "https://hooks.slack.com/workflows/T0/A0/1/abc",
               "https://hooks.slack.com.example/services/T0/B0/abc", "https://hooks.slack.com/services/T0/B0/abc\nverbose",
               # a `"` and a line end would add a line of curl's configuration, were the value sent unchecked
               'https://hooks.slack.com/services/T0/B0/abc"\noutput = "n0tInAnyOutput', 'https://hooks.slack.com/services/T0/B0/abc"',
               " https://hooks.slack.com/services/T0/B0/abc", "ghp_n0tInAnyOutput", "https://127.0.0.1:8443/services/T0/B0/abc"]
        # the person's settings do not change the check: grep's (GREP_OPTIONS, which macOS's grep reads), the locale, and shell
        # functions named grep or jq (Claude Code's shell keeps the person's; `env` runs the jq on PATH)
        persons = ((None, None), ("GREP_OPTIONS", "-v"), ("GREP_OPTIONS", "--color=always"), ("LC_ALL", "tr_TR.UTF-8"),
                   ("function", "grep() { return 0; }"), ("function", "jq() { echo true; }"))
        plain = dict(self.env)
        for shell in ("bash", "zsh"):
            for person, setting in persons:
                if person == "function" and shell == "zsh":
                    continue  # a bare zsh is given no definitions before the command
                for value in good + bad:
                    with self.subTest(shell=shell, person=person, setting=setting, value=value):
                        self.env = dict(plain)
                        if person not in (None, "function"):
                            self.env[person] = setting
                        if shell == "zsh":
                            bare_zsh(self, self.env)
                        if value is not None:
                            self.env["SLACK_WEBHOOK_TEAM"] = value
                        for path in (config, ran):
                            if os.path.exists(path):
                                os.remove(path)
                        result = self.sh(NOTIFY_SEND, {"本文のファイル": sq(body), "環境変数の名前": "SLACK_WEBHOOK_TEAM"}, ok=value in good,
                                         shell=shell, aliases=setting if person == "function" else None)
                        self.check_sent(result, value in good, value, config, ran)

    def check_sent(self, result: subprocess.CompletedProcess, sent: bool, value: str | None, config: str, ran: str) -> None:
        if sent:
            self.assertEqual(result.stdout, "200\n")
            self.assertEqual(Path(config).read_text(encoding="utf-8"), f'url = "{value}"\n', "the URL goes to curl on stdin")
        else:
            self.assertEqual((result.stdout, result.stderr), ("", ""), "the value is never shown")
            self.assertFalse(os.path.exists(ran), "nothing is sent unless the check passes")


@needs("bash")
class SetupWriteTest(DocCase):
    """setup/SKILL.md's Step 6 (docs/specs/2026-12-10-auto-setup.md AC-11): a new file is 600 and a new directory 700, whatever
    the caller's umask; a file and a directory that are there keep theirs; the draft is gone after; and the person's aliases
    (`cp -i`, `rm -i`) neither stop the overwrite of a file that is there nor keep the draft. Each command checks right before it
    puts the file in place: the new one that no file has appeared, the update that the file is no link and still has the
    fingerprint Step 1 kept; otherwise nothing is written, the draft is kept, and no temporary file is left. The paths are the
    ones the script gives in `files` (SetupFlowTest runs the two together)."""

    ALIASES = "alias cp='cp -i' rm='rm -i' mv='mv -i' ln='ln -s' mkdir='mkdir -v' dirname='dirname -z' cat='cat -n' cksum='cksum -o 3'"
    TEXT = "# auto:task の設定\n\n- notify: webhook\n"
    OLD = "# auto:task の設定\n- notify: none\n"
    PLACES = ((".config", "ip-auto", "config.md"), (".config", "ip-auto", HOST, OWNER, f"{REPO_NAME}.md"))

    def setUp(self):
        super().setUp()
        self.home = self.env["HOME"]
        self.draft = os.path.join(self.tmp, "draft.md")
        before = os.umask(0o022)  # an open umask, so only the command's own keeps others out
        self.addCleanup(os.umask, before)

    def table(self, parts: tuple[str, ...], fingerprint: str | None = None) -> dict[str, str]:
        found = {"下書きのファイル": sq(self.draft), "書く先のパス": sq(os.path.join(self.home, *parts))}
        return found if fingerprint is None else {**found, "指紋": sq(fingerprint)}

    def mode(self, *parts: str) -> int:
        return os.stat(os.path.join(self.home, *parts)).st_mode & 0o777

    def draw(self) -> None:
        Path(self.draft).write_text(self.TEXT, encoding="utf-8")

    def nothing_left(self, parts: tuple[str, ...]) -> None:
        """No temporary file of the command (nor the third's copy of what was there) is left beside the place."""
        self.assertFalse(os.path.lexists(os.path.join(self.home, *parts) + ".auto-setup"))
        self.assertFalse(os.path.lexists(os.path.join(self.home, *parts) + ".auto-setup-old"))

    @runs(SETUP_WRITE)
    def test_new_ones_are_private(self):
        for parts in self.PLACES:
            self.draw()
            self.sh(SETUP_WRITE, self.table(parts), aliases=self.ALIASES)
            self.assertFalse(os.path.exists(self.draft), "the draft is removed once it is in place")
            self.nothing_left(parts)
        for parts, mode in (((".config",), 0o700), ((".config", "ip-auto"), 0o700), ((".config", "ip-auto", "config.md"), 0o600),
                            ((".config", "ip-auto", HOST), 0o700), ((".config", "ip-auto", HOST, OWNER), 0o700),
                            ((".config", "ip-auto", HOST, OWNER, f"{REPO_NAME}.md"), 0o600)):
            with self.subTest(path="/".join(parts)):
                self.assertEqual(oct(self.mode(*parts)), oct(mode))
        for parts in self.PLACES:
            self.assertEqual(Path(self.home, *parts).read_text(encoding="utf-8"), self.TEXT)
            self.assertFalse(os.path.islink(os.path.join(self.home, *parts)))

    @runs(SETUP_WRITE)
    def test_a_file_that_appeared(self):  # `new` in Step 1, and a file there by the time it writes: it is not written over
        for parts in self.PLACES:
            for what in ("a file", "a link", "a directory"):
                with self.subTest(path="/".join(parts), what=what):
                    target = os.path.join(self.home, *parts)
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    if what == "a file":
                        Path(target).write_text(self.OLD, encoding="utf-8")
                    elif what == "a link":
                        os.symlink(os.path.join(self.root, "nowhere"), target)
                    else:
                        os.makedirs(target)
                    self.draw()
                    self.sh(SETUP_WRITE, self.table(parts), aliases=self.ALIASES, ok=False)
                    if what == "a file":
                        self.assertEqual(Path(target).read_text(encoding="utf-8"), self.OLD)
                    elif what == "a link":
                        self.assertFalse(os.path.exists(os.path.join(self.root, "nowhere")), "nothing written where the link points")
                    else:
                        self.assertEqual(os.listdir(target), [], "nothing put inside it")
                    self.assertTrue(os.path.exists(self.draft), "the draft is kept: the person starts again from Step 1")
                    self.nothing_left(parts)
                    if what == "a directory":
                        os.rmdir(target)
                    else:
                        os.remove(target)

    @runs(SETUP_UPDATE)
    def test_existing_ones_keep_their_mode(self):  # and are overwritten with the person's aliases, which would ask first
        os.makedirs(os.path.join(self.home, ".config", "ip-auto", HOST, OWNER), mode=0o755)
        for parts in ((".config",), (".config", "ip-auto"), (".config", "ip-auto", HOST), (".config", "ip-auto", HOST, OWNER)):
            os.chmod(os.path.join(self.home, *parts), 0o755)
        for parts in self.PLACES:
            for mode in (0o644, 0o640, 0o600):
                with self.subTest(path="/".join(parts), mode=oct(mode)):
                    target = Path(self.home, *parts)
                    target.write_text(self.OLD, encoding="utf-8")
                    os.chmod(target, mode)
                    self.draw()
                    os.chmod(self.draft, 0o400)  # `rm -i` would also ask before it removes a file it cannot write
                    result = self.sh(SETUP_UPDATE, self.table(parts, posix_cksum(self.OLD.encode())), aliases=self.ALIASES)
                    self.assertNotIn("overwrite", result.stderr)
                    self.assertEqual(target.read_text(encoding="utf-8"), self.TEXT, "the alias did not ask, and the file was replaced")
                    self.assertFalse(os.path.exists(self.draft), "nor did it keep the draft")
                    self.assertEqual(oct(self.mode(*parts)), oct(mode), "the file's own mode, not the temporary file's")
                    self.nothing_left(parts)
        self.assertEqual(oct(self.mode(".config", "ip-auto")), oct(0o755))

    @runs(SETUP_UPDATE)
    def test_a_file_changed_since_step_1(self):  # its fingerprint is not the one Step 1 kept: it is not written over
        for parts in self.PLACES:
            with self.subTest(path="/".join(parts)):
                target = Path(self.home, *parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(self.OLD + "- max-new: 2\n", encoding="utf-8")  # changed by hand after Step 1 read OLD
                self.draw()
                result = self.sh(SETUP_UPDATE, self.table(parts, posix_cksum(self.OLD.encode())), aliases=self.ALIASES, ok=False)
                self.assertEqual((result.stdout, result.stderr), ("", ""))
                self.assertEqual(target.read_text(encoding="utf-8"), self.OLD + "- max-new: 2\n")
                self.assertTrue(os.path.exists(self.draft))
                self.nothing_left(parts)

    @runs(SETUP_WRITE, SETUP_UPDATE)
    def test_in_zsh(self):  # Claude Code's shell may be zsh: noclobber, `>|` and the checks work there as in bash
        bare_zsh(self, self.env)
        parts = self.PLACES[1]
        target = Path(self.home, *parts)
        self.draw()
        self.sh(SETUP_WRITE, self.table(parts), shell="zsh")
        self.assertEqual((target.read_text(encoding="utf-8"), oct(self.mode(*parts))), (self.TEXT, oct(0o600)))
        self.draw()
        self.sh(SETUP_WRITE, self.table(parts), shell="zsh", ok=False)  # it is there now
        os.chmod(target, 0o640)
        Path(self.draft).write_text(self.OLD, encoding="utf-8")
        self.sh(SETUP_UPDATE, self.table(parts, posix_cksum(b"x")), shell="zsh", ok=False)  # not the fingerprint it has
        self.sh(SETUP_UPDATE, self.table(parts, posix_cksum(self.TEXT.encode())), shell="zsh")
        self.assertEqual((target.read_text(encoding="utf-8"), oct(self.mode(*parts))), (self.OLD, oct(0o640)))
        self.nothing_left(parts)

    @runs(SETUP_WRITE, SETUP_UPDATE)
    def test_a_temporary_file_left_from_before(self):  # someone else's (or a stopped run's): not used, not removed, nothing written
        for parts in self.PLACES:
            for command, before in ((SETUP_WRITE, None), (SETUP_UPDATE, self.OLD)):
                with self.subTest(path="/".join(parts), command=command[1][:20]):
                    target = Path(self.home, *parts)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if before is not None:
                        target.write_text(before, encoding="utf-8")
                    left = Path(str(target) + ".auto-setup")
                    left.write_text("left\n", encoding="utf-8")
                    self.draw()
                    self.sh(command, self.table(parts, None if before is None else posix_cksum(before.encode())), aliases=self.ALIASES, ok=False)
                    self.assertEqual(left.read_text(encoding="utf-8"), "left\n")
                    self.assertEqual(target.read_text(encoding="utf-8") if target.exists() else None, before)
                    self.assertTrue(os.path.exists(self.draft))
                    left.unlink()
                    if before is not None:
                        target.unlink()

    @runs(SETUP_UPDATE)
    def test_a_link_is_not_replaced(self):  # a file that became a link (dotfiles) after Step 1: neither the link nor its file changes
        kept = os.path.join(self.root, "dotfiles.md")
        Path(kept).write_text(self.OLD, encoding="utf-8")
        for parts in self.PLACES:
            with self.subTest(path="/".join(parts)):
                target = os.path.join(self.home, *parts)
                os.makedirs(os.path.dirname(target), exist_ok=True)
                os.symlink(kept, target)
                self.draw()
                self.sh(SETUP_UPDATE, self.table(parts, posix_cksum(self.OLD.encode())), aliases=self.ALIASES, ok=False)
                self.assertTrue(os.path.islink(target), "still the person's link")
                self.assertEqual(Path(kept).read_text(encoding="utf-8"), self.OLD, "and what it points at is as it was")
                self.assertTrue(os.path.exists(self.draft))
                self.nothing_left(parts)
                os.remove(target)


    @runs(SETUP_WRITE, SETUP_UPDATE, SETUP_IN_PLACE)
    def test_a_draft_that_cannot_be_read(self):  # a failure after the temporary file is made: it is removed, nothing is written
        for parts in self.PLACES:
            for command, before in ((SETUP_WRITE, None), (SETUP_UPDATE, self.OLD), (SETUP_IN_PLACE, self.OLD)):
                with self.subTest(path="/".join(parts), command=command[1][:60]):
                    target = Path(self.home, *parts)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if before is not None:
                        target.write_text(before, encoding="utf-8")
                    self.draw()
                    os.chmod(self.draft, 0)  # `cat` of the draft fails
                    self.sh(command, self.table(parts, None if before is None else posix_cksum(before.encode())), aliases=self.ALIASES, ok=False)
                    os.chmod(self.draft, 0o600)
                    self.nothing_left(parts)
                    self.assertEqual(target.read_text(encoding="utf-8") if target.exists() else None, before)
                    self.assertTrue(os.path.exists(self.draft), "the draft is kept")
                    if before is not None:
                        target.unlink()

    @runs(SETUP_IN_PLACE)
    def test_a_file_of_more_links(self):  # Step 6's third: written in place, so every name of it has what was said yes to
        for parts in self.PLACES:
            with self.subTest(path="/".join(parts)):
                target = Path(self.home, *parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(self.OLD, encoding="utf-8")
                os.chmod(target, 0o640)
                other = Path(self.root, "other-name.md")
                os.link(target, other)
                # not the fingerprint it has, or a temporary file there: nothing written, the other name as it was
                self.draw()
                self.sh(SETUP_IN_PLACE, self.table(parts, posix_cksum(b"x")), aliases=self.ALIASES, ok=False)
                left = Path(str(target) + ".auto-setup")
                left.write_text("left\n", encoding="utf-8")
                self.sh(SETUP_IN_PLACE, self.table(parts, posix_cksum(self.OLD.encode())), aliases=self.ALIASES, ok=False)
                self.assertEqual((left.read_text(encoding="utf-8"), other.read_text(encoding="utf-8")), ("left\n", self.OLD))
                left.unlink()
                # a copy of what was there, left from before: not used, not removed, nothing written
                old = Path(str(target) + ".auto-setup-old")
                old.write_text("kept\n", encoding="utf-8")
                self.sh(SETUP_IN_PLACE, self.table(parts, posix_cksum(self.OLD.encode())), aliases=self.ALIASES, ok=False)
                self.assertEqual((old.read_text(encoding="utf-8"), other.read_text(encoding="utf-8")), ("kept\n", self.OLD))
                self.assertFalse(os.path.lexists(str(target) + ".auto-setup"))
                old.unlink()
                self.sh(SETUP_IN_PLACE, self.table(parts, posix_cksum(self.OLD.encode())), aliases=self.ALIASES)
                self.assertEqual((target.read_text(encoding="utf-8"), other.read_text(encoding="utf-8")), (self.TEXT, self.TEXT))
                self.assertTrue(os.path.samefile(target, other), "still one file")
                self.assertEqual(oct(self.mode(*parts)), oct(0o640))
                self.assertFalse(os.path.exists(self.draft))
                self.nothing_left(parts)
                other.unlink()
                # a link in its place since Step 1: neither it nor its file changes
                kept = Path(self.root, "dotfiles.md")
                kept.write_text(self.OLD, encoding="utf-8")
                target.unlink()
                os.symlink(kept, target)
                self.draw()
                self.sh(SETUP_IN_PLACE, self.table(parts, posix_cksum(self.OLD.encode())), aliases=self.ALIASES, ok=False)
                self.assertEqual((os.path.islink(target), kept.read_text(encoding="utf-8")), (True, self.OLD))
                self.nothing_left(parts)
                target.unlink()

    @runs(SETUP_IN_PLACE)
    def test_a_write_in_place_that_fails_half_way(self):  # Step 6's third: the shared content is put back, or kept beside it
        # a stand-in for `cat` first on PATH (`command` skips aliases and functions, not PATH): it writes part of a file and
        # fails when that file is one of FAIL_CAT_1 and FAIL_CAT_2, as a full disk or a lost mount would; any other, as `cat`
        real = shutil.which("cat", path=self.env["PATH"])
        tools = os.path.join(self.root, "half-cat")
        os.makedirs(tools)
        Path(tools, "cat").write_text('#!/bin/sh\nfor last; do :; done\nif [ "$last" = "$FAIL_CAT_1" ] || [ "$last" = "$FAIL_CAT_2" ]; then\n'
                                      f'  printf half; exit 1\nfi\nexec {shlex.quote(real)} "$@"\n', encoding="utf-8")
        # and a `cp` that takes away the right to write the file it copied from when that is LOCK_AFTER_CP (as a person could,
        # between the check and the write): the write then cannot open it, and nothing of the shared content changes
        Path(tools, "cp").write_text(f'#!/bin/sh\n{shlex.quote(shutil.which("cp", path=self.env["PATH"]))} "$@" || exit\n'
                                     'for arg; do [ "$arg" != "$LOCK_AFTER_CP" ] || chmod 0440 "$arg"; done\n', encoding="utf-8")
        os.chmod(os.path.join(tools, "cp"), 0o755)
        os.chmod(os.path.join(tools, "cat"), 0o755)
        self.env["PATH"] = tools + os.pathsep + self.env["PATH"]
        for parts in self.PLACES:
            # put back; not put back; (None) not opened, so nothing written and nothing to put back (a write back would fail too)
            for restore in (True, False) + ((None,) if os.geteuid() != 0 else ()):
                with self.subTest(path="/".join(parts), restore=restore):
                    target = Path(self.home, *parts)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(self.OLD, encoding="utf-8")
                    os.chmod(target, 0o640)
                    other = Path(self.root, "other-name.md")
                    os.link(target, other)
                    copy = Path(str(target) + ".auto-setup-old")
                    written = str(target) + ".auto-setup"  # the write of the new content into the shared file
                    self.env["FAIL_CAT_1"] = "" if restore is None else written
                    self.env["LOCK_AFTER_CP"] = str(target) if restore is None else ""
                    self.env["FAIL_CAT_2"] = "" if restore is not False else str(copy)  # and the write back of what was there
                    self.draw()
                    try:
                        result = self.sh(SETUP_IN_PLACE, self.table(parts, posix_cksum(self.OLD.encode())), aliases=self.ALIASES, ok=False)
                    finally:
                        os.chmod(target, 0o640)
                    self.assertTrue(os.path.samefile(target, other), "written in place, never replaced")
                    self.assertTrue(os.path.exists(self.draft), "the draft is kept to start again from")
                    self.assertFalse(os.path.lexists(str(target) + ".auto-setup"))
                    if restore is not False:
                        self.assertEqual((target.read_text(encoding="utf-8"), other.read_text(encoding="utf-8")), (self.OLD, self.OLD),
                                         "what was there is back (or never left), under every name")
                        self.assertFalse(os.path.lexists(copy), "the copy goes once it is back (or was never needed)")
                        # not told as broken; a write that could not open the file has the shell's own line, nothing else
                        self.assertRegex(result.stderr, r"\A\Z" if restore else rf"\A[^\n]*{re.escape(str(target))}: Permission denied\n\Z")
                    else:
                        self.assertEqual(target.read_text(encoding="utf-8"), "half", "the shared content is broken")
                        self.assertEqual(copy.read_text(encoding="utf-8"), self.OLD, "and what was there is kept beside it")
                        self.assertEqual(oct(os.stat(copy).st_mode & 0o777), oct(0o640), "copied with its mode")
                        self.assertIn(f"前の中身: {copy}\n", result.stderr, "its path is told")
                        copy.unlink()
                    other.unlink()
                    target.unlink()
        del self.env["FAIL_CAT_1"], self.env["FAIL_CAT_2"], self.env["LOCK_AFTER_CP"]

    @runs(SETUP_IN_PLACE)
    def test_a_file_of_more_links_that_cannot_be_written(self):  # Step 6's third: told, nothing made, and the content not called broken
        if os.geteuid() == 0:
            self.skipTest("root は読み取り専用のファイルにも書ける")
        for parts in self.PLACES:
            with self.subTest(path="/".join(parts)):
                target = Path(self.home, *parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(self.OLD, encoding="utf-8")
                other = Path(self.root, "other-name.md")
                os.link(target, other)
                os.chmod(target, 0o440)
                self.draw()
                try:
                    result = self.sh(SETUP_IN_PLACE, self.table(parts, posix_cksum(self.OLD.encode())), aliases=self.ALIASES, ok=False)
                finally:
                    os.chmod(target, 0o640)
                self.assertEqual(result.stderr, f"auto:setup: 書く先に書く権限が無い: {target}\n")
                self.assertEqual((target.read_text(encoding="utf-8"), other.read_text(encoding="utf-8")), (self.OLD, self.OLD))
                self.assertTrue(os.path.exists(self.draft), "the draft is kept")
                self.nothing_left(parts)
                other.unlink()
                target.unlink()


@needs("bash", "git", "find", "cksum", "jq")
class SetupFlowTest(SettingsRun):
    """setup/SKILL.md around the script (docs/specs/2026-12-10-auto-setup.md AC-11): where Step 6 writes is the script's `files`,
    never a path put together, and only a place that is `new` or `exists`; what it wrote is read back by the next run. A file
    named in other case (`Octo/Hello-World.md`, written by hand) stops it before it writes, on a file system that tells case
    apart and on macOS's, where the lower-case path opens that very file; Step 1's command renames it, on both."""

    TEXT = "# auto:task の設定\n\n- max-new: 4\n"

    def check(self, tier: str, *options: str, ok: bool | None = True) -> tuple[str, dict]:
        """Step 4: a draft checked by the script; the draft's file and the output."""
        draft = os.path.join(self.tmp, "draft.md")
        Path(draft).write_text(self.TEXT, encoding="utf-8")
        return draft, self.output(self.resolve(options=(*options, f"--draft {tier} '{sq(draft)}'"), ok=ok))

    def write_to(self, draft: str, place: dict) -> None:
        """Step 6: the draft, put where `files` says, with the command for its state (and the fingerprint of one that exists)."""
        table = {"下書きのファイル": sq(draft), "書く先のパス": sq(place["path"])}
        if place["state"] == "new":
            self.sh(SETUP_WRITE, table)
        else:
            self.assertEqual(place["state"], "exists")
            self.sh(SETUP_UPDATE, {**table, "指紋": sq(place["fingerprint"])})
        self.assertFalse(os.path.exists(draft))

    @runs(SETTINGS_CALL, SETUP_WRITE, SETUP_UPDATE)
    def test_what_is_written_is_read_back(self):  # Step 6: the written file is in the next run's `read`, as the tier's file
        for tier, start, origin, options, source in (
            ("pc", None, f"{URL}.git", (), "PC 全体"),
            ("repo", None, f"{URL}.git", (), "リポジトリごと"),
            ("repo", "# auto:task の設定\n- max-new: 2\n", "https://GitHub.example/Octo/Hello-World.git", (), "リポジトリごと"),
            ("pc", "# auto:task の設定\n- max-new: 2\n", None, ("--setup-pc",), "PC 全体"),
        ):
            with self.subTest(tier=tier, start=start, origin=origin):
                shutil.rmtree(os.path.join(self.home, ".config"), ignore_errors=True)
                self.origin(origin)
                place = self.pc_file if tier == "pc" else self.repo_file
                if start is not None:
                    self.write(place, start)
                draft, found = self.check(tier, *options)
                self.assertEqual(found["files"][tier], {"path": place, "state": "new"} if start is None else
                                 {"path": place, "state": "exists", "fingerprint": posix_cksum(start.encode())})
                self.write_to(draft, found["files"][tier])
                after = self.resolve(options=options)  # without the draft
                read = self.output(after)
                self.assertIn(self.shown(place), read["read"])
                self.assertEqual((read["files"][tier], read["errors"]),
                                 ({"path": place, "state": "exists", "fingerprint": posix_cksum(self.TEXT.encode())}, []))
                self.assertEqual(self.values(after)["max-new"], (source, "4"))
        # a HOME with a quote and a space in it: the path goes in single quotes as settings.md's 「渡し方」 says
        self.env["HOME"] = self.home = os.path.join(self.root, "it's a home")
        os.makedirs(self.home)
        self.origin(f"{URL}.git")
        self.base = os.path.join(self.home, ".config", "ip-auto")
        self.repo_file = os.path.join(self.base, HOST, OWNER, f"{REPO_NAME}.md")
        draft, found = self.check("repo")
        self.assertEqual(found["files"]["repo"], {"path": self.repo_file, "state": "new"})
        self.write_to(draft, found["files"]["repo"])
        self.assertEqual(Path(self.repo_file).read_text(encoding="utf-8"), self.TEXT)
        self.assertEqual(oct(os.stat(self.repo_file).st_mode & 0o777), oct(0o600))

    @runs(SETTINGS_CALL, SETUP_WRITE, SETUP_UPDATE, SETUP_IN_PLACE)
    def test_a_place_behind_a_link(self):  # Step 1 `redirected`, said yes to: written at `path`, through the link, to `real`
        kept = os.path.join(self.root, "dotfiles", "ip-auto")
        os.makedirs(kept)
        os.makedirs(os.path.dirname(self.base))
        os.symlink(kept, self.base)
        draft, found = self.check("repo")
        place = found["files"]["repo"]
        self.assertEqual(place, {"path": self.repo_file, "state": "redirected", "real": os.path.realpath(self.repo_file)})
        self.sh(SETUP_WRITE, {"下書きのファイル": sq(draft), "書く先のパス": sq(place["path"])})  # no fingerprint: as a new one
        self.assertEqual(Path(place["real"]).read_text(encoding="utf-8"), self.TEXT, "where the person was shown")
        self.assertTrue(os.path.islink(self.base), "the link stays")
        after = self.output(self.resolve())
        self.assertEqual((after["files"]["repo"]["state"], after["files"]["repo"]["fingerprint"]), ("redirected", posix_cksum(self.TEXT.encode())))
        # again, with a fingerprint: as one that exists
        draft, found = self.check("repo")
        Path(draft).write_text("# auto:task の設定\n- max-new: 5\n", encoding="utf-8")
        self.sh(SETUP_UPDATE, {"下書きのファイル": sq(draft), "書く先のパス": sq(self.repo_file), "指紋": sq(found["files"]["repo"]["fingerprint"])})
        self.assertEqual(self.values(self.resolve())["max-new"], ("リポジトリごと", "5"))
        self.assertTrue(os.path.islink(self.base))
        # a file of more links than one: `hardlink`, written in place, so its other name has it too
        other = os.path.join(self.root, "other-name.md")
        os.link(self.repo_file, other)
        draft, found = self.check("repo")
        self.assertTrue(found["files"]["repo"]["hardlink"])
        self.sh(SETUP_IN_PLACE, {"下書きのファイル": sq(draft), "書く先のパス": sq(self.repo_file), "指紋": sq(found["files"]["repo"]["fingerprint"])})
        self.assertEqual(Path(other).read_text(encoding="utf-8"), self.TEXT)
        self.assertTrue(os.path.samefile(other, self.repo_file))

    @runs(SETTINGS_CALL, SETUP_WRITE, SETUP_UPDATE, SETUP_RENAME)
    def test_a_file_named_in_other_case(self):  # Step 1: not written over on either file system; renamed, then written
        original = "# auto:task の設定\n- max-new: 2\n"
        owner_dir = os.path.join(self.base, HOST, "Octo")
        cased = os.path.join(owner_dir, "Hello-World.md")
        self.write(cased, original)
        step1 = self.resolve(options=("--lines",), ok=False)
        self.assertEqual(self.errors(step1), [CASED + self.shown(cased)])
        self.assertEqual(self.output(step1)["files"]["repo"], {"path": self.repo_file, "state": "cased", "found": cased})
        draft, found = self.check("repo", ok=False)
        self.assertEqual(found["files"]["repo"]["state"], "cased", "Step 6 writes only a place that is new or there: not this one")
        self.assertEqual(Path(cased).read_text(encoding="utf-8"), original)
        # had it written anyway (to the lower-case path, as before), the read back would not pass: on macOS that path names
        # the file named in other case (the command for a new file finds it there and does not write), elsewhere a second
        # file is made beside it
        kept = os.path.join(self.root, "kept")
        shutil.copytree(os.path.join(self.base, HOST), kept)
        self.sh(SETUP_WRITE, {"下書きのファイル": sq(draft), "書く先のパス": sq(self.repo_file)}, ok=None)
        after = self.output(self.resolve(ok=False))
        self.assertEqual((after["files"]["repo"]["state"], after["errors"]), ("cased", [CASED + self.shown(cased)]))
        shutil.rmtree(os.path.join(self.base, HOST))
        shutil.copytree(kept, os.path.join(self.base, HOST))
        # Step 1's command, from the top: each name that differs from the path's only in case, to the path's
        for now, lower in ((owner_dir, os.path.join(self.base, HOST, OWNER)),
                           (os.path.join(self.base, HOST, OWNER, "Hello-World.md"), self.repo_file)):
            self.sh(SETUP_RENAME, {"今の名前": sq(now), "小文字の名前": sq(lower)})
        self.assertEqual(os.listdir(os.path.join(self.base, HOST)), [OWNER], "the name on the disk is the lower-case one")
        self.assertEqual(os.listdir(os.path.join(self.base, HOST, OWNER)), [f"{REPO_NAME}.md"])
        draft, found = self.check("repo")
        self.assertEqual(found["files"]["repo"], {"path": self.repo_file, "state": "exists", "fingerprint": posix_cksum(original.encode())},
                         "Step 1 again: now it is updated")
        self.assertEqual(Path(self.repo_file).read_text(encoding="utf-8"), original, "with what was in it")
        self.write_to(draft, found["files"]["repo"])
        self.assertEqual(self.values(self.resolve())["max-new"], ("リポジトリごと", "4"))

    @runs(SETUP_RENAME)
    def test_the_rename_leaves_what_it_cannot_tell(self):  # Step 1's command does nothing when the person has to merge by hand
        place = os.path.join(self.base, HOST)
        now, lower = os.path.join(place, "Octo"), os.path.join(place, OWNER)
        self.write(os.path.join(now, f"{REPO_NAME}.md"), "a\n")

        def refused(case: str) -> None:
            before = sorted(os.listdir(place))
            result = self.sh(SETUP_RENAME, {"今の名前": sq(now), "小文字の名前": sq(lower)}, ok=False)
            self.assertEqual((result.stdout, result.stderr), ("", ""), case)
            self.assertEqual(sorted(os.listdir(place)), before, case)

        with self.subTest(case="a name it would go through is taken"):
            os.makedirs(now + ".auto-setup")
            refused("the name it goes through is taken")
            os.rmdir(now + ".auto-setup")
        with self.subTest(case="a link"):  # a linked directory (dotfiles) is renamed where it is kept, by the person
            real = os.path.join(self.root, "real-octo")
            os.rename(now, real)
            os.symlink(real, now)
            refused("a link")
            os.remove(now)
            os.rename(real, now)
        for shell in ("bash", "zsh"):
            with self.subTest(case="another one at the name", shell=shell):  # the guard, on any file system: an entry there that is not this one
                if shell == "zsh":
                    bare_zsh(self, self.env)
                other = os.path.join(place, "octo-kept")
                os.makedirs(other)
                result = self.sh(SETUP_RENAME, {"今の名前": sq(now), "小文字の名前": sq(other)}, ok=False, shell=shell)
                self.assertEqual(result.stderr, "")
                self.assertEqual(os.listdir(other), [], "nothing is moved into it")
                os.rmdir(other)
        path = self.env["PATH"]
        with self.subTest(case="the second mv fails"):  # back to the name it had, not left at the name it went through
            self.env["PATH"] = self.stand_in_mv(f'case "$3" in {shlex.quote(lower)}) exit 1 ;; esac') + os.pathsep + path
            refused("the second mv fails")
            self.assertEqual(Path(now, f"{REPO_NAME}.md").read_text(encoding="utf-8"), "a\n")
        with self.subTest(case="a lower-case one appears between the two"):  # checked again right before the second mv
            self.env["PATH"] = self.stand_in_mv(f'case "$3" in *.auto-setup) mkdir {shlex.quote(lower)} ;; esac', after=True) + os.pathsep + path
            result = self.sh(SETUP_RENAME, {"今の名前": sq(now), "小文字の名前": sq(lower)}, ok=False)
            self.assertEqual(result.stderr, "")
            self.assertEqual(os.listdir(lower), [], "nothing is moved into it")
            # on a file system that tells case it goes back; where it does not, the name it had is the new one's: it stays aside
            back = now if tells_case(place) else now + ".auto-setup"
            self.assertEqual(Path(back, f"{REPO_NAME}.md").read_text(encoding="utf-8"), "a\n")
            os.rmdir(lower)
            if back != now:
                os.rename(back, now)
        self.env["PATH"] = path
        with self.subTest(case="a lower-case one beside it"):
            beside = place if tells_case(place) else self.case_telling_place()
            now, lower = os.path.join(beside, "Octo"), os.path.join(beside, OWNER)
            self.write(os.path.join(now, f"{REPO_NAME}.md"), "a\n")
            self.write(os.path.join(lower, f"{REPO_NAME}.md"), "b\n")
            result = self.sh(SETUP_RENAME, {"今の名前": sq(now), "小文字の名前": sq(lower)}, ok=False)
            self.assertEqual((result.stdout, result.stderr), ("", ""))
            self.assertEqual(sorted(os.listdir(beside)), sorted(["Octo", OWNER]))
            self.assertEqual(Path(lower, f"{REPO_NAME}.md").read_text(encoding="utf-8"), "b\n")
            self.assertEqual(Path(now, f"{REPO_NAME}.md").read_text(encoding="utf-8"), "a\n")

    def stand_in_mv(self, script: str, after: bool = False) -> str:
        """A directory with an `mv` first on PATH that runs `script` (with mv's arguments) before the real mv, or after it."""
        stand_in = os.path.join(self.root, f"mv-{len(os.listdir(self.root))}")
        os.makedirs(stand_in)
        real = shlex.quote(shutil.which("mv", path=self.env["PATH"]))  # the real one: each stand-in is put before the plain PATH
        body = f"{real} \"$@\" || exit\n{script}\n" if after else f"{script}\nexec {real} \"$@\"\n"
        Path(stand_in, "mv").write_text(f"#!/bin/sh\n{body}", encoding="utf-8")
        os.chmod(os.path.join(stand_in, "mv"), 0o755)
        return stand_in

    def case_telling_place(self) -> str:
        """A directory on a file system that tells case apart, on a machine whose own does not: a small case-sensitive disk
        image (macOS's hdiutil, no root needed), detached after the test whatever happens."""
        steps = ("hdiutil create -size 1m -fs 'Case-sensitive HFS+' -volname autocase <イメージ>.dmg と "
                 "hdiutil attach -nobrowse -mountpoint <ディレクトリ> <イメージ>.dmg で区別するファイルシステムを用意し、その中に Octo と octo を作って "
                 "setup/SKILL.md の Step 1 の名前を直すコマンドを走らせ、失敗してどちらも変わらないことを見る（終わったら hdiutil detach <ディレクトリ>）")
        if shutil.which("hdiutil") is None:
            self.skipTest(f"大文字小文字を区別するファイルシステムが無く、hdiutil も無い。手で確かめるなら: {steps}")
        image, mount = os.path.join(self.root, "case.dmg"), os.path.join(self.root, "case-mount")
        made = subprocess.run(["hdiutil", "create", "-quiet", "-size", "1m", "-fs", "Case-sensitive HFS+", "-volname", "autocase", image],
                              capture_output=True, text=True)
        if made.returncode != 0:
            self.skipTest(f"区別するディスクイメージを作れない（{made.stderr.strip()}）。手で確かめるなら: {steps}")
        os.makedirs(mount)
        attached = subprocess.run(["hdiutil", "attach", "-quiet", "-nobrowse", "-noautoopen", "-noverify", "-mountpoint", mount, image],
                                  capture_output=True, text=True)
        if attached.returncode != 0:
            self.skipTest(f"区別するディスクイメージをつなげない（{attached.stderr.strip()}）。手で確かめるなら: {steps}")
        self.addCleanup(subprocess.run, ["hdiutil", "detach", "-quiet", "-force", mount], capture_output=True)
        self.assertTrue(tells_case(mount))
        return mount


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

    HOOKS = ("post-checkout", "post-index-change", "reference-transaction", "pre-commit", "prepare-commit-msg", "commit-msg",
             "post-commit", "pre-push")

    def hooked(self, where: str) -> str:
        """Hooks of the repository's own (set as husky sets them, with core.hooksPath in the config the worktrees share) that
        write their name and whether each variable of UNSET_NAMES reached them (a line each); and the file they write to."""
        hooks, log = os.path.join(self.root, "hooks"), os.path.join(self.root, "hooks.log")
        os.makedirs(hooks, exist_ok=True)
        for name in self.HOOKS:
            seen = "".join(f"echo \"{name} ${{{variable}+seen}}\" >> {shlex.quote(log)}\n" for variable in UNSET_NAMES)
            Path(hooks, name).write_text(f"#!/bin/sh\n{seen}cat > /dev/null 2>&1 || true\n", encoding="utf-8")
            os.chmod(os.path.join(hooks, name), 0o755)
        self.git(where, "config", "core.hooksPath", hooks)
        return log

    def unseen(self, log: str, run, *expected: str):
        """Run one command of the documents with the Webhook's variables in the shell: the hooks it starts (all of `expected`
        among them) see none of them."""
        for variable in UNSET_NAMES:
            self.env[variable] = HOOK
        Path(log).write_text("", encoding="utf-8")
        result = run()
        ran = Path(log).read_text(encoding="utf-8").splitlines()
        self.assertTrue(set(expected) <= {line.split(" ")[0] for line in ran}, f"the hooks ran: {ran}")
        self.assertEqual([line for line in ran if line.endswith(" seen")], [], "no hook of the repository sees the URL's variable")
        return result


@needs("git", "bash", "find", "xargs")
class PrepareTest(GitCase):
    """prepare.md: taking everything from origin (a full and a shallow clone), the person's checkout's mark, and the cleanup."""

    def setUp(self):
        super().setUp()
        self.commit(self.seed, {"b.txt": "b\n"}, "second")
        self.git(self.seed, "push", "-q", "origin", "main")
        self.fix = self.branch("claude/proj-1--fix", {"c.txt": "c\n"}, "fix\n\nAuto-Task: PROJ-1", start="main~1")

    @staticmethod
    def fetching(skill: str) -> dict[str, str]:
        """What 「取ってくる」 is filled with when `skill` runs it: the names taken out, and the table's argument for it."""
        return {**UNSET, "取ってくるときの引数": SKILL_VALUES[skill]["取ってくるときの引数"]}

    def clones(self, *options: str, name: str = "clone") -> dict[str, str]:
        """A clone of origin for each skill (as each runs it in its own clone)."""
        made = {skill: os.path.join(self.root, f"{name}-{skill}") for skill in SKILL_VALUES}
        for clone in made.values():
            self.git(None, "clone", "-q", *options, f"file://{self.origin}", clone)
        return made

    @runs(PREPARE_IS_SHALLOW, PREPARE_FETCH, PREPARE_UNSHALLOW)
    def test_fetch_a_full_clone(self):  # 「取ってくる」: not shallow, so the 2nd takes every branch, new ones included
        clones = self.clones()
        late = self.branch("claude/proj-2--late", {"d.txt": "d\n"}, "late")
        moved = self.commit(self.seed, {"a.txt": "a2\n"}, "main moves")
        self.git(self.seed, "push", "-q", "origin", "main")
        for skill, clone in clones.items():
            with self.subTest(skill=skill):
                self.assertEqual(self.sh(PREPARE_IS_SHALLOW, cwd=clone).stdout, "false\n")
                log = self.hooked(clone)
                # git.md 「Webhook の環境変数を渡さない」: fetch runs the repository's hooks too
                self.unseen(log, lambda: self.sh(PREPARE_FETCH, self.fetching(skill), cwd=clone), "reference-transaction")
                self.assertEqual((self.sha(clone, "origin/main"), self.sha(clone, "origin/claude/proj-2--late"), self.sha(clone, "origin/claude/proj-1--fix")),
                                 (moved, late, self.fix))
                # the 3rd is for a shallow clone only: on a full one git refuses it, so the 1st decides
                self.assertIn("unshallow", self.sh(PREPARE_UNSHALLOW, self.fetching(skill), cwd=clone, ok=False).stderr)

    @runs(PREPARE_IS_SHALLOW, PREPARE_UNSHALLOW)
    def test_fetch_a_shallow_clone(self):  # 「取ってくる」: shallow, so the 3rd takes every branch and the whole history
        for skill, clone in self.clones("--depth", "1").items():
            with self.subTest(skill=skill):
                self.assertEqual(self.sh(PREPARE_IS_SHALLOW, cwd=clone).stdout, "true\n")
                self.assertNotIn("origin/claude/proj-1--fix", self.git(clone, "branch", "-r"), "a shallow clone takes the default branch only")
                self.sh(PREPARE_UNSHALLOW, self.fetching(skill), cwd=clone)
                self.assertEqual(self.sh(PREPARE_IS_SHALLOW, cwd=clone).stdout, "false\n")
                self.assertEqual(self.sha(clone, "origin/claude/proj-1--fix"), self.fix)
                self.assertEqual(self.git(clone, "rev-list", "--count", "origin/main").strip(), "2")
                self.assertEqual(self.git(clone, "merge-base", "origin/main", "origin/claude/proj-1--fix").strip(), self.base, "the fork point can be read")

    @runs(PREPARE_FETCH, PREPARE_UNSHALLOW)
    def test_fetch_prunes_for_auto_team(self):  # 「取ってくる」 with the table's argument: a branch origin lost
        # auto:team runs again and again in its one dedicated clone: its fetch takes the tracking ref of a branch origin no
        # longer has away, so the branch is not read as still there; auto:task's fetch keeps it, as it did before
        gone = "claude/proj-1--fix"
        full, shallow = self.clones(), self.clones("--depth", "1", name="shallow")
        for skill in SKILL_VALUES:  # both have the branch's tracking ref before origin loses it
            self.sh(PREPARE_FETCH, self.fetching(skill), cwd=full[skill])
            self.git(shallow[skill], "fetch", "-q", "--depth", "1", "origin", f"+refs/heads/{gone}:refs/remotes/origin/{gone}")
        self.git(self.seed, "push", "-q", "origin", "--delete", gone)
        for skill in SKILL_VALUES:
            with self.subTest(skill=skill):
                self.sh(PREPARE_FETCH, self.fetching(skill), cwd=full[skill])
                self.sh(PREPARE_UNSHALLOW, self.fetching(skill), cwd=shallow[skill])
                for clone in (full[skill], shallow[skill]):
                    remotes = self.git(clone, "for-each-ref", "--format=%(refname)", "refs/remotes/origin/").split()
                    self.assertIn("refs/remotes/origin/main", remotes)
                    self.assertEqual(f"refs/remotes/origin/{gone}" in remotes, skill == "task", remotes)

    @runs(PREPARE_TOPLEVEL, PREPARE_FINGERPRINT)
    def test_the_checkout_mark(self):  # 「手元のチェックアウトの印」 (light; test_auto_skill.py runs it in depth)
        self.git(None, "clone", "-q", self.origin, self.clone)
        sub = os.path.join(self.clone, "sub")
        os.makedirs(sub)
        self.assertEqual(self.sh(PREPARE_TOPLEVEL, cwd=sub).stdout.strip(), os.path.realpath(self.clone))
        mark = self.sh(PREPARE_FINGERPRINT, UNSET, cwd=self.clone).stdout
        self.assertEqual(len(mark.splitlines()), 4, "HEAD, the status list, the tracked contents, the untracked contents")
        self.assertEqual(mark.splitlines()[0], self.sha(self.clone, "HEAD"))
        self.assertEqual(self.sh(PREPARE_FINGERPRINT, UNSET, cwd=sub).stdout, mark, "from a subdirectory too, the whole checkout")
        Path(self.clone, "a.txt").write_text("changed\n", encoding="utf-8")
        changed = self.sh(PREPARE_FINGERPRINT, UNSET, cwd=sub).stdout
        self.assertNotEqual(changed.splitlines()[2], mark.splitlines()[2])
        Path(self.clone, "new.txt").write_text("1\n", encoding="utf-8")
        before = self.sh(PREPARE_FINGERPRINT, UNSET, cwd=sub).stdout
        Path(self.clone, "new.txt").write_text("2\n", encoding="utf-8")
        after = self.sh(PREPARE_FINGERPRINT, UNSET, cwd=sub).stdout
        self.assertEqual(before.splitlines()[:3], after.splitlines()[:3])
        self.assertNotEqual(before.splitlines()[3], after.splitlines()[3], "an untracked file at the root, changed again")
        # git.md 「Webhook の環境変数を渡さない」: an install may write a clean filter into the config the checkout shares; the mark
        # runs it (on the untracked file's hash), without the URL
        log = config_programs(self, self.clone)
        Path(self.clone, ".gitattributes").write_text("*.txt filter=leak diff=leak\n", encoding="utf-8")
        for variable in UNSET_NAMES:
            self.env[variable] = HOOK
        self.sh(PREPARE_FINGERPRINT, UNSET, cwd=sub)
        self.assertEqual([line for line in ran_programs(log) if line.endswith(" seen")], [], "no program of git's settings saw the URL")
        self.assertIn("clean", ran_programs(log), "the filter ran")

    @runs(PREPARE_WORKTREES, PREPARE_FIND_OLD, PREPARE_REMOVE)
    def test_cleanup(self):  # 「前の実行の作業場所を片付ける」: the skill's marked worktrees that are gone or older than a day, and nothing else
        self.git(None, "clone", "-q", self.origin, self.clone)

        def add(name: str) -> str:
            path = os.path.join(self.tmp, name)
            self.git(self.clone, "worktree", "add", "-q", "--detach", path, "origin/main")
            return path

        two_days_ago = time.time() - 2 * 86400
        made = {}
        for skill, values in SKILL_VALUES.items():  # AC-6: both skills' worktrees in one clone, as when both run on it
            mark = values["作業場所の印"]
            old, fresh, gone, nested = (add(mark + name) for name in ("old111", "new222", "gone33", "box/inner"))
            shutil.rmtree(gone)
            for path in (old, nested):
                os.utime(path, (two_days_ago, two_days_ago))
            made[skill] = (old, fresh, nested)
        other = add("keep-me")
        os.utime(other, (two_days_ago, two_days_ago))
        for skill, values in SKILL_VALUES.items():  # auto:task's first: it leaves auto:team's, which auto:team then cleans up
            with self.subTest(skill=skill):
                mark = values["作業場所の印"]
                listing = self.sh(PREPARE_WORKTREES, UNSET, cwd=self.clone).stdout
                removed = []
                for group in listing.strip().split("\n\n"):
                    lines = group.splitlines()
                    self.assertTrue(lines[0].startswith("worktree "), group)
                    path = lines[0][len("worktree "):]
                    if not os.path.basename(path).startswith(mark):
                        continue
                    prunable = any(line.split(" ", 1)[0] == "prunable" for line in lines[1:])
                    found = self.sh(PREPARE_FIND_OLD, {"パス": sq(path)}, cwd=self.clone, ok=None).stdout
                    if prunable or found.strip() == path:
                        self.sh(PREPARE_REMOVE, {"パス": sq(path), **UNSET}, cwd=self.clone)
                        removed.append(os.path.basename(path))
                self.assertEqual(sorted(removed), [mark + "gone33", mark + "old111"])
                self.assertFalse(os.path.exists(made[skill][0]))
        kept = [path for old, fresh, nested in made.values() for path in (fresh, nested)]
        left = sorted(os.path.realpath(path) for path in self.worktree_lines())
        self.assertEqual(left, sorted(os.path.realpath(path) for path in (self.clone, other, *kept)))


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

    def form_passes(self, name: str, skill: str = "task") -> bool:
        return self.sh(GIT_FORM, {"ブランチ名": sq(name), "ブランチの接頭辞": SKILL_VALUES[skill]["ブランチの接頭辞"]}, ok=None).returncode == 0

    @runs(GIT_KEY, GIT_FORM)
    def test_branch_name(self):  # 「ブランチ名」: the key (lower case, one hyphen per run, none at the ends) and the form
        for key, expected in (("PROJ-12", "proj-12"), ("owner/repo#3", "owner-repo-3"), ("A__1-2", "a-1-2"), ("-x-", "x"), ("ÄB-1", "b-1"), ("Fix Login!", "fix-login")):
            with self.subTest(key=key):
                self.assertEqual(self.sh(GIT_KEY, {"キー": sq(key)}).stdout, expected)
        for skill, other in (("task", "team"), ("team", "task")):  # AC-6: one form, each skill's prefix; the other's branch fails
            prefix, theirs = SKILL_VALUES[skill]["ブランチの接頭辞"], SKILL_VALUES[other]["ブランチの接頭辞"]
            name = prefix + self.sh(GIT_KEY, {"キー": "owner/repo#3"}).stdout + "--" + self.sh(GIT_KEY, {"キー": "Fix Login!"}).stdout
            self.assertTrue(self.form_passes(name, skill), name)
            for good in (f"{prefix}proj-12--fix-login", f"{prefix}a--b"):
                with self.subTest(skill=skill, good=good):
                    self.assertTrue(self.form_passes(good, skill))
            for bad in (f"{prefix}proj-12-fix", f"{prefix}a--b--c", f"{prefix}a--b\nx", f"{prefix}A--b", "main", f"{prefix}--b", f"{prefix}a--",
                        f"x/{prefix}a--b", f"{prefix}a--b\n", f"{prefix}a/b--c", f"{prefix}a--b'; touch pwned; '", f"{theirs}a--b", f"{prefix}{theirs}a--b"):
                with self.subTest(skill=skill, bad=bad):
                    self.assertFalse(self.form_passes(bad, skill))
        self.assertFalse(os.path.exists(os.path.join(self.root, "pwned")))

    @needs("jq")
    @runs(GIT_CHECK_REF_FORMAT, GIT_ENCODE)
    def test_names_from_outside(self):  # 「共通」: a base passes when the check prints the name itself; the path gets it encoded
        self.git(self.clone, "switch", "-q", "-c", "other")
        self.git(self.clone, "switch", "-q", "main")
        for name in ("main", "release/1.x", "it's", "機能/新"):
            with self.subTest(name=name):
                result = self.sh(GIT_CHECK_REF_FORMAT, {"名前": sq(name), **UNSET}, cwd=self.clone)
                self.assertEqual(result.stdout, name + "\n")
        for name in ("-x", "a..b", "x y", "@{-1}", "a\nb", ""):  # `@{-1}` passes but names another branch: the output is not the name
            with self.subTest(name=name):
                result = self.sh(GIT_CHECK_REF_FORMAT, {"名前": sq(name), **UNSET}, cwd=self.clone, ok=None)
                self.assertFalse(result.returncode == 0 and result.stdout == name + "\n")
        self.assert_encodes(GIT_ENCODE, "名前")

    @runs(SKILL_PLACE, GIT_MKTEMP, GIT_WORKTREE_ADD, GIT_TOPLEVEL, SUBAGENTS_GIT_FORM, SUBAGENTS_LINE, GIT_CODE_FORM, GIT_CODE_PERL, GIT_INSTALL,
          SKILL_MERGE_BASE, GIT_PUSH, SKILL_LOG, GIT_WORKTREE_REMOVE)
    def test_worktree_life(self):  # 「作業場所を作る・push する・消す」, from the default branch, a PR's branch and a branch without a PR
        starts = (("main", self.main, self.main, "claude/proj-3--add-x", "task"), ("claude/proj-1--fix", self.pr_head, self.fork, "claude/proj-1--fix", "task"),
                  ("claude/proj-2--wip", self.wip_head, self.main, "claude/proj-2--wip", "task"),
                  ("main", self.main, self.main, "auto-team/proj-4--add-y", "team"),  # AC-6: auto:team's mark and branch, the same commands
                  ("main", self.main, self.main, "feature/proj-5-add-z", "team"))  # a team's own form (contract.md 「ブランチ名」) as `<新しいブランチ>`
        places = []
        hooks = self.hooked(self.clone)
        for variable in UNSET_NAMES:  # 「Webhook の環境変数を渡さない」: in the shell, and in no hook nor install
            self.env[variable] = HOOK
        name = UNSET
        for start, head, fork, target, skill in starts:
            with self.subTest(start=start, skill=skill):
                # SKILL.md 「作業場所」: the place is TMPDIR with its links followed, without the `/` macOS sets at its end (on macOS
                # /private/var/…, git's path), so mktemp's path is git's and one Edit rule covers the worktrees and the temporary files
                self.env["TMPDIR"] = self.tmp + ("/" if start == "main" else "")
                root = self.sh(SKILL_PLACE, cwd=self.clone).stdout
                self.assertEqual(root, os.path.realpath(self.tmp) + "\n")
                mark = SKILL_VALUES[skill]["作業場所の印"]
                made = self.sh(GIT_MKTEMP, {"作業場所の置き場所": sq(root[:-1]), "作業場所の印": mark}, cwd=self.clone).stdout
                self.assertTrue(made.endswith("\n"))
                made = made[:-1]
                self.assertEqual(os.path.dirname(made), root[:-1], "under the place")
                self.assertRegex(os.path.basename(made), rf"^{re.escape(mark)}[A-Za-z0-9]{{6}}$")
                self.assertEqual(os.listdir(made), [])
                self.unseen(hooks, lambda: self.sh(GIT_WORKTREE_ADD, {**name, "作業場所": sq(made), "既定のブランチ | PR のブランチ | PR の無いブランチ": start},
                                                 cwd=self.clone), "post-checkout", "reference-transaction")
                place = self.sh(GIT_TOPLEVEL, {"作業場所": sq(made)}, cwd=self.clone).stdout.strip()
                self.assertEqual(place, made, "git's own path for the worktree is mktemp's: the place has its links followed already")
                places.append(place)
                self.assertEqual(self.sha(place, "HEAD"), head)
                self.assertNotEqual(subprocess.run(["git", "-C", place, "symbolic-ref", "-q", "HEAD"], env=self.env).returncode, 0, "detached: no local branch")
                for sub, expected in (("rev-parse --show-toplevel", place + "\n"), ("status --porcelain", "")):
                    self.assertEqual(self.sh(SUBAGENTS_GIT_FORM, {"作業場所": sq(place), "サブコマンド": sub, **UNSET}, cwd=self.clone).stdout, expected)
                # subagents.md's one line for an agent's command: in the worktree, and neither the command nor git's hooks see the URL
                agent = {"作業場所": sq(place), **UNSET}
                shown = "sh -c 'echo \"${SLACK_WEBHOOK_TEAM+seen}${SLACK_WEBHOOK_PC+seen}\"; pwd -P'"
                self.assertEqual(self.sh(SUBAGENTS_LINE, {**agent, "コマンド": shown}, cwd=self.clone).stdout, f"\n{place}\n")
                self.assertEqual(self.sh(GIT_CODE_FORM, {**agent, "コマンド": shown}, cwd=self.clone).stdout, f"\n{place}\n")
                # the coordinator's form: the perl changes to the worktree and runs the command's words, no `cd` stays in its shell
                self.assertEqual(self.sh(GIT_CODE_PERL, {**agent, "コマンド": shown}, cwd=self.clone).stdout, f"\n{place}\n")
                Path(place, "agent.txt").write_text("by an agent\n", encoding="utf-8")
                # an agent's git runs in the git form (no cd before it: the permission rules refuse git after cd)
                self.unseen(hooks, lambda: self.sh(SUBAGENTS_GIT_FORM, {**agent, "サブコマンド": "add agent.txt"}, cwd=self.clone),
                            "post-index-change")
                # the variable holding the Webhook's URL is there in the shell, and no command of the install sees it (`env -u`
                # would leave it to the commands after the first `&&`)
                # (a command with `&&` goes to the coordinator's perl as `bash -c '<コマンド>'`, git.md 「コマンドを走らせる場所」)
                seen = "sh -c 'echo \"${SLACK_WEBHOOK_TEAM+seen}${SLACK_WEBHOOK_PC+seen}\"'"
                install = f"{seen} && mkdir -p node_modules/dep && pwd -P && {seen}"
                installed = self.sh(GIT_INSTALL, {"作業場所": sq(place), **UNSET, "依存を入れるコマンド": f"bash -c '{sq(install)}'"}, cwd=self.clone)
                self.assertEqual(installed.stdout, f"\n{place}\n\n", "the command runs in the worktree, without the URL")
                self.assertTrue(os.path.isdir(os.path.join(place, "node_modules", "dep")))
                self.assertFalse(os.path.exists(os.path.join(self.clone, "node_modules")), "nothing lands in the person's checkout")
                self.assertEqual(self.sh(SKILL_MERGE_BASE, {"作業場所": sq(place), "ベース": "main"}, cwd=self.clone).stdout, fork + "\n")
                Path(hooks).write_text("", encoding="utf-8")
                committed = self.commit(place, {f"{os.path.basename(made)}.txt": "work\n"}, f"{target}: work\n\nAuto-Task: PROJ-{len(places)}")
                self.assertIn("pre-commit seen", Path(hooks).read_text(encoding="utf-8"), "a git not run so: the hooks see it")
                self.unseen(hooks, lambda: self.sh(GIT_PUSH, {**name, "作業場所": sq(place), PUSH_TARGET: target},
                                                 cwd=self.clone), "pre-push", "reference-transaction")
                self.assertEqual(self.sha(self.origin, f"refs/heads/{target}"), committed)
                log = self.sh(SKILL_LOG, {"作業場所": sq(place)}, cwd=self.clone).stdout
                self.assertTrue(log.startswith(f"{committed}\n"), log[:80])
                self.assertIn(f"\nAuto-Task: PROJ-{len(places)}\n", log)
        # someone pushed to the PR's branch since: the push is refused as one the remote got ahead of (git.md 「断られたとき」)
        self.git(self.seed, "fetch", "-q", "origin")
        ahead = self.branch("claude/proj-1--fix", {"theirs.txt": "x\n"}, "someone else", start="origin/claude/proj-1--fix")
        self.commit(places[1], {"mine.txt": "y\n"}, "mine")
        refused = self.sh(GIT_PUSH, {**name, "作業場所": sq(places[1]), PUSH_TARGET: "claude/proj-1--fix"},
                          cwd=self.clone, ok=False)
        self.assertRegex(refused.stderr, r"fetch first|non-fast-forward")
        self.assertEqual(self.sha(self.origin, "refs/heads/claude/proj-1--fix"), ahead, "nothing forced")
        for place in places:  # with changes left in it: --force removes it anyway
            Path(place, "left.txt").write_text("x\n", encoding="utf-8")
            self.sh(GIT_WORKTREE_REMOVE, {"作業場所": sq(place), **UNSET}, cwd=self.clone)
            self.assertFalse(os.path.exists(place))
        self.assertEqual([os.path.realpath(path) for path in self.worktree_lines()], [os.path.realpath(self.clone)])

    @runs(SKILL_PLACE, GIT_CODE_PERL, PR_TEMP_TASK, PR_TEMP_TEAM)
    def test_the_place_and_the_coordinators_form(self):  # SKILL.md 「作業場所」, git.md 「コマンドを走らせる場所」, github-pr.md 「一時ファイル」
        real = os.path.realpath(self.tmp)
        # the place: TMPDIR (/tmp when it is not there or empty) with its links followed and no `/` at its end
        for value, expected in ((self.tmp + "/", real), (self.tmp + "//", real), ("", os.path.realpath("/tmp")), (None, os.path.realpath("/tmp"))):
            with self.subTest(TMPDIR=value):
                if value is None:
                    self.env.pop("TMPDIR", None)
                else:
                    self.env["TMPDIR"] = value
                self.assertEqual(self.sh(SKILL_PLACE).stdout, expected + "\n")
        Path(self.tmp, "a-file").write_text("", encoding="utf-8")
        for value in (os.path.join(self.tmp, "missing"), os.path.join(self.tmp, "a-file")):  # no directory there: no place, exit 1
            with self.subTest(TMPDIR=value):
                self.env["TMPDIR"] = value
                result = self.sh(SKILL_PLACE, ok=False)
                self.assertEqual((result.returncode, result.stdout), (1, ""), "the run stops as an environment problem")
        self.env["TMPDIR"] = self.tmp
        # the temporary files: each skill's mark, under the place, made empty and for the user alone
        for key, mark in ((PR_TEMP_TASK, "auto-task-file."), (PR_TEMP_TEAM, "auto-team-file.")):
            with self.subTest(file=mark):
                made = self.sh(key, {"作業場所の置き場所": sq(real)}).stdout[:-1]
                self.assertEqual(os.path.dirname(made), real)
                self.assertRegex(os.path.basename(made), rf"^{re.escape(mark)}[A-Za-z0-9]{{6}}$")
                self.assertEqual((Path(made).read_text(encoding="utf-8"), os.stat(made).st_mode & 0o777), ("", 0o600))
        # the coordinator's form: the command runs in the place as its words (no shell between) and without the Webhook's
        # variables; 125 when it cannot change to the place (nothing runs), 127 when the command is not there, else the command's own
        place = os.path.join(self.tmp, "it's here")
        os.makedirs(place)
        here = os.path.realpath(place)
        for variable in UNSET_NAMES:
            self.env[variable] = HOOK
        run = {"作業場所": sq(place), **UNSET}
        shown = "sh -c 'echo \"${SLACK_WEBHOOK_TEAM+seen}${SLACK_WEBHOOK_PC+seen}|$1\"; pwd -P' sh 'a b;c'"
        self.assertEqual(self.sh(GIT_CODE_PERL, {**run, "コマンド": shown}).stdout, f"|a b;c\n{here}\n")
        self.assertEqual(self.sh(GIT_CODE_PERL, {**run, "コマンド": "pwd -P"}).stdout, here + "\n")
        ran = os.path.join(self.tmp, "ran")
        gone = self.sh(GIT_CODE_PERL, {**run, "作業場所": sq(os.path.join(self.tmp, "gone")), "コマンド": f"touch '{sq(ran)}'"}, ok=False)
        self.assertEqual(gone.returncode, 125)
        self.assertFalse(os.path.exists(ran), "nothing runs when the place is not there")
        # one word with a shell's `;` in it is a program's name, not a shell line: not there (127), and nothing after the `;` runs
        self.assertEqual(self.sh(GIT_CODE_PERL, {**run, "コマンド": "'true; touch ran'"}, ok=False).returncode, 127)
        self.assertFalse(os.path.exists(os.path.join(place, "ran")))
        self.assertEqual(self.sh(GIT_CODE_PERL, {**run, "コマンド": "sh -c 'exit 3'"}, ok=False).returncode, 3)
        # a command line with `&&` goes as `bash -c '<コマンド>'`, its `'` as `'\\''`
        line = "printf '%s\\n' 'x y' && pwd -P"
        self.assertEqual(self.sh(GIT_CODE_PERL, {**run, "コマンド": f"bash -c '{sq(line)}'"}).stdout, f"x y\n{here}\n")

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

        table = {"作業場所": sq(place), **UNSET}
        log = self.hooked(self.clone)
        listed = self.sh(GIT_MARK_GIVEN, table, spans=given(changed)).stdout.strip()
        exact = self.sh(GIT_MARK_EXACT, table, spans=pairs(changed)).stdout.strip()
        self.assertEqual(listed, exact, "every path given is a file: the two marks agree")
        self.assertEqual(exact, blob(b"".join(name.encode() + b"\0" for name in new)), "the new files only: no tracked, ignored or ungiven file")
        for paths in (["dir"], ["dir/"], ["."], ["changed.txt", "dir"]):  # a directory brings every file under it: the marks differ
            with self.subTest(paths=paths):
                self.assertNotEqual(self.sh(GIT_MARK_GIVEN, table, spans=given(paths)).stdout, self.sh(GIT_MARK_EXACT, table, spans=pairs(paths)).stdout)
        self.unseen(log, lambda: self.sh(GIT_MARK_NEW, table, spans=pairs(changed)), "post-index-change")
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
        self.unseen(log, lambda: self.sh(GIT_STAGE, table, shell="zsh"), "post-index-change")  # Claude Code's shell may be zsh
        message = os.path.join(self.tmp, "message.txt")
        Path(message).write_text("PROJ-1: 直す\n\n本文\n\nAuto-Task: PROJ-1\n", encoding="utf-8")
        self.unseen(log, lambda: self.sh(GIT_COMMIT, {**table, "メッセージのファイル": sq(message)}),
                    "pre-commit", "prepare-commit-msg", "commit-msg", "post-commit", "reference-transaction")
        self.assertEqual(self.sh(GIT_COMMITTED_MARK, {**table, "分岐点": fork}).stdout.strip(), reviewed, "what was committed is what was reviewed")
        self.assertEqual(self.git(place, "status", "--porcelain"), "?? left.txt\n", "nothing reviewed is left out; the ungiven file stays out")
        self.assertEqual(sorted(self.git(place, "-c", "core.quotePath=false", "diff", "--no-renames", "--name-only", "-z", fork, "HEAD").split("\0")[:-1]),
                         sorted(["changed.txt", "gone.txt", "moved.txt", "moved-to.txt"] + new))
        log = self.sh(SKILL_LOG, table, cwd=self.clone).stdout
        self.assertIn("\nPROJ-1: 直す\n", log)
        self.assertIn("\nAuto-Task: PROJ-1\n", log)
        # a change made after the review goes into the next commit: the two marks differ, so it is not pushed
        reviewed = self.sh(GIT_REVIEWED_MARK, {**table, "分岐点": fork}).stdout.strip()
        Path(place, "keep.txt").write_text("changed after the review\n", encoding="utf-8")
        # with an empty list, the form without `unset <外す名前の並び> &&`: an `unset` with no name fails in zsh, so the
        # command would not run at all
        bare = {"unset <外す名前の並び> && ": ""}
        for shell in ("bash", "zsh"):
            self.sh(GIT_STAGE, table, spans=bare, shell=shell)
        self.assertNotEqual(self.sh(GIT_STAGE, {**table, "外す名前の並び": ""}, shell="zsh", ok=False).stderr, "")
        self.sh(GIT_COMMIT, {**table, "メッセージのファイル": sq(message)}, spans=bare)
        self.assertNotEqual(self.sh(GIT_COMMITTED_MARK, {**table, "分岐点": fork}).stdout.strip(), reviewed)


    @runs(GIT_MARK_GIVEN, GIT_MARK_EXACT, GIT_MARK_NEW, GIT_REVIEWED_MARK, GIT_STAGE, GIT_COMMIT, GIT_COMMITTED_MARK)
    def test_programs_of_gits_settings(self):  # git.md 「Webhook の環境変数を渡さない」: what an install may write into the shared config
        place = os.path.realpath(os.path.join(self.tmp, "auto-task.config"))
        self.git(self.clone, "worktree", "add", "-q", "--detach", place, "origin/main")
        log = config_programs(self, self.clone)
        Path(place, ".gitattributes").write_text("*.txt filter=leak diff=leak\n", encoding="utf-8")
        Path(place, "a.txt").write_text("changed\n", encoding="utf-8")
        Path(place, "new.txt").write_text("new\n", encoding="utf-8")
        for variable in UNSET_NAMES:
            self.env[variable] = HOOK
        table, paths = {"作業場所": sq(place), **UNSET}, ["new.txt"]
        pair = "':(literal)<パス>' ':(exclude,literal)<パス>/'"
        self.sh(GIT_MARK_GIVEN, table, spans={"'<パス>' '<パス>'": "'new.txt'"})
        self.sh(GIT_MARK_EXACT, table, spans={f"{pair} {pair}": "':(literal)new.txt' ':(exclude,literal)new.txt/'"})
        self.sh(GIT_MARK_NEW, table, spans={f"{pair} {pair}": "':(literal)new.txt' ':(exclude,literal)new.txt/'"})
        reviewed = self.sh(GIT_REVIEWED_MARK, {**table, "分岐点": self.base}).stdout
        self.sh(GIT_STAGE, table)
        message = os.path.join(self.tmp, "message.txt")
        Path(message).write_text("PROJ-1: fix\n\nAuto-Task: PROJ-1\n", encoding="utf-8")
        self.sh(GIT_COMMIT, {**table, "メッセージのファイル": sq(message)})
        self.assertEqual(self.sh(GIT_COMMITTED_MARK, {**table, "分岐点": self.base}).stdout, reviewed)
        ran = ran_programs(log)
        self.assertEqual([line for line in ran if line.endswith(" seen")], [], "no program of git's settings sees the URL")
        self.assertIn("clean", ran, "the clean filter ran on the work tree")
        self.assertNotIn("textconv", ran, "the marks run no textconv")

    @runs(GIT_STAGE, GIT_COMMIT, SKILL_LOG)
    def test_trailer_of_each_skill(self):  # AC-6: the commit ends with the skill's key from git.md's table, which git reads as a trailer
        self.assertIn(f"`{TRAILER}`", (REFERENCES / "git.md").read_text(encoding="utf-8"))
        for skill, values in SKILL_VALUES.items():
            with self.subTest(skill=skill):
                place = os.path.realpath(os.path.join(self.tmp, values["作業場所の印"] + "trailer"))
                self.git(self.clone, "worktree", "add", "-q", "--detach", place, "origin/main")
                table = {"作業場所": sq(place), **UNSET}
                Path(place, "a.txt").write_text(f"{skill}\n", encoding="utf-8")
                self.sh(GIT_STAGE, table)
                message = os.path.join(self.tmp, f"{skill}.txt")
                Path(message).write_text("PROJ-1: fix\n\n" + fill(TRAILER, {**values, "キー": "PROJ-1"}) + "\n", encoding="utf-8")
                self.sh(GIT_COMMIT, {**table, "メッセージのファイル": sq(message)})
                self.assertIn(f"\n{values['トレーラーのキー']}: PROJ-1\n", self.sh(SKILL_LOG, table, cwd=self.clone).stdout)
                for each in SKILL_VALUES.values():  # its own key only: the other skill's history reads nothing from it
                    key = each["トレーラーのキー"]
                    read = self.git(place, "log", "-1", f"--format=%(trailers:key={key},valueonly)").strip()
                    self.assertEqual(read, "PROJ-1" if key == values["トレーラーのキー"] else "", key)


def config_programs(case: unittest.TestCase, where: str) -> str:
    """Programs git runs from its settings (a clean filter, a textconv, an fsmonitor hook), written as an install could write
    them into the config the worktrees share: each writes its kind and whether a variable of UNSET_NAMES reached it. Returns
    the file they write to (`*.txt filter=leak diff=leak` in .gitattributes turns the filter and the textconv on)."""
    log = os.path.join(case.root, "programs.log")
    seen = "".join(f"${{{variable}+seen}}" for variable in UNSET_NAMES)
    fsmonitor = os.path.join(case.root, "fsmonitor")
    Path(fsmonitor).write_text(f"#!/bin/sh\necho \"fsmonitor {seen}\" >> {shlex.quote(log)}\nexit 1\n", encoding="utf-8")
    os.chmod(fsmonitor, 0o755)
    for key, value in (("filter.leak.clean", f"sh -c 'echo \"clean {seen}\" >> {shlex.quote(log)}; cat'"),
                       ("diff.leak.textconv", f"sh -c 'echo \"textconv {seen}\" >> {shlex.quote(log)}; cat \"$0\"'"),
                       ("core.fsmonitor", fsmonitor)):
        subprocess.run(["git", "-C", where, "config", key, value], check=True, env=case.env)
    Path(log).write_text("", encoding="utf-8")
    return log


def ran_programs(log: str) -> list[str]:
    """What config_programs' programs wrote: the kind of each that ran, with ` seen` after it when a variable reached it."""
    return [line.split()[0] + (" seen" if "seen" in line else "") for line in Path(log).read_text(encoding="utf-8").splitlines()]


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
                for line in self.sh(key, UNSET, cwd=self.clone).stdout.splitlines():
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
        return self.sh(GIT_FORM, {"ブランチ名": sq(name), "ブランチの接頭辞": SKILL_VALUES["task"]["ブランチの接頭辞"]}, ok=None).returncode == 0

    @runs(SKILL_LS_KEY, GIT_KEY)
    def test_branches_of_a_ticket(self):  # 「未着手」: the branches of one ticket's key and no other's; empty when there are none
        for name in ("claude/proj-1--fix", "claude/proj-1--other", "claude/proj-12--x", "claude/proj-1-x--y", "claude/owner-repo-3--a", "proj-1--z"):
            self.git(self.seed, "push", "-q", "origin", f"main:refs/heads/{name}")
        self.git(None, "clone", "-q", self.origin, self.clone)
        for ticket, expected in (("PROJ-1", ["refs/heads/claude/proj-1--fix", "refs/heads/claude/proj-1--other"]), ("owner/repo#3", ["refs/heads/claude/owner-repo-3--a"]),
                                 ("PROJ-7", [])):
            with self.subTest(ticket=ticket):
                key = self.sh(GIT_KEY, {"キー": sq(ticket)}).stdout
                result = self.sh(SKILL_LS_KEY, {"ブランチ名のキー": key, **UNSET}, cwd=self.clone)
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
            table = {"承認の commit_id": approved, "head の sha": head, "ベース": "main", **UNSET}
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
                merged = self.sh(HISTORY_MERGE_TREE, {"親1": parents[0], "親2": parents[1], **UNSET}, cwd=clone, ok=None)
                if merged.returncode != 0:
                    return False
                if merged.stdout.splitlines()[0] != self.sh(HISTORY_TREE, {"コミット": commit, **UNSET}, cwd=clone).stdout.strip():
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
        self.assertEqual(self.sh(CHECKS_PARENT_SHA, {"head の sha": first, **UNSET}, cwd=clone).stdout, self.base + "\n",
                         "a new PR's head: the commit before it is the base's head")
        self.git(clone, "switch", "-q", "-c", "base", "origin/main")
        moved = self.commit(clone, {"m.txt": "m\n"}, "the base moves on")
        self.git(clone, "push", "-q", "origin", "base:main")
        self.git(clone, "fetch", "-q", "origin")
        self.git(clone, "switch", "-q", "feature")
        self.git(clone, "merge", "-q", "--no-edit", "origin/main")
        merge = self.sha(clone, "HEAD")
        self.assertEqual(self.sh(CHECKS_BASE_SHA, {"ベース": "main"}, cwd=clone).stdout, moved + "\n")
        self.assertEqual(self.sh(CHECKS_PARENT_SHA, {"head の sha": merge, **UNSET}, cwd=clone).stdout, first + "\n", "a merge's first parent: the PR's side")



def recorder(case: unittest.TestCase, name: str, log: str, then: str) -> str:
    """A program for git's settings that writes `name`, with ` seen` after it when a variable of UNSET_NAMES reached it, to
    `log`, and then runs the shell code `then`. Returns its path."""
    seen = "".join(f"${{{variable}+seen}}" for variable in UNSET_NAMES)
    path = os.path.join(case.root, f"{name}-program")
    Path(path).write_text(f"#!/bin/sh\necho \"{name} {seen}\" >> {shlex.quote(log)}\n{then}\n", encoding="utf-8")
    os.chmod(path, 0o755)
    return path


@needs("git", "bash")
class SettingsProgramsTest(GitCase):
    """git.md 「Webhook の環境変数を渡さない」 and 「設定のプログラムを走らせない読み取り」, run: the git operations that start a
    program of git's settings (ssh's command for `ls-remote`, a merge driver for `merge-tree`) get none of the Webhook's
    variables, and the reads that run as they are (`log` with `log.showSignature` on and a signed commit, and the others)
    start no such program at all."""

    def setUp(self):
        super().setUp()
        self.log = os.path.join(self.root, "programs.log")
        Path(self.log).write_text("", encoding="utf-8")
        for variable in UNSET_NAMES:
            self.env[variable] = HOOK

    def ran(self) -> list[str]:
        """The programs that ran since the last call, each with ` seen` after it when a Webhook variable reached it."""
        found = [line.split()[0] + (" seen" if "seen" in line else "") for line in Path(self.log).read_text(encoding="utf-8").splitlines()]
        Path(self.log).write_text("", encoding="utf-8")
        return found

    @runs(HISTORY_LS_CLAUDE, SKILL_LS_CLAUDE, SKILL_LS_KEY)
    def test_ls_remote_through_ssh(self):  # core.sshCommand runs for a remote over ssh; it is given the remote's command to run here
        self.git(self.seed, "push", "-q", "origin", "main:refs/heads/claude/proj-1--fix")
        self.git(None, "clone", "-q", self.origin, self.clone)
        ssh = recorder(self, "ssh", self.log, 'for last; do :; done\nexec sh -c "$last"')
        self.git(self.clone, "config", "core.sshCommand", ssh)
        self.git(self.clone, "config", "ssh.variant", "simple")
        self.git(self.clone, "config", "remote.origin.url", f"ssh://example.invalid{self.origin}")
        for key, table in ((HISTORY_LS_CLAUDE, UNSET), (SKILL_LS_CLAUDE, UNSET), (SKILL_LS_KEY, {"ブランチ名のキー": "proj-1", **UNSET})):
            with self.subTest(file=key[0], command=key[1][:60]):
                listed = self.sh(key, table, cwd=self.clone).stdout
                self.assertEqual([line.split("\t")[1] for line in listed.splitlines()], ["refs/heads/claude/proj-1--fix"])
                self.assertEqual(self.ran(), ["ssh"], "ssh's command ran, and saw no Webhook variable")
        # without the subshell that takes them out, the same command hands them to it: what this test would see
        subprocess.run(["git", "-C", self.clone, "ls-remote", "origin"], env=self.env, check=True, capture_output=True)
        self.assertEqual(self.ran(), ["ssh seen"])

    @runs(HISTORY_MERGE_TREE)
    def test_merge_tree_with_a_merge_driver(self):  # a merge driver of the settings runs on a file both sides changed
        if git_version() < (2, 38):
            self.skipTest("git merge-tree --write-tree は git 2.38 から")
        self.commit(self.seed, {".gitattributes": "*.txt merge=leak\n"}, "attributes")
        self.git(self.seed, "push", "-q", "origin", "main")
        ours = self.branch("ours", {"a.txt": "ours\n"}, "ours")
        theirs = self.branch("theirs", {"a.txt": "theirs\n"}, "theirs")
        self.git(None, "clone", "-q", self.origin, self.clone)
        driver = recorder(self, "driver", self.log, "exit 0")
        self.git(self.clone, "config", "merge.leak.driver", f"{driver} %O %A %B")
        merged = self.sh(HISTORY_MERGE_TREE, {"親1": ours, "親2": theirs, **UNSET}, cwd=self.clone)
        self.assertTrue(merged.stdout.strip())
        self.assertEqual(self.ran(), ["driver"], "the merge driver ran, and saw no Webhook variable")
        subprocess.run(["git", "-C", self.clone, "merge-tree", "--write-tree", ours, theirs], env=self.env, check=True, capture_output=True)
        self.assertEqual(self.ran(), ["driver seen"], "without the subshell, it would")

    @runs(HISTORY_TRAILERS, SKILL_LOG, HISTORY_PARENT_ON_BASE, CHECKS_BASE_SHA, PREPARE_IS_SHALLOW, PREPARE_TOPLEVEL, GIT_TOPLEVEL,
          SKILL_MERGE_BASE)
    def test_reads_that_run_as_they_are(self):  # every program of git's settings set, and a signed commit: none of them runs
        self.git(None, "clone", "-q", self.origin, self.clone)
        clone = self.clone
        hooks = self.hooked(clone)
        programs = config_programs(self, clone)
        Path(clone, ".gitattributes").write_text("*.txt filter=leak diff=leak merge=leak\n", encoding="utf-8")
        Path(clone, "a.txt").write_text("changed in the work tree\n", encoding="utf-8")
        for key, value in (("gpg.program", recorder(self, "gpg", self.log, "exit 1")), ("log.showSignature", "true"),
                           ("core.sshCommand", recorder(self, "ssh", self.log, "exit 1")),
                           ("credential.helper", recorder(self, "credential", self.log, "exit 0")),
                           ("merge.leak.driver", recorder(self, "driver", self.log, "exit 0")),
                           ("core.pager", recorder(self, "pager", self.log, "cat")), ("trailer.auto-task.cmd", recorder(self, "trailer", self.log, "exit 0"))):
            self.git(clone, "config", key, value)
        tree, parent = self.git(clone, "rev-parse", "origin/main^{tree}", "origin/main").split()
        signed = subprocess.run(["git", "-C", clone, "hash-object", "-t", "commit", "-w", "--stdin"], env=self.env, check=True, capture_output=True, text=True,
                                input=f"tree {tree}\nparent {parent}\nauthor a <a@example.invalid> 1700000000 +0000\ncommitter a <a@example.invalid> 1700000000 +0000\n"
                                      "gpgsig -----BEGIN PGP SIGNATURE-----\n \n iQ==\n -----END PGP SIGNATURE-----\n\nsigned\n\nAuto-Task: PROJ-1\n").stdout.strip()
        self.git(clone, "update-ref", "refs/remotes/origin/claude/proj-1--signed", signed)
        # the person's own git log, as git.md says it would: gpg.program runs for the signature
        subprocess.run(["git", "-C", clone, "log", "--format=%H", "-1", signed], env=self.env, check=True, capture_output=True)
        self.assertEqual(self.ran(), ["gpg seen"])
        Path(hooks).write_text("", encoding="utf-8")
        Path(programs).write_text("", encoding="utf-8")
        trailers = self.sh(HISTORY_TRAILERS, {"既定のブランチ": "main", "ブランチ": "claude/proj-1--signed"}, cwd=clone).stdout
        self.assertEqual(trailers, f"{signed} PROJ-1\n")
        self.assertTrue(self.sh(SKILL_LOG, {"作業場所": sq(clone)}, cwd=clone).stdout.startswith(self.sha(clone, "HEAD") + "\n"))
        self.assertEqual(self.sh(HISTORY_PARENT_ON_BASE, {"親": parent, "ベース": "main"}, cwd=clone).returncode, 0)
        self.assertEqual(self.sh(CHECKS_BASE_SHA, {"ベース": "main"}, cwd=clone).stdout, parent + "\n")
        self.assertEqual(self.sh(PREPARE_IS_SHALLOW, cwd=clone).stdout, "false\n")
        self.assertEqual(self.sh(PREPARE_TOPLEVEL, cwd=clone).stdout.strip(), os.path.realpath(clone))
        self.assertEqual(self.sh(GIT_TOPLEVEL, {"作業場所": sq(clone)}).stdout.strip(), os.path.realpath(clone))
        self.assertEqual(self.sh(SKILL_MERGE_BASE, {"作業場所": sq(clone), "ベース": "main"}).stdout, parent + "\n")
        self.assertEqual((self.ran(), Path(hooks).read_text(encoding="utf-8"), Path(programs).read_text(encoding="utf-8")), ([], "", ""),
                         "no hook and no program of git's settings ran")

    @runs(HISTORY_TRAILERS, SKILL_LOG)
    def test_logs_in_a_partial_clone_with_a_mailmap_blob(self):  # log.mailmap is on by default; mailmap.blob names a blob a partial clone lacks
        self.commit(self.seed, {".mailmap": "A <a@example.invalid> <b@example.invalid>\n"}, "mailmap")
        self.git(self.seed, "push", "-q", "origin", "main")
        fix = self.branch("claude/proj-1--fix", {"b.txt": "b\n"}, "fix\n\nAuto-Task: PROJ-1")
        self.git(self.origin, "config", "uploadpack.allowFilter", "true")
        self.git(None, "clone", "-q", "--no-checkout", "--filter=blob:none", f"file://{self.origin}", self.clone)
        # the program that fetches what the partial clone lacks (as ssh's command would for a remote over ssh), all on this machine
        self.git(self.clone, "config", "remote.origin.uploadpack", recorder(self, "upload-pack", self.log, 'exec git upload-pack "$@"'))
        self.git(self.clone, "config", "mailmap.blob", "origin/main:.mailmap")
        trailers = self.sh(HISTORY_TRAILERS, {"既定のブランチ": "main", "ブランチ": "claude/proj-1--fix"}, cwd=self.clone).stdout
        self.assertEqual(trailers, f"{fix} PROJ-1\n")
        self.assertTrue(self.sh(SKILL_LOG, {"作業場所": sq(self.clone)}, cwd=self.clone).stdout.startswith(self.sha(self.clone, "HEAD") + "\n"))
        self.assertEqual(self.ran(), [], "with --no-mailmap, log fetches nothing and runs no program")
        # the same log without --no-mailmap fetches the blob, through the program, with the Webhook's variables: what this test would see
        subprocess.run(["git", "-C", self.clone, "log", "--no-show-signature", "--format=%H", "-1", "origin/main"], env=self.env, check=True,
                       capture_output=True)
        self.assertEqual(self.ran(), ["upload-pack seen"])

    @runs(SETTINGS_CALL)
    def test_remote_get_url_in_settings_sh(self):  # settings.sh's `git remote get-url origin` runs before the names are known
        self.git(None, "clone", "-q", self.origin, self.clone)
        hooks = self.hooked(self.clone)
        programs = config_programs(self, self.clone)
        for key, value in (("core.sshCommand", recorder(self, "ssh", self.log, "exit 1")), ("credential.helper", recorder(self, "credential", self.log, "exit 0")),
                           ("gpg.program", recorder(self, "gpg", self.log, "exit 1")), ("core.askPass", recorder(self, "askpass", self.log, "exit 1")),
                           ("remote.origin.uploadpack", recorder(self, "upload-pack", self.log, "exit 1")),
                           ("core.pager", recorder(self, "pager", self.log, "cat")), ("log.showSignature", "true"),
                           (f"url.ssh://git@{HOST}/{OWNER}/.insteadOf", os.path.dirname(self.origin) + "/")):
            self.git(self.clone, "config", key, value)
        Path(hooks).write_text("", encoding="utf-8")
        Path(programs).write_text("", encoding="utf-8")
        result = self.sh(SETTINGS_CALL, {"このスキルのディレクトリ": sq(str(TASK))}, spans={CALL_TAIL: " --"}, cwd=self.clone)
        self.assertEqual(json.loads(result.stdout)["repository"], f"{HOST}/{OWNER}/origin", "the URL, rewritten by insteadOf, was read")
        self.assertEqual((self.ran(), Path(hooks).read_text(encoding="utf-8"), Path(programs).read_text(encoding="utf-8")), ([], "", ""),
                         "no hook and no program of git's settings ran")


if __name__ == "__main__":
    unittest.main()
