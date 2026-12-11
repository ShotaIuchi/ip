#!/usr/bin/env python3
"""PreToolUse hook: let the inbox skills run unattended without permission prompts, and nothing else.

While `autoAllow` is true in ~/.config/ip-inbox/config.json and the config is in the shape of
skills/ask/references/store.md 「設定ファイル」 (the same rules as the skills), this returns "allow" for the calls the list
below names, and says nothing for every other call: those go through the usual permission flow. A deny or ask rule in
the settings still applies after an allow. A Bash call whose text holds a path of a script of this plugin and is neither
a fixed form nor one command that only reads gets "deny", whatever the config, so that a value an answerer wrote does
not get out of a here-document and run (./shell.py finds the path; the list says what counts and what is not found).
The list is the one source of what passes (with the spec); README.md and skills/setup/SKILL.md copy it word for word,
and the tests compare them.

通すもの:
- 設定の `servers.artifacts` のサーバーの、受け箱の操作のツール（`db_get`・`db_list`・`db_query`・`db_write`・`db_whoami`・
  `db_profiles`・`upload_asset`・`delete_asset`・`list_assets`・`get_artifact`）で、入力の `slug` が設定にある受け箱（用意の済んだもの）の
  `slug` か `url` のもの。`upload_asset` は、各ファイルのキーが `path`・`name`（と、`path` のファイルの URI と同じ `uri`）だけで、
  `path` が、呼んだ作業ディレクトリの写しの置き場所（`.ip-inbox-copies/`）の直下のディレクトリにある、`scan.py` の作った材料の写しで、
  材料の確かめ（種類・大きさ・認証の値によくある形）を通り、`name` の拡張子が中身から決めたものと同じときだけ
- `db_write` は、無人で動く `ask`・`check`・`close` が書くものだけ: 書き込み先ごとに決めた `op` と `data` の形（`decisions` の新しい問いの `set`、
  `notifiedAt`・受け取り・形の違う答え（`invalid`）だけ・閉じることの `update`、`delete`。`keys` の `{"decision"}` と `uploads` の
  `{"assets"}` の `set`・`update`・`delete`。答えの `delete`）に、キーだけでなく値の形（`record.md` の型。時刻は文字、エポック秒は整数、
  写しは写しの項目と型、一覧は写しの一覧で決まった数まで）まで合い、
  どこにも項目を消す印（`__delete__`）が無く、`update`・`delete` に版があり、書く値が認証の値によくある形に当たらないときだけ（スキルが
  書く前に通す `record.py write` と同じ決まり）。答えた人の目印と答えの `set`・`update` と、`meta/settings` への書き込みは通さない
- 設定の `servers.slack` のサーバーの `slack_send_message` で、送り先が受け箱の `notify` で、本文が `record.py notice` の作る決まった2行
  （その受け箱の名前とページの URL。1行目の問いの部分は、表示できない文字を除くなど `record.py` の決まりで変えたあとの文字だけを ` で
  囲んだもの）で、認証の値によくある形に当たらないもの
- `scan.py`（調べる形）と `record.py`（`write`・`judge`・`answer`・`notice`・`name`）と `copies.py`（呼んだ作業ディレクトリの写しの
  置き場所の直下のディレクトリを消す `--clean`）と `clock.py`（`now` と `wait <1〜5>`）を決まった形で呼ぶ Bash（シェルの区切りや置き換えを
  含まず、入力を渡すヒアドキュメントは終わりの印が `INBOX_EOF_<clock.py の mark>` で中身が1行の JSON だけのもの）。`date` などほかの
  コマンドと、サンドボックスを外す指定（`dangerouslyDisableSandbox`）があるものは通さない。コマンドの文字のどこか（ヒアドキュメントの本文・
  引用の中・置き換えの中も含む）にこのプラグインのスクリプトのパス（引用の文字を除いて探す、同じファイルを指す `/` を含む語。絶対・`~`・
  作業ディレクトリからの相対）があり、決まった形でも1つの読むだけのコマンドでもない Bash には、設定によらず拒否を返す。1つの読むだけの
  コマンドは、`|`・`;`・`&`・`<`・`>`・`$`・`` ` ``・`(`・`)`・`{`・`}`・改行を含まず、最初の語（前に代入を置かない）が `shell.py` の
  `READERS` にあるもの（`git` は `GIT_READS` のサブコマンドで `-c`・`--config-env`・`--exec-path` が無く `grep` に `-O` が無いとき、`rg` は
  `--pre`・`--hostname-bin` が無いとき、`less`・`more` は `+`・`-k` などが無いとき）。書き方は読み解かず、分からないものは止める側に倒す
  （`cat <スクリプト> | head` や、本文にパスを書いたヒアドキュメントも止まる。`--plugin-dir` で作業中のプラグインを読み込んでいる間は、
  作業中のファイルも当たる）。`cd` してからの相対パスや、変数・置き換え・グロブで組んだパスは見つけられないので、この拒否は見張りであって
  保証ではない
- 設定ファイルと、このプラグインのファイル（リンクを解決したパスがプラグインの中にあるもの）の Read
- どれも、ツールごとに決めた入力のキーのほかを含めば通さない。設定に `servers` が無ければ、MCP のツールは何も通さない
"""

