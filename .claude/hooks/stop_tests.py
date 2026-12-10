#!/usr/bin/env python3
"""Stop hook for this repository: run the tests before Claude ends its turn, and keep it working while they fail.

Claude Code runs this in the session's current directory (code.claude.com/docs/en/hooks). It works on the checkout that
holds that directory (a worktree too), and only when that checkout has this script and `tests/`.

- The tests run only when the working tree differs from the last run: the mark is the path and content of every file
  that git lists (tracked and untracked, not ignored), so a turn that changed nothing costs nothing.
- When they fail, the summary goes to stderr with exit code 2, which keeps Claude working on it.
- A failure is reported once per state of the working tree. Stopping again with nothing changed (Claude cannot fix it and
  says so) tells the person in a message and lets the turn end, so a failure that needs them never loops.
The last mark and result are kept in the checkout's own git directory (`git rev-parse --git-path`), outside the tree.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

COMMAND = ["-m", "unittest", "discover", "-s", "tests"]
SHOWN = "PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests"
TIME_LIMIT = 270  # seconds; the hook's own timeout in .claude/settings.json is longer, so a hang is reported, not dropped
STATE = "claude-stop-tests.json"
SUMMARY_LIMIT = 4000


def git(root: Path | None, *args: str) -> str:
    """git with none of the person's or the system's settings (a global excludes file would hide files from the mark)."""
    with tempfile.TemporaryDirectory() as home:
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", HOME=home, XDG_CONFIG_HOME=home)
        return subprocess.run(["git", *(["-C", str(root)] if root else []), *args], env=env,
                              capture_output=True, text=True, check=True).stdout


def checkout() -> Path | None:
    """The root of the checkout this session works in, if it is one of this repository's checkouts."""
    try:
        root = Path(git(None, "rev-parse", "--show-toplevel").strip())
    except (OSError, subprocess.CalledProcessError):
        return None
    return root if (root / ".claude" / "hooks" / "stop_tests.py").is_file() and (root / "tests").is_dir() else None


def mark(root: Path) -> str:
    """A hash of the path and content of every file git lists; a deleted tracked file counts as missing."""
    digest = hashlib.sha256()
    names = git(root, "-c", "core.quotePath=false", "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    for name in sorted(set(filter(None, names.split("\0")))):
        path = root / name
        digest.update(name.encode() + b"\0")
        if path.is_symlink():
            digest.update(b"link\0" + os.readlink(path).encode() + b"\0")
        elif path.is_file():
            digest.update(b"file\0" + hashlib.sha256(path.read_bytes()).digest())
        else:
            digest.update(b"missing\0")
    return digest.hexdigest()


def summary(output: str) -> str:
    """The failing tests by name, then the end of the output, cut to SUMMARY_LIMIT characters."""
    lines = output.splitlines()
    names = [line for line in lines if line.startswith(("FAIL: ", "ERROR: "))]
    head = "\n".join(names[:30] + ([f"…ほか {len(names) - 30} 件"] if len(names) > 30 else []))
    tail = "\n".join(lines[-60:])
    room = max(SUMMARY_LIMIT - len(head) - 10, 500)
    return f"{head}\n\n{tail[-room:]}" if head else tail[-SUMMARY_LIMIT:]


def main() -> int:
    sys.stdin.read()  # the hook input; nothing in it is needed, but read it so the writer never blocks
    root = checkout()
    if root is None:
        return 0
    state_path = Path(git(root, "rev-parse", "--path-format=absolute", "--git-path", STATE).strip())
    current = mark(root)
    try:
        last = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        last = {}
    if last.get("mark") == current:
        if not last.get("passed"):
            print(json.dumps({"systemMessage": f"テストは失敗したままです（前回から作業ツリーは変わっていません）。`{SHOWN}` で確かめられます。"},
                             ensure_ascii=False))
        return 0

    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    try:
        run = subprocess.run([sys.executable, *COMMAND], cwd=root, env=env, capture_output=True, text=True, timeout=TIME_LIMIT)
        passed, output = run.returncode == 0, run.stdout + run.stderr
    except subprocess.TimeoutExpired as stopped:
        partial = stopped.stderr.decode(errors="replace") if isinstance(stopped.stderr, bytes) else (stopped.stderr or "")
        passed, output = False, f"{partial}\n{TIME_LIMIT} 秒で終わらなかったので止めました。"
    state_path.write_text(json.dumps({"mark": current, "passed": passed}), encoding="utf-8")
    if passed:
        return 0
    print(f"テストが失敗しています（`{SHOWN}`）。原因を直してから終えるか、直せない・直すべきでないなら、"
          f"その理由と失敗しているテストをユーザーに伝えて終える。\n\n{summary(output)}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