from __future__ import annotations

import json
import os
import re
import stat
import sys
from pathlib import Path, PurePath

sys.dont_write_bytecode = True  # leave no __pycache__ in the plugin's directory
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import copies  # noqa: E402  (../scripts/copies.py: the copies of materials, made by scan.py)
import record  # noqa: E402  (../scripts/record.py: the shapes of what the unattended skills write)
import scan  # noqa: E402  (../scripts/scan.py: the credential shapes and what a material's bytes are)
import shell  # noqa: E402  (./shell.py: whether a Bash command holds a path of a script, or only reads)

PLUGIN = Path(__file__).resolve().parent.parent
SCAN, RECORD, COPIES, CLOCK = (PLUGIN / "scripts" / name for name in ("scan.py", "record.py", "copies.py", "clock.py"))
CONFIG = Path.home() / ".config" / "ip-inbox" / "config.json"

# Each tool the hook may allow -> the input keys it may have (any other key: say nothing).
ARTIFACT_TOOLS = {
    "db_get": {"slug", "path", "cursor"}, "db_list": {"slug", "collection", "cursor", "limit"},
    "db_query": {"slug", "collection", "cursor", "limit", "where", "orderBy"},
    "db_write": {"slug", "ops", "idempotencyKey", "shared_live"}, "db_whoami": {"slug"}, "db_profiles": {"slug", "ids"},
    "upload_asset": {"slug", "files", "shared_live", "artifact_title"},
    "delete_asset": {"slug", "id", "shared_live", "artifact_title"},
    "list_assets": {"slug", "after", "limit"}, "get_artifact": {"slug"},
}
SLACK_TOOL = "slack_send_message"
OTHER_TOOLS = {SLACK_TOOL: {"channel_id", "message"}, "Read": {"file_path", "offset", "limit"},
               "Bash": {"command", "description", "timeout", "dangerouslyDisableSandbox"}}

SCRIPT = r"python3 '([^']+)'"
# where the here-document of scan.py and record.py ends: a mark of clock.py's, new for each run (store.md 「スクリプト」)
HERE = r" <<'(INBOX_EOF_[a-z0-9]{8})'"
SCAN_LINE = re.compile(SCRIPT + r"((?: --file '[^']+')*)" + HERE)
RECORD_LINE = re.compile(SCRIPT + r" (?:write|judge|answer|notice|name)" + HERE)
CLEAN_LINE = re.compile(SCRIPT + r" --clean '([^']+)'")  # copies.py
CLOCK_LINE = re.compile(SCRIPT + r" (?:now|wait [1-5])")
SERVER = re.compile(r"[A-Za-z0-9_-]+")
UPLOAD_FILES, UPLOAD_BYTES = 25, 64 * 1024 * 1024  # what upload_asset takes in one call
# The scripts as files ((st_dev, st_ino)) and their paths, which shell.py looks for in a Bash command
SCRIPT_FILES = frozenset((found.st_dev, found.st_ino) for found in map(os.stat, (SCAN, RECORD, COPIES, CLOCK)))
SCRIPT_PATHS = tuple(str(path) for path in (SCAN, RECORD, COPIES, CLOCK))
REFUSED = ("inbox: a command that holds a path of the inbox plugin's script and is neither in a fixed form (store.md "
           "「スクリプト」: the end mark INBOX_EOF_<clock.py's mark>, one line of JSON in the here-document, no other "
           "command) nor one command that only reads")


def read_config() -> str:
    """The config file's text. It is opened without waiting and read only when it is a regular file, so a FIFO or a
    device in its place cannot hold the hook (and every call it is asked about) waiting."""
    descriptor = os.open(CONFIG, os.O_RDONLY | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise OSError("the config is not a regular file")
        return handle.read().decode("utf-8")


def load_config() -> dict | None:
    """The config while autoAllow is true and it is in shape (store.md 「設定ファイル」の「読めないとき」); else None."""
    try:
        config = json.loads(read_config())
    except (OSError, ValueError):
        return None
    if not isinstance(config, dict) or not isinstance(config.get("boxes"), dict):
        return None
    boxes = config["boxes"]
    for name, box in boxes.items():
        if not isinstance(box, dict) or not record.box_name_fits(name):
            return None
        url, slug, notify = box.get("url"), box.get("slug"), box.get("notify")
        if not (isinstance(url, str) and url.startswith("https://") and isinstance(slug, str) and slug):
            return None
        if (notify is not None and not isinstance(notify, str)) or not isinstance(box.get("declared", False), bool):
            return None
    default = config.get("default")
    if "default" in config and not (isinstance(default, str) and default in boxes):
        return None
    if not isinstance(config.get("autoAllow", False), bool):
        return None
    if "servers" in config:
        servers = config["servers"]
        if not isinstance(servers, dict) or not isinstance(servers.get("artifacts"), str):
            return None
        slack = servers.get("slack")
        if not SERVER.fullmatch(servers["artifacts"]):
            return None
        if slack is not None and not (isinstance(slack, str) and SERVER.fullmatch(slack)):
            return None
    return config if config.get("autoAllow") is True else None


def tool_names(config: dict) -> dict[str, str]:
    """The full tool name -> its short name, for the tools this config lets the hook allow."""
    names = {"Bash": "Bash", "Read": "Read"}
    servers = config.get("servers")
    if servers:
        names.update({f"mcp__{servers['artifacts']}__{tool}": tool for tool in ARTIFACT_TOOLS})
        if servers.get("slack"):
            names[f"mcp__{servers['slack']}__{SLACK_TOOL}"] = SLACK_TOOL
    return names


def upload_call(args: dict, root) -> bool:
    """Each file is a copy scan.py made in root's copy place, whose bytes still pass its checks, named for its kind.
    Past what upload_asset takes in one call (UPLOAD_FILES files, UPLOAD_BYTES in all) it says nothing, before checking
    any bytes: the checks then take about 13 to 18 s at most (measured), well within the hook's 60 s."""
    files = args.get("files")
    if not isinstance(files, list) or not files or len(files) > UPLOAD_FILES:
        return False
    patterns, left, read = scan.load_patterns(), UPLOAD_BYTES, []
    for item in files:
        if not isinstance(item, dict) or not {"path", "name"} <= set(item) <= {"path", "name", "uri"}:
            return False
        path, name = item["path"], item["name"]
        if not isinstance(name, str) or scan.match_lines(name, patterns):
            return False
        reason, data = copies.read(path, root, min(scan.MAX_BYTES, left))
        if reason or len(data) > left or ("uri" in item and item["uri"] != Path(path).as_uri()):
            return False
        left -= len(data)
        read.append((name, data))
    for name, data in read:
        result = scan.inspect(data, patterns)
        if result["reason"] or result["findings"] or not name.lower().endswith(result["ext"]):
            return False
    return True


def write_call(args: dict) -> bool:
    """The ops are what the unattended ask, check and close write: record.py finds nothing wrong with them, by the
    rules the skills check them with (`record.py write`) before they send them."""
    return not record.write_problems(args.get("ops"), scan.load_patterns())


def artifact_call(tool: str, args: dict, boxes: dict, root) -> bool:
    slug = args.get("slug")
    if not isinstance(slug, str) or not any(slug in (box["slug"], box["url"]) for box in boxes.values()):
        return False
    if tool == "upload_asset":
        return upload_call(args, root)
    if tool == "db_write":
        return write_call(args)
    return True


def slack_call(args: dict, boxes: dict) -> bool:
    """The message is the notice `record.py notice` makes for a box whose notify is the channel (record.is_notice)."""
    channel, message, patterns = args.get("channel_id"), args.get("message"), scan.load_patterns()
    return isinstance(channel, str) and any(
        box.get("notify") == channel and record.is_notice(message, name, box["url"], patterns) for name, box in boxes.items())


def is_script(given: str, script: Path) -> bool:
    return os.path.isabs(given) and Path(given).resolve() == script.resolve()


def fixed_form(command: str) -> bool | None:
    """Whether a Bash command is a fixed form of store.md 「スクリプト」 (True, or None when it is one only if its copy place
    is in the working directory's), or not (False): one line of clock.py or copies.py, or three lines: scan.py or
    record.py with a here-document, the one line of JSON it gives, and its end mark. Empty lines after it change nothing."""
    if "\r" in command or "\x00" in command:
        return False
    lines = command.split("\n")  # the shell ends a command and a line of a here-document only at \n
    while lines and lines[-1] == "":
        lines.pop()
    if len(lines) == 1:
        clock, clean = CLOCK_LINE.fullmatch(lines[0]), CLEAN_LINE.fullmatch(lines[0])
        if clock:
            return is_script(clock.group(1), CLOCK)
        return None if clean and is_script(clean.group(1), COPIES) else False
    first, script = (SCAN_LINE.fullmatch(lines[0]), SCAN) if lines else (None, SCAN)
    if first is None and lines:
        first, script = RECORD_LINE.fullmatch(lines[0]), RECORD
    if first is None or len(lines) != 3 or lines[2] != first.group(first.lastindex):
        return False
    try:
        json.loads(lines[1])
    except ValueError:
        return False
    return is_script(first.group(1), script)


def bash_call(args: dict, root) -> bool:
    command = args.get("command")
    if args.get("dangerouslyDisableSandbox", False) is not False or not isinstance(command, str):
        return False
    form = fixed_form(command)
    if form is None:  # copies.py --clean: only the copy place of the working directory the call comes from
        return copies.in_place(CLEAN_LINE.fullmatch(command.rstrip("\n")).group(2), root)
    return form


def denied(event) -> str | None:
    """The reason for refusing a Bash call whose text holds a path of a script of this plugin and is neither a fixed form
    nor one command that only reads (shell.py), or None (also for a path it cannot find: see the top)."""
    if not isinstance(event, dict) or event.get("tool_name") != "Bash" or not isinstance(event.get("tool_input"), dict):
        return None
    command = event["tool_input"].get("command")
    if not isinstance(command, str) or fixed_form(command) is not False or shell.reads_only(command):
        return None
    return REFUSED if shell.holds(command, event.get("cwd"), SCRIPT_FILES, SCRIPT_PATHS) else None


def read_call(args: dict) -> str | None:
    """Read of the config file or of a file of this plugin. The path counts as that file only when it is so both as
    the OS opens it (links followed before `..`) and as it reads once `..` is taken out first."""
    path = args.get("file_path")
    if not isinstance(path, str) or not os.path.isabs(path) or "\x00" in path:
        return None
    seen = {os.path.realpath(path), os.path.realpath(os.path.normpath(path))}
    if seen == {os.path.realpath(CONFIG)} and os.path.normpath(path) == os.path.normpath(CONFIG):
        return "inbox: the config file"
    if all(PurePath(real).is_relative_to(PLUGIN) and Path(real) != PLUGIN for real in seen):
        return "inbox: a file of the inbox plugin"
    return None


def decide(event) -> str | None:
    """The reason for allowing the call, or None to say nothing."""
    if not isinstance(event, dict):
        return None
    tool, args, root = event.get("tool_name"), event.get("tool_input"), event.get("cwd")
    if not isinstance(tool, str) or not isinstance(args, dict):
        return None
    config = load_config()
    name = tool_names(config).get(tool) if config else None
    if name is None or set(args) - {**ARTIFACT_TOOLS, **OTHER_TOOLS}[name]:
        return None
    if name == "Read":
        return read_call(args)
    if name == "Bash":
        return "inbox: the fixed scan.py, record.py, copies.py or clock.py command" if bash_call(args, root) else None
    boxes = {box_name: box for box_name, box in config["boxes"].items() if box.get("declared", True)}
    if name == SLACK_TOOL:
        return "inbox: the notice of a question" if slack_call(args, boxes) else None
    return "inbox: an inbox's Artifact" if artifact_call(name, args, boxes, root) else None


def main() -> None:
    try:
        event = json.load(sys.stdin)
    except Exception:  # no event to read: say nothing, so the usual permission prompt applies
        return
    try:
        refused = denied(event)
    except Exception:  # the deny cannot tell: a Bash call is refused (what is not known is refused), others pass on
        refused = REFUSED if isinstance(event, dict) and event.get("tool_name") == "Bash" else None
    try:
        reason = None if refused else decide(event)
    except Exception:  # anything unexpected: say nothing, so the usual permission prompt applies
        return
    if refused or reason:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny" if refused else "allow",
            "permissionDecisionReason": refused or reason,
        }}))


if __name__ == "__main__":
    main()
