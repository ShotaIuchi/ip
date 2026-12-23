"""Checks on the inbox plugin (docs/specs/2026-12-09-inbox.md, AC-1 … AC-23).

SKILL.md and the reference files are instructions for an AI, and the page runs only inside claude.ai, so these tests cannot
run the skills or the page. They confirm the structure: the manifests, the marketplace entry and the README, the frontmatter,
the length limits and the order of the steps, that each skill points at the files it uses by relative paths that exist,
that setup declares exactly the agreed capabilities, that record.md carries the agreed paths, fields, states, result shape
and credential shapes (the same, in the same order, as secret-patterns.txt), and that no file holds a real value or a
credential. Checks on instructions look for the names and values the spec fixes, with whitespace collapsed, rather than for
sentences. The page template is read as text with the comments taken out of its code: it uses none of the forbidden
functions and navigations, puts values into the page only as text, and lets only the checked results of safeUrl, blobUrl
and hashRef into URL attributes. inbox-data.js, which does not touch the screen, is also run under Node when Node is
installed, to check the states, the answer shape, the counts, filtering, sending and retrying by inputs and outputs.
The four scripts are run: scan.py on samples of every credential shape (also read as JavaScript reads them, under Node)
and on material files of each kind and place, copies.py on the copies scan.py makes, clock.py on its two forms, and
allow.py with a temporary HOME on calls it must allow and calls it must not, the writes the documents describe among them.
Every run has a temporary working directory, so no copy is left in the repository.
"""

from __future__ import annotations

import functools
import io
import itertools
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import textwrap
import time
import unicodedata
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INBOX = ROOT / "plugins" / "inbox"
SKILLS = INBOX / "skills"
SKILL_NAMES = ("setup", "ask", "check", "close", "answer")
SKILL = {name: SKILLS / name / "SKILL.md" for name in SKILL_NAMES}
REFERENCES = SKILLS / "ask" / "references"
RECORD, STORE, PATTERNS = REFERENCES / "record.md", REFERENCES / "store.md", REFERENCES / "secret-patterns.txt"
TEMPLATES = SKILLS / "setup" / "templates"
HTML, CSS, JS = TEMPLATES / "inbox.html", TEMPLATES / "inbox.css", TEMPLATES / "inbox.js"
DATA, PATTERNS_JS = TEMPLATES / "inbox-data.js", TEMPLATES / "inbox-patterns.js"
SCAN, COPIES, CLOCK = INBOX / "scripts" / "scan.py", INBOX / "scripts" / "copies.py", INBOX / "scripts" / "clock.py"
RECORD_PY = INBOX / "scripts" / "record.py"
ALLOW, HOOKS = INBOX / "hooks" / "allow.py", INBOX / "hooks" / "hooks.json"
SHELL = INBOX / "hooks" / "shell.py"
README = ROOT / "README.md"
CONFIG = "~/.config/ip-inbox/config.json"

# The declaration exactly as the spec's 「DB の形」 fixes it.
DECLARATION = {
    "db": {"rules": [
        {"path": "", "read": "view", "write": "owner"},
        {"path": "answers", "read": "view", "write": "owner"},
        {"path": "answers/{self}", "read": "view", "write": "interact"},
    ]},
    "user": {"scopes": ["profile"]},
    "assets": {},
}
PATHS = ("decisions/<問いの ID>", "answers/<答えた人の ID>", "answers/<答えた人の ID>/items/<答えの ID>", "meta/settings",
         "keys/<asker>/k/<key>", "uploads/<問いの ID>")
DECISION_FIELDS = ("schema", "asker", "key", "task", "title", "question", "background", "options", "recommended", "evidence",
                   "impact", "refs", "status", "createdAt", "notifiedAt",
                   "takenAt`・`adopted`・`conflicts`・`conflictsMore", "invalid`・`invalidMore",
                   "closedAt`・`closedEpoch`・`closeNote")
COPY_SHAPE = ('"ref"', '"by"', '"kind"', '"option"', '"note"', '"via"', '"receivedAt"')
ANSWER_FIELDS = ("decision", "kind", "option", "note", "at", "via")
STATES = ("未回答", "答えあり", "受け取り済み", "閉じた")
CHECK_RESULT = """- ID: <問いの ID>
  状態: 未回答 | 答えあり | 受け取り済み | 閉じた | 見つからない
  答え: <選ぶ | 直して採る | 文章で返す | 見送る>（選択肢: <id（JSON の文字列） | なし>）
  補足: <文（JSON の文字列） | なし>
  答えた人: <名前（JSON の文字列）>（<時刻>、<画面 | チャット>）
  食い違い: <N> 件（<種類>・<選択肢（JSON の文字列）>・<人（JSON の文字列）>・<時刻>、…[、ほか <M> 件]）| なし
  形の違う答え: <N> 件（使わない）| なし"""
UNUSABLE_LINE = "- 受け箱: 使えない（<理由>）"
# The idempotencyKey names of store.md, each with the skills that write with it (spec: 書き込みの決まり).
KEY_NAMES = {"ledger": {"ask"}, "ask": {"ask"}, "unledger": {"ask"}, "notified": {"ask"}, "take": {"check"},
             "invalid": {"check"}, "close": {"close"}, "purge": set(), "sweep": set(), "answer": {"answer"},
             "settings": {"setup"}}
BOX_NAME, BOX_URL, BOX_SLUG, BOX_NOTIFY = ("自動開発", "https://claude.ai/artifact/<id>", "11111111-2222-3333-4444-555555555555",
                                          "<channel>")
MISSING = object()  # a config key left out
CONFIG_FIELDS = {"boxes", "url", "slug", "notify", "declared", "default", "servers", "artifacts", "slack", "autoAllow"}
SLACK_MESSAGE = "受け箱「<名前>」に問いが来ました: `<タスクのキー> <問いの1行>`\n<ページの URL>#<問いの ID>"
MARK = "k3x9q7z2"  # a mark of `clock.py now`: the here-documents of store.md end at INBOX_EOF_<mark>
HOOK_TOOLS = {"db_get", "db_list", "db_query", "db_write", "db_whoami", "db_profiles", "upload_asset", "delete_asset",
              "list_assets", "get_artifact"}
URL_ATTRIBUTES = {"href", "src", "srcset", "srcdoc", "action", "formaction", "poster", "data", "cite", "background", "ping",
                  "xlink:href"}
URL_PROPERTIES = ("href", "src", "srcset", "srcdoc", "action", "formAction", "poster", "data", "cite", "background",
                  "ping", "codebase", "longDesc", "lowsrc", "dynsrc", "manifest", "profile")
STATE_NAMES = ("waiting", "answered", "taken", "closed")  # the page's names of STATES, in the same order
ASSIGN = r"(?:\*\*|<<|>>>?|&&|\|\||\?\?|[-+*/%&|^])?=(?![=>])"  # every assignment operator (not ==, === or =>)
# Elements that run, load or restyle what they hold
UNSAFE_TAGS = {"script", "iframe", "frame", "frameset", "object", "embed", "applet", "base", "meta", "link", "style",
               "svg", "math", "template", "portal"}
# Calls of Object that set no property by a name
OBJECT_CALLS = {"Object.entries", "Object.fromEntries", "Object.keys", "Object.values", "Object.hasOwn",
                "Object.freeze"}
# Calls that set properties by name: the name is checked in the key argument, or in the object literals given as sources
NAMED_SETTERS = {"Object.assign": "sources", "Object.defineProperties": "sources", "Object.defineProperty": "key",
                 "Reflect.set": "key", "Reflect.defineProperty": "key"}

# Samples for each line of secret-patterns.txt, in order: (texts the line must catch, texts no line may catch).
# The values are built from pieces so that no file of the repository holds one.
A, D = "a1B2c3D4e5", "0123456789"
SAMPLES = [
    (["ghp_" + A * 4, "ghs_" + A * 3], ["ghx_" + A * 4, "ghp_" + A]),
    (["github_pat_" + "11" + A * 3 + "_" + A], ["github_pat_" + "short"]),
    (["glpat-" + A * 2 + "_x", "gldt-" + A * 2, "glrt-" + A * 2], ["glpat-" + "abc", "glxx-" + A * 2]),
    (["ATATT" + "3x" + A * 3, "hf_" + A * 3, "pypi-" + "AgE" + A * 3, "SG." + "a" * 22 + "." + "b" * 43, "hvs." + A * 3,
      "dop_" + "v1_" + "a1" * 32, "glsa_" + "B" * 32 + "_" + "0a1b2c3d", "glc_" + A * 4],
     ["hf_" + "short", "my-hf_" + A * 3, "SG." + "short.x", "hvs." + "short", "ATATT" + "x", "pypi-" + "abc" + A * 3]),
    (["xoxb-" + D + "-" + A, "xoxe.xoxp-" + "1-" + A * 2, "xoxe-" + "1-" + A * 2], ["xoxz-" + D + A, "xoxb-" + "1"]),
    (["xapp-" + "1-" + "A" + D + "-" + A], ["xapp-" + "x-abc"]),
    (["AKIA" + "ABCDEFGHIJ" + "012345", "ASIA" + "ABCDEFGHIJ" + "012345"], ["AKIA" + "abc", "akia" + "abcdefghij012345"]),
    (["-----BEGIN RSA " + "PRIVATE KEY-----", "-----BEGIN OPENSSH " + "PRIVATE KEY-----", "-----BEGIN PGP " + "PRIVATE KEY BLOCK-----"],
     ["-----BEGIN PUBLIC " + "KEY-----"]),
    (["key: sk-" + A * 3, "sk-ant-" + "api03-" + A * 3], ["desk-" + A * 3, "task-" + A * 3, "sk-" + "short"]),
    (["sk_live_" + A * 3, "rk_live_" + A * 3, "sk_test_" + A * 2], ["risk_live_" + A * 3, "sk_live_" + "short"]),
    (["npm_" + A * 4], ["my_npm_" + A * 4, "npm_" + "short"]),
    (["AIza" + "B" * 35], ["AIza" + "B" * 10]),
    (["ya29." + A * 3], ["ya29." + "abc"]),
    (["eyJ" + "hbGciOiJIUzI1NiJ9" + ".eyJ" + "zdWIiOiIxMjM0NTY3ODkwIn0" + ".sig"], ["eyJ" + "abc.eyJabc."]),
    (["Authorization: Bearer " + A * 2, "bearer " + A * 2, "BEARER " + A * 2, "x\tBeArEr\t" + A * 2, "Bearer " + "abcdefgh~ijklmnop"],
     ["Bearer " + "token", "the bearer of news", "ADR: Bearer authentication-scheme を使うか", "Bearer " + "abcd1234"]),
    (["Authorization: Basic " + "dXNlcjpwYXNz", "authorization=Token " + A, '"Authorization": "basic ' + A + '"'],
     ["Authorization: Basic", "Authorization: Token auth", "Basic 認証を使う"]),
    (["https://user:" + "hunter2" + "@example.com/x", "postgres://app:" + "pw" + "@db.example.com/x"],
     ["https://example.com:8443/path", "mailto:user@example.com", "https://user@example.com/"]),
    (["https://bucket.example.com/x?X-Amz-" + "Signature=abc", "https://example.com/f?a=1&sig" + "=abc"],
     ["https://example.com/?design=1", "https://example.com/?signature_type=x"]),
    (["https://example.com/cb#access_" + "token=" + A, "https://example.com/?api_" + "key=" + A],
     ["https://example.com/?access_" + "token=short", "https://example.com/?token_type=bearer"]),
    (["https://hooks.slack.com/" + "services/" + "T000/B000/" + "X" * 24], ["https://hooks.slack.com/", "hooks.slack.com/apps"]),
    (["password = " + "hunter2hunter2", '"client_secret": "' + A + '"', "DB_PASSWORD=" + A, "PassWord = " + "hunter2hunter2",
      "SECRET_KEY: '" + A + "'", "Passwd=" + A, "secret=" + "abcd#efgh", "password: " + "P$ssw0rd!", "DB_PASSWORD=" + "$ecretPass99",
      "secret=" + "s3cr3t$$$xx", "password: " + "Welcome!Home", "password: " + "12345678"],
     ["password: <あなたのパスワード>", "password_hint = ${PASSWORD}", "secret: short", "パスワードは .env にある",
      "password = $DB_PASS", "password: $password", "Password: Important!", "password: 2026-12-10",
      "Password: required for every login screen?", "Passwords: 8文字以上にするか12文字以上にするか",
      "secret: Vaultに置くかSecretsManagerに置くか", "Password: required?", "secret: Vault/SecretsManager"]),
    (["GITHUB_TOKEN=" + A * 2, '"api_key": "' + A * 2 + '"', "ACCESS-KEY: " + A * 2, "auth_token = " + A * 2,
      "credential=" + A * 2, "PRIVATE_KEY='" + A * 2 + "'", "apiKey: " + A * 2, "token=" + "abcdefgh+ijklmnop",
      "token=" + "abcd$efgh" + A, "api_key: " + "Welcome!HomeAgainNow"],
     ["token: $GITHUB_TOKEN_2024", "token: Refresh-Rotation-Enabled!", "token を使う", "token: <あなたのトークン>", "api_key = ${API_KEY}", "Token: short", "the access token is in the vault",
      "credentials.json に置いた", "トークンは環境変数 GITHUB_TOKEN にある", "token: refresh-token-rotation を有効にするか",
      "credential: workload-identity-federation を使う", "token: refresh-token-rotation"]),
]


def repository_copies() -> set[Path]:
    """The copy place in the repository and everything in it. A person who uses the inbox here has one too."""
    place = ROOT / ".ip-inbox-copies"
    return {place, *place.rglob("*")} if place.exists() else set()


def setUpModule() -> None:
    global COPIES_BEFORE
    COPIES_BEFORE = repository_copies()


def tearDownModule() -> None:
    """The tests leave no copies in the repository: only what was not there before them counts."""
    left = sorted(map(str, repository_copies() - COPIES_BEFORE))
    if left:
        raise AssertionError(f"the tests left copies in the repository: {left}")


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def png(*chunks: tuple[bytes, bytes]) -> bytes:
    """A PNG of these (type, data) chunks, each with its length and CRC."""
    made = b"\x89PNG\r\n\x1a\n"
    for kind, data in chunks:
        made += len(data).to_bytes(4, "big") + kind + data + zlib.crc32(kind + data).to_bytes(4, "big")
    return made


def png_holding(raw: bytes) -> bytes:
    """A PNG with raw in a chunk of its own: its chunks fill its bytes up to IEND, as scan.py takes a PNG only so."""
    return png((b"raWb", raw), (b"IEND", b""))


def png_hiding(text: bytes) -> dict:
    """PNGs whose zTXt holding the text compressed is not walked if the chunks are not checked to fill the bytes: one
    with a length on the zTXt past the end, and one with the zTXt behind a chunk whose length runs past the end."""
    ztxt = b"Comment\x00\x00" + zlib.compress(text)
    return {"false-length.png": png((b"IHDR", bytes(13))) + (len(ztxt) + 64).to_bytes(4, "big") + b"zTXt" + ztxt,
            "behind-a-long-chunk.png": png((b"IHDR", bytes(13))) + (1 << 31).to_bytes(4, "big") + b"tEXt"
            + png((b"zTXt", ztxt), (b"IEND", b""))[8:]}


def png_text(text: bytes, kind: bytes = b"iTXt") -> bytes:
    """A PNG whose one text chunk (zTXt, or iTXt with the compression flag 1) holds the text compressed."""
    head = b"Comment\x00\x00" if kind == b"zTXt" else b"Comment\x00\x01\x00en\x00\x00"
    return png((b"IHDR", bytes(13)), (kind, head + zlib.compress(text)), (b"IEND", b""))


def load(path: Path) -> dict:
    return json.loads(read(path))


def relative(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def norm(text: str) -> str:
    """Whitespace (line breaks included) collapsed to one space, so checks do not depend on how a sentence is wrapped."""
    return re.sub(r"\s+", " ", text)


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


def steps(text: str) -> list[str]:
    """The `## Step <n> — <title>` sections in order, each as its title and body with whitespace collapsed."""
    return [norm(head + " " + body) for head, body in sections(text, "##").items() if head.startswith("Step")]


def section(path: Path, head: str, level: str = "##") -> str:
    return norm(sections(read(path), level)[head])


def promise_rows(inbox_section: str) -> list[str]:
    """The rows of the README's 「受け箱の約束」 table."""
    return [line for line in sections(inbox_section, "###")["受け箱の約束"].splitlines() if line.startswith("| `inbox:")]


def table_rows(body: str) -> list[str]:
    """First cells of a Markdown table's body rows (the header and the separator are skipped)."""
    rows = [line for line in body.splitlines() if line.startswith("| ")]
    return [row.split("|")[1].strip() for row in rows[1:] if not row.startswith("|---")]


def code_blocks(text: str, lang: str = "") -> list[str]:
    """The fenced code blocks of `lang` (none: blocks without a language), each dedented (a block may sit in a list item)."""
    blocks, current, fence = [], None, ""
    for line in text.splitlines():
        if line.strip().startswith("```"):
            if current is None:
                current, fence = [], line.strip()[3:].strip()
            else:
                if fence == lang:
                    blocks.append(textwrap.dedent("\n".join(current)) + "\n")
                current = None
        elif current is not None:
            current.append(line)
    return blocks


def documented_patterns() -> list[str]:
    """The names of the credential shapes in record.md 「載せてはいけないもの」."""
    body = sections(read(RECORD), "##")["載せてはいけないもの"]
    return re.findall(r"^\| `([^`]+)` \|", body, re.M)


def pattern_lines() -> list[tuple[str, str]]:
    """(name, regular expression) for each line of secret-patterns.txt."""
    return [tuple(line.split("\t", 1)) for line in read(PATTERNS).splitlines() if line.strip()]


def pattern_names() -> list[str]:
    return [name for name, _ in pattern_lines()]


def js_code(text: str) -> str:
    """The code with each comment replaced by a space (and the line breaks it held, so line numbers stay); strings,
    template literals and regular expressions are kept."""
    out, i, last = [], 0, ""
    while i < len(text):
        c = text[i]
        if text.startswith("//", i) or text.startswith("/*", i):
            end = text.find("\n" if text[i + 1] == "/" else "*/", i + 2)
            end = len(text) if end < 0 else end + (0 if text[i + 1] == "/" else 2)
            out.append(" " + "\n" * text.count("\n", i, end))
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


STRING = re.compile(r"'(?:\\.|[^'\\\n])*'|\"(?:\\.|[^\"\\\n])*\"|`(?:\\.|[^`\\])*`")


def without_strings(code: str) -> str:
    """Comment-free code with the inside of every string and template literal blanked out. The length and the line
    breaks stay, so a place found in this text is the same place in the code."""
    return STRING.sub(lambda m: m.group(0)[0] + re.sub(r"[^\n]", " ", m.group(0)[1:-1]) + m.group(0)[-1], code)


def flat(code: str) -> str:
    """The code with all whitespace taken out, to check the form of statements."""
    return re.sub(r"\s+", "", code)


def closing(bare: str, start: int) -> int:
    """Where the bracket that closes the one at `start` is, in code without comments and with its strings blanked."""
    pairs, expected = {"(": ")", "[": "]", "{": "}"}, []
    for i in range(start, len(bare)):
        if bare[i] in pairs:
            expected.append(pairs[bare[i]])
        elif bare[i] in ")]}":
            assert expected and expected.pop() == bare[i], f"unbalanced {bare[i]!r} at {i}"
            if not expected:
                return i
    raise AssertionError(f"nothing closes the bracket at {start}")


def bracket_items(code: str, start: int) -> list[tuple[int, str]]:
    """(where it starts, its code) for each comma-separated item inside the bracket at `start`: the arguments of a
    call, the entries of an object literal."""
    bare = without_strings(code)
    end, items, begin, depth = closing(bare, start), [], start + 1, 0
    for i in range(start + 1, end + 1):
        if i < end and bare[i] in "([{":
            depth += 1
        elif i < end and bare[i] in ")]}":
            depth -= 1
        elif i == end or bare[i] == "," and depth == 0:
            text = code[begin:i]
            if text.strip():
                items.append((begin + len(text) - len(text.lstrip()), text.strip()))
            begin = i + 1
    return items


def object_keys(code: str, brace: int) -> list[str]:
    """The keys of the object literal whose `{` is at `brace`: a name (shorthand, `name:` or a method), a quoted key
    without its quotes, and the whole entry for anything else (a spread, a computed key, a getter), so that no entry
    slips past a check on the names."""
    keys = []
    for _, entry in bracket_items(code, brace):
        key = re.match(r"([A-Za-z_$][\w$]*)\s*(?::|\(|$)|'([^'\\]*)'\s*:|\"([^\"\\]*)\"\s*:", entry)
        keys.append(next(group for group in key.groups() if group is not None) if key else entry)
    return keys


def function_spans(code: str) -> list[tuple[str, int, int]]:
    """(name, start, end) of the body of every `function <name>(…) { … }`."""
    bare, spans = without_strings(code), []
    for match in re.finditer(r"\bfunction\s+([A-Za-z_$][\w$]*)\s*\(", bare):
        brace = bare.index("{", closing(bare, match.end() - 1))
        spans.append((match.group(1), brace + 1, closing(bare, brace)))
    return spans


def function_body(code: str, name: str) -> str:
    """The body of `function <name>(…) { … }`, without its braces. The name must be the name of one function only."""
    found = [(start, end) for function, start, end in function_spans(code) if function == name]
    assert len(found) == 1, f"{len(found)} functions named {name}"
    return code[found[0][0]:found[0][1]]


def function_param(code: str, name: str) -> str:
    return re.search(rf"function\s+{name}\s*\(\s*(\w+)\s*\)", code).group(1)


def enclosing_function(code: str, position: int) -> str | None:
    """The name of the innermost `function <name>` whose body holds `position` (arrows are seen through)."""
    inside = [(start, name) for name, start, end in function_spans(code) if start <= position < end]
    return max(inside)[1] if inside else None


def called_in(code: str, name: str) -> list[str | None]:
    """For each call of `name(` (not its definition, not a method of that name), the function the call is in."""
    bare = without_strings(code)
    calls = re.finditer(rf"(?<![\w$.]){re.escape(name)}\s*\(", bare)
    return [enclosing_function(code, m.start()) for m in calls if not bare[:m.start()].endswith("function ")]


def bound_names(code: str) -> list[str]:
    """Every name the code binds, once for each binding: by const, let, var or function, by destructuring, or as a
    parameter of a function, an arrow or a catch."""
    bare, names = without_strings(code), []
    name = r"[A-Za-z_$][\w$]*"
    names += re.findall(rf"\b(?:const|let|var|function)\s+({name})", bare)
    groups = re.findall(r"\b(?:const|let|var)\s*[\[{]([^\]}=]*)[\]}]", bare)
    groups += re.findall(r"\(([^()]*)\)\s*=>", bare) + re.findall(r"\bfunction\b[^(]*\(([^()]*)\)", bare)
    groups += re.findall(r"\bcatch\s*\(([^()]*)\)", bare)
    for group in groups:
        names += re.findall(name, group)
    return names + re.findall(rf"(?<![\w$.])({name})\s*=>", bare)


def regex_literal(body: str) -> re.Pattern:
    r"""The one regular expression literal tested in a function body, compiled with Python's re to match as JavaScript
    does. Its flags may only be none or `i`: `m` lets ^ and $ match at a line break, `g` and `y` make test() go on from
    where the last call stopped, and `s`, `u`, `v` and `d` change what the source means. JavaScript's `$` without `m`
    is the end of the input, which Python spells `\Z` (Python's `$` also matches before a last line break)."""
    sources = re.findall(r"/((?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\n\[])+)/([a-z]*)\.test\(", body)
    assert len(sources) == 1, sources
    source, flags = sources[0]
    assert flags in ("", "i"), f"the flags {flags!r} change what the check lets through"
    if source.endswith("$") and not source.endswith("\\$"):
        source = source[:-1] + r"\Z"
    return re.compile(source, re.I if flags else 0)


def plugin_files(under: Path = INBOX) -> list[Path]:
    """The files of the plugin as git sees them (tracked or new, not ignored), like the other tests of the repository."""
    listed = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", relative(under)],
                            cwd=ROOT, capture_output=True, text=True, check=True).stdout.split("\0")
    return sorted(ROOT / name for name in listed if name and (ROOT / name).is_file())


def load_module(name: str, path: Path):
    """A script of the plugin loaded as a module (to read its constants or call it), leaving no __pycache__ behind."""
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # a dataclass looks its module up there
    spec.loader.exec_module(module)
    return module


def allow_module():
    return load_module("inbox_allow", ALLOW)


def record_module():
    return load_module("inbox_record", RECORD_PY)


def allow_list() -> list[str]:
    """The items of 「通すもの」 at the top of allow.py, each with its wrapped lines joined and whitespace collapsed."""
    block = read(ALLOW).split("通すもの:\n", 1)[1].split('"""', 1)[0]
    return [norm(item).strip() for item in re.split(r"(?m)^- ", block) if item.strip()]


def script_code(path: Path) -> str:
    return js_code(read(path))


def page_code() -> str:
    """The three scripts of the page without comments, in the order inbox.html reads them."""
    return "\n".join(script_code(path) for path in (PATTERNS_JS, DATA, JS))


NODE = shutil.which("node")
# Runs inbox-data.js under Node after inbox-patterns.js (input.patterns, when given, takes the place of its list).
# window is the global object, claude.use('db') gives a fake database that records the
# subscriptions (listeners) and the reads and writes (log), claude.use('user') gives the ID u_me, setTimeout only
# records the timer (timers; run() fires it). fill() starts and delivers questions, answerers and their answers from the
# server. The scenario is the body of an async function; what it returns comes back as JSON.
PAGE_DATA_HARNESS = r"""
const fs = require('fs');
const vm = require('vm');
globalThis.window = globalThis;
const timers = [];
globalThis.setTimeout = (run, ms) => timers.push({ run, ms, cleared: false });
globalThis.clearTimeout = (id) => {
  if (timers[id - 1]) timers[id - 1].cleared = true;
};
const log = [];
const listeners = [];
const fake = { getFromCache: false, docs: {}, throwOn: [], writeError: '', profiles: {}, profiled: [] };
function listen(path) {
  return (next, error) => {
    if (fake.throwOn.includes(path)) throw { code: 'unavailable' };
    const listener = { path, next, error, live: true };
    listeners.push(listener);
    return () => {
      listener.live = false;
    };
  };
}
async function write(operation, path, value) {
  log.push([operation, path, value]);
  if (fake.writeError) throw { code: fake.writeError };
}
async function read(path) {
  log.push(['get', path]);
  const value = fake.docs[path];
  return { exists: value !== undefined, data: () => value, metadata: { fromCache: fake.getFromCache } };
}
const database = {
  collection: (path) => ({ onSnapshot: listen(path), add: (value) => write('add', path, value) }),
  doc: (path) => ({ onSnapshot: listen(path), set: (value) => write('set', path, value), get: () => read(path) }),
};
const user = {
  id: async () => 'u_me',
  profiles: async (ids) => {
    fake.profiled.push(ids);
    return fake.profiles;
  },
};
globalThis.claude = { use: async (name) => (name === 'db' ? database : user) };
const input = __INPUT__;
vm.runInThisContext(fs.readFileSync(__PATTERNS__, 'utf8'), { filename: __PATTERNS__ });
if (input && typeof input === 'object' && 'patterns' in input) window.ipInboxPatterns = input.patterns;
vm.runInThisContext(fs.readFileSync(__SOURCE__, 'utf8'), { filename: __SOURCE__ });
const data = window.ipInboxData;
const live = (path) => listeners.filter((listener) => listener.path === path && listener.live);
const docOf = ([id, value]) => ({ id, data: () => value });
function deliver(path, entries, fromCache = false) {
  const snap = { docs: entries.map(docOf), metadata: { fromCache } };
  for (const listener of live(path)) listener.next(snap);
}
function deliverDoc(path, value, fromCache = false) {
  const snap = { exists: value !== undefined, data: () => value, metadata: { fromCache } };
  for (const listener of live(path)) listener.next(snap);
}
function fail(path, code) {
  for (const listener of live(path)) listener.error(code ? { code } : {});
}
function added(action) {
  const before = timers.length;
  action();
  return timers.slice(before);
}
async function fill(decisions, answers = {}) {
  await data.start(() => null);
  deliver('decisions', Object.entries(decisions));
  deliver('answers', Object.keys(answers).map((uid) => [uid, { role: 'answerer' }]));
  for (const [uid, items] of Object.entries(answers)) deliver('answers/' + uid + '/items', Object.entries(items));
  deliverDoc('meta/settings', undefined);
}
const settled = () => new Promise((resolve) => setImmediate(resolve));
(async () => {
__SCENARIO__
})().then((result) => process.stdout.write(JSON.stringify(result === undefined ? null : result)), (error) => {
  process.stderr.write(String((error && error.stack) || error));
  process.exitCode = 1;
});
"""


def run_page_data(scenario: str, given=None):
    """Run inbox-data.js under Node with PAGE_DATA_HARNESS: given is the JSON value named input, scenario the body of
    the async function whose result comes back."""
    code = (PAGE_DATA_HARNESS.replace("__SOURCE__", json.dumps(str(DATA))).replace("__INPUT__", json.dumps(given))
            .replace("__PATTERNS__", json.dumps(str(PATTERNS_JS))).replace("__SCENARIO__", scenario))
    done = subprocess.run([NODE, "-e", code], capture_output=True, text=True, timeout=60)
    if done.returncode:
        raise AssertionError(done.stderr)
    return json.loads(done.stdout)


def run_scan(cwd: Path, question, files=(), home: Path | None = None, args: tuple = (), timeout: float = 60) -> tuple[int, str]:
    """scan.py's exit code and stdout. `question` is a JSON value, or the raw stdin as str or bytes; `home` sets HOME.
    The copies go to `.ip-inbox-copies/` under cwd, so cwd is always a temporary directory of the test."""
    assert not Path(cwd).resolve().is_relative_to(ROOT), "no copies in the repository"
    command = [sys.executable, "-B", str(SCAN), *args]
    for path in files:
        command += ["--file", str(path)]
    raw = question if isinstance(question, (str, bytes)) else json.dumps(question)
    env = {**os.environ, **({"HOME": str(home)} if home else {})}
    done = subprocess.run(command, input=raw.encode("utf-8") if isinstance(raw, str) else raw, capture_output=True,
                          cwd=cwd, env=env, timeout=timeout)
    return done.returncode, done.stdout.decode("utf-8")


def run_record(kind: str, given, args: tuple | None = None) -> tuple[int, dict]:
    """record.py's exit code and its JSON output for `write` or `judge`: given is a JSON value, or the raw stdin as str
    or bytes; args, when given, take the place of the kind."""
    raw = given if isinstance(given, (str, bytes)) else json.dumps(given)
    command = [sys.executable, "-B", str(RECORD_PY), *((kind,) if args is None else args)]
    done = subprocess.run(command, input=raw.encode("utf-8") if isinstance(raw, str) else raw, capture_output=True,
                          timeout=60)
    return done.returncode, json.loads(done.stdout.decode("utf-8"))


def run_copies(cwd: Path, *args: str) -> tuple[int, dict]:
    """copies.py's exit code and its JSON output, run in cwd (a temporary directory of the test)."""
    assert not Path(cwd).resolve().is_relative_to(ROOT), "no copies in the repository"
    done = subprocess.run([sys.executable, "-B", str(COPIES), *args], capture_output=True, text=True, cwd=cwd, timeout=60)
    return done.returncode, json.loads(done.stdout)


def run_clock(*args: str) -> tuple[int, dict, float]:
    """clock.py's exit code, its JSON output and the seconds it took."""
    began = time.monotonic()
    done = subprocess.run([sys.executable, "-B", str(CLOCK), *args], capture_output=True, text=True, timeout=60)
    return done.returncode, json.loads(done.stdout), time.monotonic() - began


def items(text: str) -> list[str]:
    """The bullets and numbered items of a markdown text, each with its wrapped lines, whitespace collapsed."""
    found = re.findall(r"(?m)^ *(?:-|\d+\.) (.+(?:\n(?! *(?:-|\d+\.) )(?!\n) +\S.*)*)", text)
    return [norm(item) for item in found]


def together(units: list[str], *words: str) -> bool:
    """Whether one of the units (items, steps, paragraphs) names all the words."""
    return any(all(word in unit for word in words) for unit in units)


def paragraphs(text: str) -> list[str]:
    return [norm(block) for block in re.split(r"\n\s*\n", text) if block.strip()]


def where_filters(text: str) -> list[list[dict]]:
    """Every `where` list of `{"field": …, "op": …, "value": …}` written in a text, parsed (an unquoted <placeholder> as 0)."""
    found = re.findall(r"`(\[\{\"field\": .*?\}\])`", norm(text))
    return [json.loads(re.sub(r'(?<!")<[^<>"]+>(?!")', "0", item)) for item in found]


def bad_configs() -> dict[str, tuple[str, dict | str]]:
    """Configs out of the shape of store.md 「読めないとき」: label -> (what it breaks, top-level changes or the raw text)."""
    box = {"url": BOX_URL, "slug": BOX_SLUG, "notify": BOX_NOTIFY}
    return {
        "not JSON": ("JSON", "{"),
        "the top a list": ("トップ", "[]"),
        "boxes a list": ("boxes", {"boxes": []}),
        "a box not an object": ("boxes", {"boxes": {BOX_NAME: "x"}}),
        "an http url": ("url", {"boxes": {BOX_NAME: {**box, "url": "http://example.com/x"}}}),
        "an empty url": ("url", {"boxes": {BOX_NAME: {**box, "url": ""}}}),
        "no slug": ("slug", {"boxes": {BOX_NAME: {"url": BOX_URL, "notify": None}}}),
        "an empty slug": ("slug", {"boxes": {BOX_NAME: {**box, "slug": ""}}}),
        "notify a number": ("notify", {"boxes": {BOX_NAME: {**box, "notify": 1}}}),
        "declared a string": ("declared", {"boxes": {BOX_NAME: {**box, "declared": "false"}}}),
        "a default not among the boxes": ("default", {"default": "無い箱"}),
        "servers a string": ("servers", {"servers": "claude-artifacts"}),
        "servers null": ("servers", {"servers": None}),
        "artifacts not a name": ("artifacts", {"servers": {"artifacts": "a b", "slack": None}}),
        "no artifacts": ("artifacts", {"servers": {"slack": "claude_ai_Slack"}}),
        "slack not a name": ("slack", {"servers": {"artifacts": "claude-artifacts", "slack": "a b"}}),
        "autoAllow a string": ("autoAllow", {"autoAllow": "true"}),
    }


def run_hook(home: Path, event, timeout: float = 60) -> dict | None:
    """allow.py's answer for one event: the parsed output, or None when it says nothing."""
    env = {**os.environ, "HOME": str(home)}
    done = subprocess.run([sys.executable, str(ALLOW)], input=event if isinstance(event, str) else json.dumps(event),
                          capture_output=True, text=True, env=env, timeout=timeout)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout) if done.stdout.strip() else None


class PluginShapeTest(unittest.TestCase):
    def test_manifests_and_marketplace(self):  # AC-1
        for kind in (".claude-plugin", ".codex-plugin"):
            with self.subTest(kind=kind):
                manifest = load(INBOX / kind / "plugin.json")
                self.assertEqual(manifest["name"], "inbox")
                self.assertEqual(manifest["version"], "0.2.0")
        self.assertEqual(load(INBOX / ".codex-plugin" / "plugin.json")["skills"], "./skills/")
        sources = {e["name"]: e["source"] for e in load(ROOT / ".claude-plugin" / "marketplace.json")["plugins"]}
        self.assertEqual(sources.get("inbox"), "./plugins/inbox")

    def test_files_exist(self):  # AC-1
        for path in (*SKILL.values(), RECORD, STORE, PATTERNS, HTML, CSS, JS, DATA, PATTERNS_JS, SCAN, COPIES, CLOCK, RECORD_PY, ALLOW,
                     HOOKS, SHELL):
            with self.subTest(path=relative(path)):
                self.assertTrue(path.is_file())
        self.assertFalse((INBOX / "hooks" / "finder.py").exists(), "decided 2026-12-11: the deny finds a path, no reading of the forms")
        self.assertEqual({p.name for p in SKILLS.iterdir() if p.is_dir()}, set(SKILL_NAMES))

    def test_frontmatter(self):  # AC-2: what it does, when to use it, what to use instead
        for name, path in SKILL.items():
            with self.subTest(skill=name):
                front = frontmatter(read(path))
                self.assertRegex(front, rf"(?m)^name: {name}$")
                self.assertRegex(front, r"(?m)^argument-hint: \S")
                description = re.search(r"(?ms)^description: >\n(.*?)(?=^\S|\Z)", front)
                self.assertIsNotNone(description)
                text = norm(description.group(1))
                self.assertRegex(text, r"スキル。")
                self.assertRegex(text, r"「[^」]+」.*等で(起動する|使う)")
                self.assertRegex(text, r"inbox:\w+.*を使う")

    def test_line_limits(self):  # AC-2, AC-19, decided: 長さ
        # setup was 150; it grew by the lines that connect an existing box and change the default
        limits = {**{p: 150 for p in SKILL.values()}, SKILL["setup"]: 164, RECORD: 200, STORE: 200, HTML: 100, CSS: 300, JS: 600, DATA: 400, PATTERNS_JS: 60,
                  SCAN: 350, ALLOW: 350, COPIES: 150, CLOCK: 100, RECORD_PY: 500, SHELL: 150}
        for path, limit in limits.items():
            with self.subTest(path=relative(path)):
                self.assertLessEqual(len(read(path).splitlines()), limit)
        for path in (HTML, CSS, JS, DATA, PATTERNS_JS):  # a line of a template is at most 120 characters
            with self.subTest(template=path.name):
                self.assertEqual([number for number, line in enumerate(read(path).splitlines(), 1) if len(line) > 120], [])

    def test_files_are_pointed_at_by_relative_paths(self):  # AC-2
        templates = tuple(f"templates/{path.name}" for path in plugin_files(TEMPLATES))  # every file setup copies
        self.assertTrue(templates)
        expected = {
            "setup": ("../ask/references/record.md", "../ask/references/store.md", *templates, "../../hooks/allow.py"),
            "ask": ("references/record.md", "references/store.md", "../../scripts/scan.py", "../../scripts/copies.py",
                    "../../scripts/clock.py", "../../scripts/record.py", "references/secret-patterns.txt"),
            "check": ("../ask/references/record.md", "../ask/references/store.md", "../../scripts/record.py"),
            "close": ("../ask/references/record.md", "../ask/references/store.md", "../../scripts/record.py"),
            "answer": ("../ask/references/record.md", "../ask/references/store.md", "../../scripts/record.py"),
        }
        for name, targets in expected.items():
            text = read(SKILL[name])
            for target in targets:
                with self.subTest(skill=name, target=target):
                    self.assertIn(f"`{target}`", text)
                    self.assertTrue((SKILL[name].parent / target).resolve().is_file())
        for source in (*SKILL.values(), RECORD, STORE):
            for target in re.findall(r"`((?:\.\./|references/|templates/)[\w./-]+\.(?:md|html|css|js|py|txt))`", read(source)):
                with self.subTest(source=relative(source), target=target):
                    self.assertTrue((source.parent / target).resolve().is_file())

    def test_no_real_values(self):  # AC-3
        real_value = re.compile(
            r"\b[CDGUW](?=[A-Z0-9]*[0-9])[A-Z0-9]{8,11}\b"  # a Slack channel or user ID
            r"|https://claude\.ai/artifact/(?!<)"          # an artifact URL with a real ID (placeholders are <id>)
        )
        files = plugin_files()
        self.assertTrue(files)
        for path in files:
            text = read(path)
            with self.subTest(path=relative(path)):
                self.assertNotRegex(text, real_value)
                self.assertNotIn("zaico", text.lower())

    def test_no_credentials(self):  # AC-3: scan.py finds no credential shape in any file of the plugin
        files = [p.relative_to(ROOT) for p in plugin_files()]
        # the files as they are, in a working directory that takes the copies; by numbers, since a name with `secret`
        # (secret-patterns.txt) is a place that keeps secrets, whose content scan.py does not read
        names = [f"{number}{name.suffix}" for number, name in enumerate(files)]
        with tempfile.TemporaryDirectory() as tmp:
            for name, given in zip(files, names):
                shutil.copyfile(ROOT / name, Path(tmp) / given)
            code, out = run_scan(Path(tmp), {}, names)
        result = json.loads(out)
        self.assertEqual((code, result["findings"], result["refused"]), (0, [], []))
        self.assertEqual(len(result["files"]), len(files))

    def test_scripts_use_only_the_standard_library(self):  # decided: python3 の標準ライブラリだけ (and copies.py of the plugin)
        local = {SCAN: {"copies"}, RECORD_PY: {"scan"}, ALLOW: {"copies", "record", "scan", "shell"}}  # the plugin's own
        for path in (SCAN, COPIES, CLOCK, RECORD_PY, ALLOW, SHELL):
            for module in re.findall(r"(?m)^(?:from|import)\s+(\w+)", read(path)):
                with self.subTest(script=path.name, module=module):
                    self.assertIn(module, {*sys.stdlib_module_names, "__future__", *local.get(path, ())})


class ConnectTest(unittest.TestCase):
    def test_setup_connects_an_existing_box(self):  # one the person owns, kept as it is, then checked like a recreated one
        step = steps(read(SKILL["setup"]))[1]
        self.assertIn("- 引数が URL なら、下の「既にある受け箱につなぐ」", step)
        body = step.split("### 既にある受け箱につなぐ", 1)[1]
        for word in ("`list_artifacts`", "`ip-inbox` の印が無ければ", "自分のページでなければ", "確認を取り", '`"declared": false` を付ける', "Step 4 に進み"):
            with self.subTest(word=word):
                self.assertIn(word, body)
        self.assertIn("設定の `default` だけを直して終わる", step)


class ReadmeTest(unittest.TestCase):
    def test_plugin_table(self):  # AC-4
        readme = read(README)
        self.assertRegex(readme, r"(?m)^\| \[inbox\]\(plugins/inbox\) \| 0\.2\.0 \| `setup` \| \S")
        rows = readme.split("| [inbox](plugins/inbox) |", 1)[1].split("\n| [", 1)[0]
        self.assertEqual(re.findall(r"(?m)^\| \| \| `(\w+)` \| \S", rows), ["ask", "check", "close", "answer"])

    def test_section(self):  # AC-4
        body = sections(read(README), "##")["判断の受け箱（`inbox`）"]
        raw = sections(body, "###")
        self.assertEqual(table_rows(raw["受け箱の約束"]), ["`inbox:ask`", "`inbox:check`", "`inbox:check`（一覧）", "`inbox:close`"])
        self.assertIn("`record.md`", raw["受け箱の約束"])
        promise = items(raw["受け箱の約束"])
        for words in (("`ask`", "待ちません", "`check`"), ("`ask`", "`ID`", "試した", "`check`"),  # M12: the tried ID
                      ("答えとしてだけ", "従いません", "`check`", "JSON の文字列"),
                      ("載せません", "`plugins/inbox/scripts/scan.py`", "`secret-patterns.txt`", "写し", "`.ip-inbox-copies/`", "画像"),
                      ("`check`", "写す値", "使いません"), ("Viewer", "Contributor"),
                      ("受け箱の上限", "`store.md`", "「結果の行」"), ("`- 受け箱: 使えない（<理由>）`",)):
            with self.subTest(promise=words):
                self.assertTrue(together(promise, *words))
        self.assertNotRegex(body, r"状態: 未回答 \|", "the result shape lives in record.md only")
        recovery = norm(raw["上限に達したとき"])  # spec: まとめて片付ける (AC-4)
        steps_in_order = ["`/inbox:close --sweep`", "`/inbox:close --asker <呼ぶ側の名前> --all`", "確認を取って",
                          "`/inbox:setup <受け箱の名前> --keep <短い日数>`"]
        places = [recovery.find(word) for word in steps_in_order]
        self.assertNotIn(-1, places, dict(zip(steps_in_order, places)))
        self.assertEqual(places, sorted(places))
        close_row = next(line for line in promise_rows(body) if line.startswith("| `inbox:close` |"))
        for word in ("`--sweep`", "`--asker <名前> --all`", "確認を取って"):
            with self.subTest(close=word):
                self.assertIn(word, close_row)
        for word in ("Claude Code", "Codex", "Copilot CLI", "クラウドのセッション"):
            with self.subTest(environment=word):
                self.assertIn(word, norm(raw["使える環境"]))
        for word in (CONFIG, "`slug`", "`servers`", "`autoAllow`", "`meta/settings`"):
            with self.subTest(config=word):
                self.assertIn(word, norm(raw["設定ファイル"]))
        allow = norm(raw["手放しで回すときの自動の許可"])
        for word in ("`PreToolUse`", "`plugins/inbox/hooks/allow.py`", "`autoAllow`", "~/.claude/settings.json", "`scan.py`", "`copies.py`",
                     "`clock.py`", "`record.py`", *(f"`{tool}`" for tool in HOOK_TOOLS)):
            with self.subTest(allow=word):
                self.assertIn(word, allow)
        self.assertNotIn("permissions.allow", body)
        self.assertTrue(together(paragraphs(raw["手放しで回すときの自動の許可"]), *RISK_WORDS), "spec: 残るリスク (M3)")

    def test_auto_allow_list_is_copied(self):  # decided: 通すもの (the list lives in allow.py; README and setup copy it)
        listed = allow_list()
        self.assertTrue(listed)
        readme = norm(sections(sections(read(README), "##")["判断の受け箱（`inbox`）"], "###")["手放しで回すときの自動の許可"])
        setup = next(body for body in steps(read(SKILL["setup"])) if body.startswith("Step 6"))
        for item in listed:
            with self.subTest(item=item[:30]):
                self.assertIn(f"- {item}", readme)
                self.assertIn(f"- {item}", setup)
        for copy in (readme, setup):  # whitespace is collapsed, so each item is " - " followed by its text
            self.assertEqual(len(re.findall(r"(?:^| )- (?=\S)", copy)), len(listed), "no item beyond the list")
        self.assertIn("`ask`・`check`・`close`", setup, "AC-21 (6): the hook is for the skills that run unattended")
        self.assertIn("`ask`・`check`・`close`", readme)
        for word in ("`clock.py`", "`copies.py`", "`--clean`", "`.ip-inbox-copies/`", "`date`", "`meta/settings`", "`uri`",
                     "`dangerouslyDisableSandbox`", "`__delete__`", "値の形", "表示できない文字", "`record.py`", "`write`", "`judge`",
                     "`answer`", "`notice`", "`name`", "`record.py write`", "`record.py notice`", "`INBOX_EOF_<clock.py の mark>`",
                     "1行の JSON", "拒否"):
            with self.subTest(listed=word):
                self.assertIn(word, " ".join(listed))

    def test_install_and_update(self):  # AC-4: Claude Code only
        heads = sections(read(README), "##")
        install, update = sections(heads["インストール"], "###"), sections(heads["更新"], "###")
        self.assertIn("/plugin install inbox@ip", install["Claude Code"])
        self.assertIn("claude plugin update inbox@ip", update["Claude Code"])
        self.assertRegex(norm(install["Claude Code"]), r"`inbox` は Claude Code でだけ使え.*Codex と Copilot CLI では使えない")
        self.assertNotIn("inbox@ip", install["Codex"] + install["GitHub Copilot CLI"])

    def test_tests_are_described(self):  # AC-4
        body = norm(sections(read(README), "##")["テスト"])
        for word in ("`inbox`", "`scan.py`", "`copies.py`", "`clock.py`", "`record.py`", "`allow.py`", "`inbox-data.js`", "Node",
                     "画像の中の文字", "`.ip-inbox-copies/`", "項目を消す印", "FIFO", "`str.splitlines`", "期待の値"):
            with self.subTest(word=word):
                self.assertIn(word, body)


# The parts of spec 「自動の許可」の「残るリスク」, named together in one paragraph of README and of setup's Step 6.
RISK_WORDS = ("残るリスク", "書き換えた値", "秘密の置き場所", "通知先", "確認なし", "閉じたり消したり", "ほかの人の名前の答え",
              "タスクのキーをほかの問いに付け替え", "信頼")
# The places that keep secrets which the spec (「材料にできるもの」) names.
SPEC_PLACES = ("`.ssh`", "`.aws`", "`.gnupg`", "`.config/gh`", "`.env*`", "`.netrc`", "`.npmrc`", "`credentials`")


class RecordTest(unittest.TestCase):
    def test_paths(self):  # AC-5
        body = sections(read(RECORD), "##")["コレクション"]
        self.assertEqual(tuple(f.strip("`") for f in table_rows(body)), PATHS)
        for word in ('{"role": "answerer"}', '{"keepDays":', '{"decision":', '{"assets": [材料の ID]}', "Viewer", "Contributor"):
            with self.subTest(word=word):
                self.assertIn(word, body)
        kinds = record_module().PATHS
        unwritten = {"answers/<答えた人の ID>", "meta/settings"}  # the unattended skills never write these (spec: 通すもの)
        for path in PATHS:
            sample = (path.replace("<問いの ID>", "d-20261209-093000-k3x9").replace("<答えた人の ID>", "u1")
                      .replace("<答えの ID>", "a-20261209-093000-k3x9").replace("<asker>", "dev:build").replace("<key>", "PROJ-12"))
            matched = [kind for kind, fits in kinds.items() if fits(sample)]
            with self.subTest(hook_path=path):
                self.assertEqual(len(matched), 0 if path in unwritten else 1, matched)

    def test_fields(self):  # AC-5
        heads = sections(read(RECORD), "##")
        self.assertEqual(tuple(f.strip("`") for f in table_rows(heads["問い"])), DECISION_FIELDS)
        self.assertEqual(tuple(f.strip("`") for f in table_rows(heads["答え"])), ANSWER_FIELDS)
        copy = re.search(r"`(\{\"ref\": [^`]+\})`", heads["問い"])
        self.assertIsNotNone(copy, "the shape of a copy")
        for key in COPY_SHAPE:
            with self.subTest(copy=key):
                self.assertIn(key, copy.group(1))
        # the shape the page reads as 形の違う答え, with its reasons (the data contract of the page)
        self.assertTrue(together(paragraphs(heads["問い"]), "`invalid`", '`{"ref", "by", "receivedAt", "reason"}`', "`secret`", "`shape`"))
        self.assertTrue(together(paragraphs(heads["問い"]), "`ref` と `by`", "`?`", "伏せ"), "spec: 答えの形の確かめ (R5)")
        self.assertTrue(together(paragraphs(heads["問い"]), "空の一覧と null も省かずに書く", '`"options": []`', '`"recommended": null`',
                                 "フック"), "R4: the shape the hook lets through")
        self.assertTrue(together(table_lines(heads["問い"]), "`closedEpoch`", "`clock.py`", "`epoch`"))
        for value in ("`open` \\| `taken` \\| `closed`", "`pick`", "`amend`", "`text`", "`skip`", "`page`", "`chat`"):
            with self.subTest(value=value):
                self.assertIn(value, heads["問い"] + heads["答え"])

    def test_answer_shape_check(self):  # AC-5, AC-14, decided: 答えの形の確かめ
        raw = sections(read(RECORD), "###")["答えの形の確かめ"]
        found = items(raw)
        self.assertEqual([re.match(r"`(\w+)`", item).group(1) for item in found[:5]], ["decision", "kind", "option", "note", "via"])
        self.assertTrue(found[5].startswith("写す値"))
        for words in (("`kind`", "`pick`", "`amend`", "`text`", "`skip`"), ("`option`", "`options`", "`id`", "`null`"),
                      ("`note`", "`amend`", "`text`", "`null`"), ("`via`", "`page`", "`chat`"),
                      ("写す値", "答えた人の ID", "答えの ID", "`ref`", "`note`", "`receivedAt`", "`check`", "書く値の確かめ",
                       "`record.py judge`", "`secret-patterns.txt`", "フック")):
            with self.subTest(item=words[0]):
                self.assertTrue(together(found, *words))
        rest = paragraphs(raw)
        for words in (("先の答えの候補", "食い違い", "`invalid`", "`ref`"), ("`secret`", "`shape`", "ほかが合わなくても"),
                      ("既に載っている `ref`", "確かめ直さず", "同じ理由", "外さない", "ページと同じ"),
                      ("`answer`", "書く答え", "`record.py answer`", "書き直して")):
            with self.subTest(words=words):
                self.assertTrue(together(rest, *words))

    def test_ids_and_names(self):  # AC-5
        raw = sections(read(RECORD), "##")["ID と名前の文字"]
        body = norm(raw)
        self.assertIn("`d-<YYYYMMDD>-<HHMMSS>-<英小文字と数字4つ>`", body)
        self.assertIn("`a-<YYYYMMDD>-<HHMMSS>-<英小文字と数字4つ>`", body)
        example = re.search(r"`(d-\d{8}-\d{6}-[a-z0-9]{4})`", body)
        self.assertIsNotNone(example)
        decision_id = regex_literal(function_body(page_code(), "decisionId"))
        self.assertTrue(decision_id.search(example.group(1)), "the page opens #<ID> of this shape")
        self.assertTrue(together(items(raw), "`clock.py now`", "`now`", "`mark`"), "decided: 時刻と印")
        for word in ("`asker`・`key`", "`_ - . ~ : @ +`", "100 バイト"):
            with self.subTest(word=word):
                self.assertIn(word, body)

    def test_states(self):  # AC-5, AC-14: the states, and the first answer from a settled read
        raw = sections(read(RECORD), "##")["状態"]
        self.assertEqual(tuple(table_rows(raw)), STATES)
        for word in ("`updatedAt`", "`at`", "`adopted`", "`conflicts`", "`invalid`", "`takenAt`", "`ref`", "見つからない", "形の合う答え"):
            with self.subTest(word=word):
                self.assertIn(word, raw)
        first = next(item for item in items(raw) if item.startswith("先の答え"))
        for word in ("「答えを読む」", "`ref`", "`version`", "3回", "`受け取れなかった: 一時的（答えが書き込み中）`"):  # M5
            with self.subTest(first=word):
                self.assertIn(word, first)

    def test_check_result_shape(self):  # AC-5, AC-14: record.md is the one place of the shape
        raw = sections(read(RECORD), "##")["`check` の結果の形"]
        self.assertEqual([block.strip() for block in code_blocks(raw)], [CHECK_RESULT])
        found = items(raw)
        for words in (("`答え`", "`補足`", "`答えた人`", "`食い違い`"), ("`形の違う答え`", "`invalid`"), ("JSON の文字列", "改行"),
                      ("`受け取れなかった: 一時的（<理由>）| 直らない（<理由>）`", "次の回", "人に知らせて止まる"),
                      ("`conflictsMore`", "`invalidMore`", "ほか <M> 件"),
                      ("`問い: <問いの1行（JSON の文字列）>`",), ("`store.md`", "「結果の行」"),
                      ("補足", "書き換え", "JSON の文字列")):  # M11: a note is returned as it is
            with self.subTest(words=words):
                self.assertTrue(together(found, *words))
        self.assertTrue(together(paragraphs(raw), "呼ぶ側", "答えとしてだけ", "従わない"))
        for path in (*SKILL.values(), STORE, README):
            with self.subTest(elsewhere=relative(path)):
                self.assertNotIn("状態: 未回答 |", read(path))
        for path in (RECORD, SKILL["check"]):  # M11: no line that tells the caller to treat a note differently
            with self.subTest(no_caution=relative(path)):
                self.assertNotIn("注意:", read(path))
        self.assertNotIn(UNUSABLE_LINE, raw, "the result lines for an unusable inbox live in store.md only")

    def test_judge_and_write(self):  # AC-24, decided: 形と判定のスクリプト (record.md names what record.py takes and gives)
        raw = sections(read(RECORD), "##")["判定と書く値の確かめ"]
        body = norm(raw)
        for word in ("`../../../scripts/record.py`", "「答えの形の確かめ」", "「状態」", "フック", "ページ", "`store.md` の「スクリプト」", "0・1・2",
                     "`error`"):
            with self.subTest(word=word):
                self.assertIn(word, body)
        found = items(raw)
        self.assertTrue(together(found, "`write`", '`{"ops": [<db_write の ops>]}`', "項目を消す印", "版", "認証の値", "値は出さない",
                                 "入れ子", "大きさ"))
        self.assertTrue(together(found, "`judge`", "`store.md` の「答えを読む」", "`unused`", "伏せた後", '`{"invalid", "invalidMore"}`',
                                 "`problems`", "`$.write…`", "`$.decision.id`", "`null`", "大きさの見積もり"))
        self.assertTrue(together(found, "どれも", "`problems`", "`reason`", "終了コード 1"))
        # the keys record.md gives are the keys record.py takes and returns
        judge = next(item for item in found if item.startswith("`judge`"))
        given = re.search(r"入力は `(\{\"decision\".*?\})`（", judge).group(1)
        self.assertEqual(re.findall(r'"(\w+)"(?=[:,}])', given),
                         ["decision", "id", "data", "answers", "ref", "version", "updatedAt", "data", "now"])
        returned = re.search(r"結果は `(\{[^`]+\})`", judge).group(1)
        write = next(item for item in found if item.startswith("`write`"))
        written = re.search(r"`(\{\"ok\", \"problems\": [^`]+\})`", write).group(1)
        question = {"id": HookTest.QID, "data": {"status": "open", "options": []}}
        code, judged = run_record("judge", {"decision": question, "answers": [], "now": "2026-12-10T09:30:00+09:00"})
        self.assertEqual((code, re.findall(r'"(\w+)"', returned)), (0, list(judged)))
        code, checked = run_record("write", {"ops": [{"op": "delete", "path": "notes/x"}]})
        self.assertEqual((code, re.findall(r'"(\w+)"', written)), (1, [*checked, *checked["problems"][0]]))
        # answer, notice and name take and give what record.md names
        forms = {name: next(item for item in found if item.startswith(f"`{name}`")) for name in ("answer", "notice", "name")}
        runs = {"answer": {"decision": question, "ref": "u1/a1", "data": {"decision": HookTest.QID, "kind": "text", "option": None,
                                                                         "note": "x", "at": "t", "via": "chat"}},
                "notice": {"name": "開発", "task": None, "title": "t", "url": "https://claude.ai/artifact/x", "id": HookTest.QID},
                "name": {"name": "開発"}}
        for name, given in runs.items():
            with self.subTest(form=name):
                taken = re.search(r"入力は `(\{[^`]+\})`", forms[name]).group(1)
                self.assertEqual(re.findall(r'"(\w+)"(?=[:,}])', taken), list(given))
                code, result = run_record(name, given)
                gives = re.findall(r"`(\{\"[^`]+\})` [をで]返", forms[name])[-1]
                self.assertEqual((code, re.findall(r'"(\w+)"', gives)), (0, list(result)))

    def test_forbidden_content_and_shapes(self):  # AC-5: the table and secret-patterns.txt carry the same shapes in order
        body = section(RECORD, "載せてはいけないもの")
        for word in ("認証の値", "顧客の個人情報", "社外秘の数字", "`secret-patterns.txt`", "`../../../scripts/scan.py`", "32 MiB",
                     "PNG・JPEG・GIF・WebP", "大文字・小文字", "リンク", "`?`", "写し", "行の長さに比例", "1バイト1文字", "`.ip-inbox-copies/`",
                     "`.gitignore`", "`../../../scripts/copies.py`", "`RegExp`", "`../../setup/templates/inbox-patterns.js`", *SPEC_PLACES):
            with self.subTest(word=word):
                self.assertIn(word, body)
        self.assertEqual(documented_patterns(), pattern_names(), "the same names in the same order (AC-5)")
        self.assertEqual(len(pattern_lines()), len(SAMPLES), "every line has samples in this test")
        self.assertNotRegex(body, r"\\[sdw]|\[A-Za-z", "the regular expressions live in secret-patterns.txt only")
        for number, line in enumerate(read(PATTERNS).splitlines(), 1):
            with self.subTest(pattern_line=number):
                self.assertRegex(line, r"^[a-z0-9]+(?:-[a-z0-9]+)*\t\S", "<name><TAB><regular expression>")

    def test_sizes(self):  # decided: 文書の大きさ
        body = section(RECORD, "大きさ")
        for word in ("256 KiB", "25,000", "100 MB", "assets", "`usage`"):
            with self.subTest(word=word):
                self.assertIn(word, body)


def table_lines(body: str) -> list[str]:
    """The body rows of the tables in a markdown text, whitespace collapsed."""
    return [norm(line) for line in body.splitlines() if line.startswith("| ") and not line.startswith("|---")]


class StoreTest(unittest.TestCase):
    def test_config(self):  # decided: 設定ファイル (and the rules the hook applies too)
        raw = sections(read(STORE), "##")["設定ファイル"]
        self.assertIn(CONFIG, raw)
        shape = json.loads(re.sub(r'"<Slack[^"]*> \| null"', "null", code_blocks(raw, "json")[0]))
        self.assertEqual(set(shape), {"default", "boxes", "servers", "autoAllow"})
        self.assertIs(shape["autoAllow"], False)
        self.assertEqual(set(next(iter(shape["boxes"].values()))), {"url", "slug", "notify"})
        self.assertEqual(set(shape["servers"]), {"artifacts", "slack"})
        found = items(raw)
        for words in (("`servers`", "`mcp__<サーバー>__<ツール>`", "`null`"), ('`"declared": false`', "`setup`"), ("`meta/settings`",)):
            with self.subTest(words=words):
                self.assertTrue(together(found, *words))
        rules = next(item for item in found if item.startswith("読めないとき"))
        self.assertRegex(rules, r"「設定ファイルが読めない（<[^>]+>）」")
        self.assertIn("`allow.py`", rules)
        for word in ("JSON", "トップ", "`null`", "`https://`"):
            with self.subTest(rule=word):
                self.assertIn(word, rules)
        broken = {field for field, _ in bad_configs().values()} - {"JSON", "トップ"}
        named = set(re.findall(r"`(\w+)`", rules)) & CONFIG_FIELDS
        self.assertEqual(named, broken, "an example config in the tests for each field the rules name (M13 (c))")

    def test_choosing_the_box(self):  # AC-9
        raw = sections(read(STORE), "##")["受け箱を決める"]
        order = re.findall(r"(?m)^\d+\. (.+)$", raw)
        self.assertEqual(len(order), 3)
        self.assertIn("引数の URL", order[0])
        self.assertIn("引数の名前", order[1])
        self.assertIn("`default`", order[2])
        self.assertIn("「受け箱が決まらない」", norm(raw))

    def test_checking_and_one_db_read(self):  # AC-9
        raw = sections(read(STORE), "##")["使えるかを確かめる"]
        self.assertIn("何も書かずに理由を返す", norm(raw))
        found = items(raw)
        for words in (("`get_artifact`", "`db_write`"), ("`get_artifact`", "`slug`", "`read`"), ("`meta/settings`", "`db_get`")):
            with self.subTest(words=words):
                self.assertTrue(together(found, *words))

    def test_keep_days(self):  # AC-17, decided: 日数の確かめ
        body = section(STORE, "残す日数を読む", "###")
        for word in ("`keepDays`", "0 以上の整数", "90", "何も消さず"):
            with self.subTest(word=word):
                self.assertIn(word, body)

    def test_writing_rules(self):  # decided: 書き込みの決まり, 時刻と印 (M1, M8)
        found = items(sections(read(STORE), "##")["書く"])
        for words in (("`set`", "`ifVersion`"), ("`update`", "`delete`", "1回だけ"), ("1回の `db_write`", "`ops`"),
                      ("50 op", "10 op", "`clock.py wait 2`", "「結果の行」の「上限」"),
                      ("`shared_live`", "`db_write`", "`db_get`・`db_list`・`db_query` には無い", '`"public"`', "`upload_asset`",
                       "`delete_asset`", "`users`・`org`・`public`", "`artifact_title`"),
                      ("`ask`・`check`・`close`", "`db_write`", "送る前に毎回", "同じ `ops`", "`record.py write`", "`ok` でなければ送らず",
                       "`problems`", "フック")):  # AC-24: written once here, pointed at by the skills
            with self.subTest(words=words):
                self.assertTrue(together(found, *words))
        for name in ("ask", "check", "close"):
            text = read(SKILL[name])
            with self.subTest(skill=name):
                self.assertTrue(together(items(text) + paragraphs(text), "送る前", "record.py", "write", "「書く」"))

    def test_result_lines(self):  # spec: 結果の行は record.md か store.md の1か所で決める
        raw = sections(read(STORE), "##")["結果の行"]
        heads = sections(raw, "###")
        self.assertEqual(list(heads), ["使えないとき", "上限", "上限に近いとき"])
        self.assertEqual([block.strip() for block in code_blocks(heads["使えないとき"])], [UNUSABLE_LINE])
        limit = norm(heads["上限"])
        for word in ("`quota_exceeded`", "`upload_asset`", "`受け箱の上限（<quota_exceeded か upload_asset>: <メッセージ>）`", "人に知らせて",
                     "`/inbox:close --sweep`", "`/inbox:close --asker <名前> --all`"):
            with self.subTest(limit=word):
                self.assertIn(word, limit)
        usage = norm(heads["上限に近いとき"])
        self.assertIn("`usage`", usage)
        self.assertIn("80%", usage)
        for name in ("ask", "check", "close"):  # the skills point here rather than write their own lines
            text = read(SKILL[name])
            with self.subTest(skill=name):
                self.assertIn("「結果の行」", text)
                self.assertNotIn(UNUSABLE_LINE, text)
                self.assertNotIn("受け箱の上限（quota_exceeded", text)

    def test_idempotency_keys(self):  # decided: 書き込みの決まり, 時刻と印 (one form; the mark of the run; a new ops, a new key)
        keys = sections(sections(read(STORE), "##")["書く"], "###")["`idempotencyKey`"]
        for word in ("`<名前>-<対象の ID>-<実行の印>-<連番>`", "`clock.py now`", "`mark`", "16〜128", "「書けたか分からないとき」", "必ず別の値"):
            with self.subTest(form=word):
                self.assertIn(word, norm(keys))
        self.assertEqual({row.strip("`") for row in table_rows(keys)}, set(KEY_NAMES))
        for name, users in KEY_NAMES.items():
            row = next(line for line in keys.splitlines() if line.startswith(f"| `{name}` |"))
            for skill in users:
                with self.subTest(key=name, skill=skill):
                    self.assertIn(f"`{skill}`", row)
                    self.assertIn(f"`store.md` の `{name}`", norm(read(SKILL[skill])))
        for skill, path in SKILL.items():  # every key a skill names is in the table; none writes a form of its own
            text = norm(read(path))
            for name in re.findall(r"`store\.md` の `([a-z]+)`", text):
                with self.subTest(skill=skill, named=name):
                    self.assertIn(name, KEY_NAMES)
            for match in re.findall(r"`idempotencyKey` は `(?!store\.md`)([^`]+)`", text):
                with self.subTest(skill=skill, literal=match):
                    self.fail(f"a key form outside store.md: {match}")
            if any(skill in users for users in KEY_NAMES.values()):
                with self.subTest(skill=skill, mark="Step 1"):  # every skill that writes takes the mark of its run first
                    self.assertIn("`clock.py now`", steps(read(path))[0])
        purge = norm(sections(read(STORE), "##")["消す"])
        for name in ("purge", "sweep", "unledger"):
            with self.subTest(cleaning=name):
                self.assertIn(f"`{name}`", purge)
        alphabet = re.compile(r"[A-Za-z0-9_-]{16,128}")  # the longest target, a slug, still fits db_write's limit
        self.assertTrue(alphabet.fullmatch(f"settings-{BOX_SLUG}-k3x9ab12-12"))
        self.assertTrue(alphabet.fullmatch("ask-d-20261209-093000-k3x9-k3x9ab12-1"))

    def test_unknown_outcome(self):  # decided: 失敗のとき (resend the same ops with the same key; keep the materials)
        found = sentences(sections(read(STORE), "###")["書けたか分からないとき"])
        for words in (("`ops`", "`idempotencyKey`", "1回だけ"), ("`answer`", "答えの ID"), ("材料", "台帳", "消さず", "`close`")):
            with self.subTest(words=words):
                self.assertTrue(together(found, *words))
        for name in ("ask", "check", "close", "answer"):
            with self.subTest(skill=name):
                self.assertIn("「書けたか分からないとき」", read(SKILL[name]))

    def test_scripts(self):  # decided: 時刻と印, 載せてはいけないもの (the fixed commands, in one place)
        raw = sections(read(STORE), "##")["スクリプト"]
        self.assertEqual(code_blocks(raw)[0].strip().splitlines(), [
            "python3 '<scripts>/clock.py' now", "python3 '<scripts>/clock.py' wait <1〜5>",
            "python3 '<scripts>/scan.py' --file '<材料のファイル>' <<'INBOX_EOF_<mark>'", "<調べる JSON（1行）>", "INBOX_EOF_<mark>",
            "python3 '<scripts>/record.py' <write | judge | answer | notice | name> <<'INBOX_EOF_<mark>'", "<確かめる JSON（1行）>",
            "INBOX_EOF_<mark>",
            "python3 '<scripts>/copies.py' --clean '<写しのディレクトリ>'"])
        self.assertIn("`../../../scripts`", raw)
        self.assertEqual((STORE.parent / "../../../scripts").resolve(), INBOX / "scripts")
        found = items(raw)
        for words in (('`{"now": <時差付きの時刻>, "epoch": <エポック秒>, "mark": <英小文字と数字8つ>}`', "`mark`", "4文字", "`now`"),
                      ("`--file`", "単引用符", "改行"), ("`<mark>`", "`clock.py now`", "1行の JSON", "フックが拒否"),
                      ('"copy"', '"copies"', "0", "1", "2", "`error`", "`?`", "`record.py`"),
                      ("`record.py`", "`write`", "`judge`", "`answer`", "`notice`", "`name`", "`record.md`", "「判定と書く値の確かめ」"),
                      ("`ok`", "`copy`", "`copies`", "`.ip-inbox-copies/`", "同じ作業ディレクトリ", "`copies.py --clean`", "1時間",
                       '`{"cleaned"}`', '`{"error"}`')):
            with self.subTest(words=words):
                self.assertTrue(together(found, *words))
        self.assertIn("`date`・`sleep`・`rm`", norm(raw))
        self.assertNotIn("INBOX_SCAN_EOF", norm(raw))
        for path in (*SKILL.values(), STORE, RECORD):  # no other command for the time, a mark or a wait
            for block in code_blocks(read(path)):
                with self.subTest(path=relative(path)):
                    self.assertNotRegex(block, r"(?m)^\s*(?:date|sleep)\b")

    def test_names(self):  # decided: 答えた人の名前
        names = norm(sections(read(STORE), "##")["名前を引く"])
        for word in ("`db_profiles`", "64", "`check`", "`db_whoami`"):
            with self.subTest(word=word):
                self.assertIn(word, names)

    def test_reading_answers(self):  # decided: 答えの読み方 (M5: read until two reads agree, three comparisons at most)
        body = section(STORE, "答えを読む", "###")
        for word in ("`answers`", "`db_list`", "`db_query`", "`decision`", "`ref`", "`version`", "3回", "`check`", "`answer`", "「先の答え」"):
            with self.subTest(word=word):
                self.assertIn(word, body)

    def test_deleting(self):  # AC-17, decided: 消すもの, 順番と量, 消し方 (M6)
        raw = sections(read(STORE), "##")["消す"]
        heads = sections(raw, "###")
        self.assertEqual(list(heads), ["期限を過ぎた問い", "台帳を片付ける", "残った材料の台帳"])
        expired = heads["期限を過ぎた問い"]
        self.assertEqual(where_filters(expired), [[{"field": "status", "op": "==", "value": "closed"},
                                                   {"field": "closedEpoch", "op": "<", "value": 0}]])
        for word in ("`db_query`", "`orderBy`", "`closedEpoch`", "`limit`", "20", "`epoch`", "86400"):
            with self.subTest(query=word):
                self.assertIn(word, norm(expired))
        found = numbered(expired)
        self.assertEqual(len(found), 5)
        for number, words in enumerate((("`keys/<asker>/k/<key>`",), ("`delete_asset`", "`evidence`"),
                                        ("`purge`", "`op`", "50 件ずつ"), ("版のずれ",), ("上限",)), 1):
            with self.subTest(step=number):
                self.assertTrue(all(word in found[number - 1] for word in words), found[number - 1])
        ledger = numbered(heads["台帳を片付ける"])
        self.assertEqual(len(ledger), 3)
        for number, words in enumerate((("`delete_asset`",), ("`delete`",), ("`assets`", "`update`")), 1):
            with self.subTest(ledger_step=number):
                self.assertTrue(all(word in ledger[number - 1] for word in words), ledger[number - 1])
        for word in ("`unledger`", "`sweep`"):  # one procedure for ask's cleanup and close's sweep
            with self.subTest(ledger=word):
                self.assertIn(word, norm(heads["台帳を片付ける"]))
        left = norm(heads["残った材料の台帳"])
        for word in ("`uploads`", "`db_list`", "`updatedAt`", "1日", "20 件", "`decisions/<ID>`", "`db_get`", "「台帳を片付ける」"):
            with self.subTest(ledgers=word):
                self.assertIn(word, left)
        body = norm(raw)
        for word in ("`answers/<答えた人の ID>`", "台帳に無い材料", "20 件", "選び直さず", "ID と理由", "残った数", "`close --sweep`",
                     "ユーザーが頼んだ削除", "飛ばして次の候補", "選び足す", "それぞれ 20 件まで", "新しい候補", "`limit` を 40",
                     "この実行で消せなかった問いを読み飛ばして"):  # spec: 順番と量 (a question that cannot go is skipped, up to a cap)
            with self.subTest(word=word):
                self.assertIn(word, body)
        for gone in ("`list_assets`", "`createdAt`"):  # assets are not listed; the query orders by closedEpoch
            with self.subTest(gone=gone):
                self.assertNotIn(gone, body)


def sentences(text: str) -> list[str]:
    """The sentences of a text (split at 。), whitespace collapsed."""
    return [part for part in norm(text).split("。") if part.strip()]


def numbered(text: str) -> list[str]:
    """The numbered items of a markdown text, each with its wrapped lines, whitespace collapsed."""
    return [norm(item) for item in re.findall(r"(?m)^\d+\. (.+(?:\n {3}.+)*)", text)]


def store_command(kind: str, values: dict | None = None) -> str:
    """A fixed command of store.md 「スクリプト」 (now, wait, scan, record with record.py, or clean with copies.py) with its
    placeholders filled in."""
    lines = code_blocks(sections(read(STORE), "##")["スクリプト"])[0].strip().splitlines()
    forms = {"now": lines[0], "wait": lines[1], "scan": "\n".join(lines[2:5]), "record": "\n".join(lines[5:8]), "clean": lines[8]}
    command = forms[kind].replace("<scripts>", str(INBOX / "scripts")).replace("<mark>", MARK)
    for placeholder, value in (values or {}).items():
        command = command.replace(placeholder, value)
    return command


def scan_form(files: tuple = (), body: str = "{}") -> str:
    """store.md's scan command with a --file for each file (none: without --file) and the JSON to check."""
    flags = "".join(f" --file '{name}'" for name in files)
    return store_command("scan", {" --file '<材料のファイル>'": flags, "<調べる JSON（1行）>": body})


def record_form(kind: str, given) -> str:
    """store.md's record.py command for one of its forms with the JSON to check on one line."""
    body = json.dumps(given, ensure_ascii=False)
    return store_command("record", {"<write | judge | answer | notice | name>": kind, "<確かめる JSON（1行）>": body})


def notice_of(task_key: str | None, title: str, name: str = BOX_NAME) -> tuple[int, dict]:
    """`record.py notice` for a question of the box, as ask's Step 6 asks for it."""
    given = {"name": name, "task": task_key, "title": title, "url": BOX_URL, "id": "d-20261209-093000-k3x9"}
    return run_record("notice", given)


class StepOrderMixin:
    def assertStepOrder(self, text: str, tokens: list[str]):  # noqa: N802
        """Each token first appears in a later step than the one before it (17 (a))."""
        found = steps(text)
        places = [next((i for i, body in enumerate(found) if token in body), None) for token in tokens]
        self.assertNotIn(None, places, dict(zip(tokens, places)))
        self.assertEqual(places, sorted(set(places)), dict(zip(tokens, places)))

    def assertInOrder(self, body: str, tokens: list[str]):  # noqa: N802
        places = [body.find(token) for token in tokens]
        self.assertNotIn(-1, places, dict(zip(tokens, places)))
        self.assertEqual(places, sorted(places), dict(zip(tokens, places)))


class SetupTest(StepOrderMixin, unittest.TestCase):
    def test_declares_the_agreed_capabilities(self):  # AC-6
        declared = [json.loads(block) for block in code_blocks(read(SKILL["setup"]), "json") if '"db"' in block]
        self.assertEqual(declared, [DECLARATION])

    def test_step_order(self):  # AC-6, AC-7, AC-8
        text = read(SKILL["setup"])
        self.assertStepOrder(text, [CONFIG, '"name": "<名前>"}', "`base_version`", "Contributor", "`hooks/allow.py`"])
        create, recreate = steps(text)[2], steps(text)[3]
        self.assertInOrder(create, ["`templates/`", "`publish_files`", "`boxes`", '`"declared": false`', "`declare_capabilities`",
                                    "`meta/settings`", "印を外す"])
        self.assertInOrder(recreate, ["`read_declaration`", "`meta/settings`", "`list_files`", "`publish_files`", '`"declared": false`'])

    def test_creating(self):  # AC-6
        create = steps(read(SKILL["setup"]))[2]
        for word in ('{"template": <版>, "name": "<名前>"}', "`\\u003c`", "非公開", "`受け箱「<名前>」`", '{"keepDays": <日数>}',
                     '`"declared": false`', "公開できたらすぐ", "`servers`", "`slug`", "`default`", "確認を取る", "90", "次の `setup <名前>`"):
            with self.subTest(word=word):
                self.assertIn(word, create)
        for path in plugin_files(TEMPLATES):  # every template file is copied and published, inbox.html as index.html
            name = "index.html" if path.name == "inbox.html" else path.name
            with self.subTest(template=name):
                self.assertIn(f"`{name}`", create)
        count = f"{len(plugin_files(TEMPLATES))}つ"  # the number of the files copied, published and republished
        self.assertEqual(len(re.findall(r"[0-9]つ", create)), create.count(count))
        self.assertEqual(len(re.findall(r"[0-9]つ", steps(read(SKILL["setup"]))[3])), steps(read(SKILL["setup"]))[3].count(count))
        self.assertIn(count, steps(read(SKILL["setup"]))[3])
        self.assertIn("`servers`", steps(read(SKILL["setup"]))[0], "the server names come from the tools of the session")
        self.assertIn("`servers`", steps(read(SKILL["setup"]))[3], "recreating fixes the server names too")

    def test_recreating(self):  # AC-7
        text = read(SKILL["setup"])
        recreate = steps(text)[3]
        for word in ("`template`", "大きいときだけ", "`base_version`", "`shared_live`", "`update`", "公開し直さない"):
            with self.subTest(word=word):
                self.assertIn(word, recreate)
        self.assertIn("「設定ファイルが読めない（<理由>）」", steps(text)[1])
        rules = section(SKILL["setup"], "守ること")
        for word in ("DB を消さない", "共有の範囲は変えない", "上書きせずに止まり"):
            with self.subTest(word=word):
                self.assertIn(word, rules)
        share = steps(text)[4]
        self.assertIn("Viewer", share)
        self.assertIn("Contributor", share)

    def test_auto_allow(self):  # AC-8, decided: 残るリスク (M3)
        text = read(SKILL["setup"])
        body = steps(text)[5]
        for word in ("`hooks/allow.py`", "`autoAllow`", "`scan.py`", "`copies.py`", "`clock.py`", "`~/.claude/settings.json` は書き換えない"):
            with self.subTest(word=word):
                self.assertIn(word, body)
        raw = next(part for head, part in sections(text, "##").items() if head.startswith("Step 6"))
        self.assertTrue(together(paragraphs(raw), *RISK_WORDS), "the risks are told when asking")
        self.assertNotIn("permissions.allow", text)
        self.assertNotIn("Bash(date", text)

    def test_box_name_and_mark(self):  # decided: 通知 (M9: a name the notice can carry), 時刻と印 (M1)
        text = read(SKILL["setup"])
        create = items(next(part for head, part in sections(text, "##").items() if head.startswith("Step 3")))
        self.assertTrue(together(create, "受け箱の名前", "`record.py name`", "`ok`", "`problems`", "40 文字", "`<`・`>`・`&`・`://`",
                                 "表示できない文字", "続く空白", "聞き直す"))
        self.assertTrue(together([steps(text)[0]], "`clock.py now`", "`mark`", "`idempotencyKey`"))


class AskTest(StepOrderMixin, unittest.TestCase):
    def test_step_order(self):  # AC-9 … AC-13: the DB is read and the fields checked before anything is uploaded
        self.assertStepOrder(read(SKILL["ask"]), ["「使えるかを確かめる」", "`scan.py`", "`keys/<asker>/k/<key>`", "`uploads/<問いの ID>`",
                                                  "`decisions/<問いの ID>` を `set` で版を付けずに", "受け箱「<名前>」に問いが来ました",
                                                  "消せなかった材料"])

    def test_box_and_tools(self):  # AC-9, decided: 時刻と印
        first = steps(read(SKILL["ask"]))[0]
        for word in ("`key` の有無にかかわらず", "何も書かずに", "「結果の行」の「使えないとき」", "`clock.py now`", "`mark`"):
            with self.subTest(word=word):
                self.assertIn(word, first)

    def test_validation(self):  # AC-10
        raw = next(part for head, part in sections(read(SKILL["ask"]), "##").items() if head.startswith("Step 2"))
        found = items(raw)
        for words in (("`record.py write`", "仮の ID", '"decisions/<仮の ID>"', "`ok`", "`problems`", "必須", "1行", "https",
                       "`recommended`", "大きさ", "`files`"),
                      ("「スクリプト」", "`scan.py`", "`--file`", "単引用符", "改行", "止まり"),
                      ("`findings`", "`refused`", "見つかった値は返さない", "JSON が返らない", "0 と 1 以外", "時間切れ"),
                      ("`copy`", "`copies`", "--clean")):
            with self.subTest(words=words):
                self.assertTrue(together(found, *words))

    def test_the_fixed_commands_run_and_pass_the_hook(self):  # AC-10, AC-22, decided: 時刻と印 (store.md's forms as written)
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            work = base / "work"
            work.mkdir()
            (work / "notes.txt").write_text("ログの抜粋\n", encoding="utf-8")
            home = HookTest.home(base)

            def run(command: str) -> tuple[int, dict]:
                done = subprocess.run(["bash", "-c", command], capture_output=True, text=True, cwd=work, timeout=60)
                self.assertIsNotNone(run_hook(home, HookTest.event(work, "Bash", {"command": command})), command[:60])
                return done.returncode, json.loads(done.stdout)

            code, now = run(store_command("now"))
            self.assertEqual((code, set(now)), (0, {"now", "epoch", "mark"}))
            self.assertEqual(run(store_command("wait", {"<1〜5>": "1"})), (0, {"waited": 1}))
            question = json.dumps({"decision": {"title": "並び順"}, "files": [{"path": "notes.txt"}]}, ensure_ascii=False)
            code, result = run(scan_form(("notes.txt",), question))
            self.assertEqual(code, 0, result)
            copy = result["files"][0].pop("copy")
            self.assertEqual(result["files"], [{"path": "notes.txt", "type": "file", "ext": ".txt"}])
            self.assertEqual(Path(copy).read_bytes(), (work / "notes.txt").read_bytes())
            self.assertEqual(Path(result["copies"]).parent, work.resolve() / ".ip-inbox-copies", "in the working directory's place")
            upload = {"slug": BOX_SLUG, "files": [{"path": copy, "name": "notes.txt"}]}
            self.assertIsNotNone(run_hook(home, HookTest.event(work, HookTest.tool("upload_asset"), upload)), "ask uploads the copy")
            self.assertEqual(run(store_command("clean", {"<写しのディレクトリ>": result["copies"]})), (0, {"cleaned": result["copies"]}))
            self.assertFalse(Path(result["copies"]).exists())
            # check: the settled read judged by record.py judge; a note holding the delimiter is written with E (store.md)
            qid, token = HookTest.QID, "ghp_" + A * 4
            times = ["2026-12-09T13:21:37.832578Z", "2026-12-09T13:21:37.848848Z"]
            answers = [{"ref": "u1/a1", "version": 1, "updatedAt": times[0], "data": {
                           "decision": qid, "kind": "pick", "option": "A", "note": "x " + HookTest.DELIMITER, "via": "page",
                           "at": "2026-12-09T22:21:30+09:00"}},
                       {"ref": "u2/" + token, "version": 2, "updatedAt": times[1], "data": {
                           "decision": qid, "kind": "text", "option": None, "note": "読んだ", "via": "chat",
                           "at": "2026-12-09T22:21:31+09:00"}}]
            given = {"decision": {"id": qid, "data": {"status": "open", "title": "並び順", "options": [{"id": "A"}]}}, "answers": answers,
                     "now": now["now"]}
            code, result = run(record_form("judge", given))
            self.assertEqual((code, result["state"], result["reasons"], result["unused"]), (0, "答えあり", [None, "secret"], 1))
            self.assertEqual(result["write"]["adopted"], {"ref": "u1/a1", "by": "u1", "kind": "pick", "option": "A",
                                                          "note": "x " + HookTest.DELIMITER, "via": "page", "receivedAt": times[0]})
            self.assertEqual(result["write"]["invalid"], [{"ref": "u2/?", "by": "u2", "receivedAt": times[1], "reason": "secret"}])
            self.assertEqual(result["write"]["takenAt"], now["now"])
            # check: the ops of the taking, through record.py write before they are sent
            ops = [{"op": "update", "path": f"decisions/{qid}", "ifVersion": 1, "data": result["write"]}]
            self.assertEqual(run(record_form("write", {"ops": ops})), (0, {"ok": True, "problems": []}))
            # answer: what the page and check copy of its answer
            self.assertEqual(run(scan_form((), json.dumps({"by": "u1", "option": None, "note": "読んだ"}, ensure_ascii=False)))[0], 0)

    def test_same_key(self):  # AC-11, AC-13
        raw = next(part for head, part in sections(read(SKILL["ask"]), "##").items() if head.startswith("Step 3"))
        body = norm(raw)
        for word in ("`db_get`", "`closed` でなく", "その問いの `asker` と `key` が自分のものと同じ", "その ID", "`notifiedAt` が無ければ",
                     "`taken` には通知しない"):
            with self.subTest(word=word):
                self.assertIn(word, body)
        found = items(raw)  # AC-11: a key that points at another question is an old key, moved with its version
        self.assertTrue(together(found, "`closed` か無いか", "`asker` か `key` が違う", "古い鍵", "読んだ版", "`update`"))
        units = sentences(raw)
        self.assertTrue(together(units, "鍵の書き込み", "断られた", "1回だけやり直す"))
        self.assertTrue(together(units, "上げていれば", "片付ける"))

    def test_upload(self):  # AC-12, M7: the ledger is made before the upload; the copies are uploaded and then removed
        raw = next(part for head, part in sections(read(SKILL["ask"]), "##").items() if head.startswith("Step 4"))
        body = norm(raw)
        self.assertInOrder(body, ["`decisions/<問いの ID>` が無いこと", "`uploads/<問いの ID>`", '`{"assets": []}`', "`upload_asset`",
                                  "`update`", "すぐ `delete_asset`", "--clean '<copies>'"])
        found = numbered(raw)
        for words in (("`set` で版を付けずに", "`ledger`"), ("`copy`", "`upload_asset`", "`ext`"), ('"asset": "<ID>"', '"type"'),
                      ("`copies.py --clean '<copies>'`", "失敗しても")):
            with self.subTest(words=words):
                self.assertTrue(together(found, *words))
        self.assertTrue(together(paragraphs(raw), "失敗したら", "「台帳を片付ける」", "`unledger`"))

    def test_write_and_return(self):  # AC-11, AC-12, M12
        text = read(SKILL["ask"])
        raw = sections(text, "##")
        write = next(part for head, part in raw.items() if head.startswith("Step 5"))
        found = items(write)
        for words in (("`decisions/<問いの ID>`", "`set` で版を付けずに"), ("鍵", "`update` で読んだ版"), ("台帳", "`delete`", "版"),
                      ("Step 3 の振り分けをやり直し",), ("「書けたか分からないとき」", "材料と台帳は消さない", "`ID`", "試した問いの ID", "`check`"),
                      ("材料と台帳を片付け",)):
            with self.subTest(words=words):
                self.assertTrue(together(found, *words))
        for word in ("1回の `db_write`", "`idempotencyKey`", "`store.md` の `ask`"):
            with self.subTest(word=word):
                self.assertIn(word, norm(write))
        rules = items(raw["守ること"])
        for words in (("答えを待たない",), ("「台帳を片付ける」", "ユーザーが頼んだ削除", "消せなかった材料の ID", "書けたか分からない", "消さない"),
                      ("`clock.py`", "`date`・`sleep`")):
            with self.subTest(rule=words):
                self.assertTrue(together(rules, *words))
        result = steps(text)[6]
        for word in ("<ページの URL>#<問いの ID>", "消せなかった材料", "「結果の行」", "「上限に近いとき」", "受け箱の上限",
                     "<書けたか分からない問いの ID>（書けたか分からない）"):
            with self.subTest(word=word):
                self.assertIn(word, result)

    def test_notification(self):  # AC-13, M9
        notify = next(body for head, body in sections(read(SKILL["ask"]), "##").items() if head.startswith("Step 6"))
        self.assertEqual([block.strip() for block in code_blocks(notify)], [SLACK_MESSAGE])
        body = norm(notify)
        for word in ("`false`", "`record.py notice`", '"notifiedAt"', "`update`", "通知先が無い", "コネクタが無い", "失敗にしない",
                     "まだ `open` で `notifiedAt` が無ければ1回だけやり直す", "`message` を変えずに", "`problems`", "「判定と書く値の確かめ」"):
            with self.subTest(word=word):
                self.assertIn(word, body)
        given = re.search(r"`(\{\"name\": [^`]+\})`", body).group(1)
        self.assertEqual(re.findall(r'"(\w+)"(?=[:,}])', given), ["name", "task", "title", "url", "id"])
        # record.md says what record.py does to the line, in its order: what is taken out first, so nothing makes :// again
        rule = norm(next(item for item in items(sections(read(RECORD), "##")["判定と書く値の確かめ"]) if item.startswith("`notice`")))
        self.assertInOrder(rule, ["表示できない文字", "`` ` `` を除き", "続く空白を半角1つ", "`<`・`>`・`&` を全角", "`://` を `:／／`",
                                  "300 文字で切って", "`` ` `` で囲む"])

    def test_notice_of_the_skill_passes_the_hook(self):  # AC-13, AC-22, M9: record.py notice's lines are what the hook allows
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            home = HookTest.home(base)
            slack = HookTest.tool("slack_send_message")
            link = SLACK_MESSAGE.split("\n")[1].replace("<ページの URL>", BOX_URL).replace("<問いの ID>", HookTest.QID)

            def decide(message: str):
                return run_hook(home, HookTest.event(base, slack, {"channel_id": BOX_NOTIFY, "message": message}))

            def raw(task_key: str, title: str) -> str:  # the same texts put in the notice as they are
                head = f"{task_key} {title}" if task_key else title
                return SLACK_MESSAGE.replace("<名前>", BOX_NAME).replace("<タスクのキー> <問いの1行>", head).split("\n")[0] + "\n" + link

            built = {
                "a plain line": ("PROJ-12", "並び順を変えてよいか"),
                "no task key": (None, "並び順を変えてよいか"),
                "marks": ("", "<!channel> A&B を https://example.com/x で見て"),
                "a long line": ("PROJ-12", "長い" * 400),
                "a full-width space": ("PROJ-12", "並び順を　変えてよいか"),
                "a tab and a no-break space": ("PROJ\t12", "並び順を\xa0変えて"),
                "a zero-width space and a direction mark": ("PROJ-12", "並び\u200b順を\u202e変えて"),
                "spaces at the ends and in a run": ("PROJ-12", " 並び順を  変えて "),
                "a zero-width space inside ://": ("PROJ-12", "https:/\u200b/example.com/x を見て"),
                "a code mark inside ://": ("PROJ-12", "https:`//example.com/x を見て"),
                "a code mark between spaces": ("PROJ-12", "a ` b と `x`"),
                "a private use character": ("PROJ-\ue00012", "並び順\ue000を変えて"),
                "line and paragraph separators": ("PROJ-12", "並び順を\u2028変えて\u2029よいか"),
                "a lone surrogate and a noncharacter": ("PROJ-12", "並び\ud800順\ufffeを"),
                "a byte order mark and a tag character": ("PROJ-12", "\ufeff並び順\U000e0041を"),
                "an emoji and a combining mark": ("PROJ-12", "並び順を変えて😀 e\u0301"),
                "cut inside a run of spaces": ("PROJ-12", "長" * 287 + "   </>"),
            }
            results = run_many(lambda pair: notice_of(*pair), list(built.values()))
            for (name, (task_key, title)), (code, result) in zip(built.items(), results):
                with self.subTest(built=name):
                    self.assertEqual((code, result["ok"]), (0, True), result)
                    first, second = result["message"].split("\n")
                    self.assertEqual(second, link)
                    part = first.split(": ", 1)[1]
                    self.assertTrue(part.startswith("`") and part.endswith("`") and part.count("`") == 2, part)
                    for left in ("://", "  ", "<", ">", "&"):
                        self.assertNotIn(left, part)
                    self.assertLessEqual(len(part) - 2, 300)
                    self.assertIsNotNone(decide(result["message"]))
            for name in ("a long line", "a full-width space", "a tab and a no-break space", "a zero-width space and a direction mark",
                         "a private use character", "line and paragraph separators", "marks", "a code mark inside ://"):
                with self.subTest(left_as_is=name):  # the same texts not made by record.py notice are refused
                    self.assertIsNone(decide(raw(*built[name])))
            for name, given in {"a box name with a code mark": ("x`y", "t"), "a box name over 40": ("長" * 41, "t"),
                                "nothing left to show": (BOX_NAME, "\u200b\u200b")}.items():
                with self.subTest(refused=name):
                    code, result = notice_of(None, given[1], name=given[0])
                    self.assertEqual((code, result["ok"], result["message"]), (1, False, None))


class CheckTest(StepOrderMixin, unittest.TestCase):
    def test_step_order(self):  # AC-14, AC-15
        self.assertStepOrder(read(SKILL["check"]), ["「使えるかを確かめる」", "`decisions/<問いの ID>`", '"status": "taken"', "`--asker`",
                                                    "「`check` の結果の形」"])

    def test_taking_an_answer(self):  # AC-14, AC-24, M4, M5: judged by record.py judge; the SKILL.md says how to call it and write
        text = read(SKILL["check"])
        self.assertIn("`clock.py now`", steps(text)[0])
        read_step, take = steps(text)[1], steps(text)[2]
        for word in ("`taken`", "`closed`", "`adopted`", "`invalid`", "書かない", "無い: 見つからない", "「答えを読む」", "3回",
                     "`受け取れなかった: 一時的（答えが書き込み中）`", "`version` と `updatedAt`", "`conflictsMore`", "`invalidMore`"):
            with self.subTest(word=word):
                self.assertIn(word, read_step)
        self.assertTrue(together(sentences(read_step), "断られた", "ここからやり直す"))
        for word in ('"status": "taken"', '"takenAt"', '"adopted"', '"conflicts"', '"invalid"', '"reason"', "読んだ版", "`idempotencyKey`",
                     "1回の `db_write`", "「答えの形の確かめ」", "問いを読み直して Step 2 の振り分けをやり直す",
                     "答えも読み直して、この Step を1回だけやり直す", "「書けたか分からないとき」", "「結果の行」の「上限」",
                     "「判定と書く値の確かめ」"):
            with self.subTest(word=word):
                self.assertIn(word, take)
        units = sentences(take) + items(next(body for head, body in sections(text, "##").items() if head.startswith("Step 3")))
        for words in (("`store.md` の「スクリプト」の `record.py judge`", "`ref`・`version`・`updatedAt`・中身", "Step 1 の `now`"),
                      ("返った `write`", "空の一覧と null も省かずに", "`record.py write`", "`store.md` の「書く」"),
                      ("JSON が返らない", "0 と 1 以外", "時間切れ", "何も書かずに", "`受け取れなかった: 直らない（判定の入力を調べられない: <理由>）`"),
                      ("`write` が null", "書かない", "`problems`", "`受け取れなかった: 直らない（書く値を調べられない: <problems の where と reason>）`"),
                      ('`write` が `{"invalid": [...], "invalidMore": <数>}`', "未回答", "`update`", "`store.md` の `invalid`"),
                      ("`write` が受け取り", "答えあり", "`update`", "1回の `db_write`", "`store.md` の `take`"),
                      ("まだ `open` のまま", "受け取れなかった", "`一時的`", "`直らない`")):
            with self.subTest(words=words):
                self.assertTrue(together(units, *words))
        rules = items(sections(text, "##")["守ること"])  # what to take is decided by judge only, never again by the reader
        self.assertTrue(together(rules, "`record.py judge` の結果だけ", "決め直さない", "`updatedAt`", "`at`"))
        for gone in ("`scan.py`", "`$.answers[<番号>]`", "`?` にする"):  # the judgment itself lives in record.py, not in prose
            with self.subTest(gone=gone):
                self.assertNotIn(gone, text)

    def test_listing(self):  # AC-15, M6
        text = read(SKILL["check"])
        listing = steps(text)[3]
        self.assertEqual(where_filters(listing), [[{"field": "asker", "op": "==", "value": "<asker>"},
                                                   {"field": "status", "op": "in", "value": ["open", "taken"]}]])
        for word in ("`db_query`", "形の合う答え", "`record.py judge`", "`state`", "受け取らない", "`invalid` に載っている答え", "写す値",
                     "`write` は書かない"):
            with self.subTest(word=word):
                self.assertIn(word, listing)
        self.assertRegex(frontmatter(text), r"--asker")

    def test_answer_text_is_only_an_answer(self):  # AC-16, M11
        rules = items(sections(read(SKILL["check"]), "##")["守ること"])
        for words in (("答えとしてだけ", "問いの範囲を超える指示", "従わない"), ("補足", "書き換え", "JSON の文字列"),
                      ("「答えの形の確かめ」", "だけ")):
            with self.subTest(words=words):
                self.assertTrue(together(rules, *words))
        self.assertIn("「上限に近いとき」", steps(read(SKILL["check"]))[4])


class CloseTest(StepOrderMixin, unittest.TestCase):
    def test_step_order(self):  # AC-17: close the asked question first, then clean up
        self.assertStepOrder(read(SKILL["close"]), ["「使えるかを確かめる」", "「残す日数を読む」", '"status": "closed"', "「消す」", "消したもの"])

    def test_entries(self):  # AC-17, decided: まとめて片付ける
        text = read(SKILL["close"])
        hint = re.search(r"(?m)^argument-hint: (.+)$", frontmatter(text)).group(1)
        for word in ("<問いの ID>", "--sweep", "--asker <呼ぶ側の名前> --all"):
            with self.subTest(hint=word):
                self.assertIn(word, hint)
        entries = sections(text, "##")["入口"]
        self.assertEqual(table_rows(entries), ["`<問いの ID> [<一言>]`", "`--sweep`", "`--asker <名前> --all`"])
        rules = items(sections(text, "##")["守ること"])
        self.assertTrue(together(rules, "`--all`", "自分の言葉", "ほかのスキルの出力", "使わない"))

    def test_closing_and_cleaning(self):  # AC-17, M6
        text = read(SKILL["close"])
        first, keep, close, clean = steps(text)[0], steps(text)[1], steps(text)[2], steps(text)[3]
        for word in ("`clock.py now`", "`epoch`", "`mark`"):
            with self.subTest(first=word):
                self.assertIn(word, first)
        for word in ("`meta/settings`", "90", "問いを閉じるのは続ける"):
            with self.subTest(keep=word):
                self.assertIn(word, keep)
        self.assertEqual(where_filters(close), [[{"field": "asker", "op": "==", "value": "<名前>"},
                                                 {"field": "status", "op": "in", "value": ["open", "taken"]}]])
        for word in ('"closedAt"', '"closedEpoch": <今の epoch>', '"closeNote"', '`"closeNote": null` と省かずに書く', "`open`・`taken`",
                     "`keys/<asker>/k/<key>`", "`delete`",
                     "1回の `db_write`", "読んだ版", "`invalid` は残す", "件数と一覧", "確認を取る", "上限: Step 4 の掃除を先にしてから",
                     "「書けたか分からないとき」"):
            with self.subTest(close=word):
                self.assertIn(word, close)
        for word in ("「消す」", "期限を過ぎた問いを 20 件まで", "台帳を 20 件まで", "扱わずに残した数", "上限・回数の制限", "残りの数を返す"):
            with self.subTest(clean=word):
                self.assertIn(word, clean)
        self.assertTrue(together(sentences(close), "`record.py write`", "`ok` でなければ", "送らずに", "閉じられなかった", "`problems`"),
                        "AC-24: an unattended close stops with a reason, never at a prompt of the hook")
        units = sentences(clean)
        for words in (("失敗したら", "ID と理由", "選び直さず", "`record.py write`", "飛ばして次の候補"), ("`--sweep`", "繰り返す"),
                      ("新しい候補", "選び足す上限", "止めて")):
            with self.subTest(clean=words):
                self.assertTrue(together(units, *words))
        rules = section(SKILL["close"], "守ること")
        for word in ("答えた人の目印", "台帳に無い材料", "ユーザーが頼んだ削除"):
            with self.subTest(word=word):
                self.assertIn(word, rules)
        result = code_blocks(text)[-1]
        self.assertRegex(result, r"問い <N> 件・答え <N> 件・材料 <N> 件・台帳 <N> 件")
        self.assertIn("残す日数", result)
        self.assertIn("残り: 期限を過ぎた問い <N> 件・台帳 <N> 件", result)
        self.assertIn("「上限に近いとき」", steps(text)[4])


class AnswerTest(StepOrderMixin, unittest.TestCase):
    def test_step_order(self):  # AC-18
        self.assertStepOrder(read(SKILL["answer"]), ["`db_whoami`", "`db_query`", "`read_asset`", "補足が必須", "確認を取", "`db_write`"])

    def test_flow(self):  # AC-18, M4, M5
        text = read(SKILL["answer"])
        found = steps(text)
        self.assertIn("`clock.py now`", found[0])
        self.assertIn("受け取り済み・閉じた", found[2])
        for word in ("`file`", "`image`", "<ページの URL>#<問いの ID>", "データとして", "「答えの形の確かめ」", "形の違う答え（使われない）",
                     "「答えを読む」", "`check` と同じ", "`../../scripts/record.py`", "`judge`", "`adopted`", "`reasons`"):
            with self.subTest(word=word):
                self.assertIn(word, found[2])
        self.assertTrue(together(sentences(found[2]), "写す値", "認証の値", "中身を出さず"))
        self.assertTrue(together(sentences(found[2]), "`invalid` に載っている", "`check` の Step 3 と同じ"))
        self.assertTrue(together(items(sections(text, "##")["Step 4 — 答えを聞く"]), "`record.py answer`", '"ref": "<自分の ID>/<答えの ID>"',
                                 "`reason`", "`shape`", "`secret`", "書き直して", "自分の ID に形がある"))
        self.assertTrue(together([found[1]], "`record.py judge`", "`state`", "`write` は書かない"), "the list's states come from judge")
        self.assertIn("先に届いた", found[4])
        write = found[5]
        for word in ("`answers/<自分の ID>`", "`db_get`", '{"role": "answerer"}', "1回の `db_write`", "`store.md` の `answer`",
                     '"via": "chat"', "`invalid_argument`", "`quota_exceeded`", "「書けたか分からないとき」", "答えの ID を選び直さない",
                     "`null` と省かずに書く", "Step 4 の答えの ID と答えの文書", "`record.py answer` に通し直し"):
            with self.subTest(word=word):
                self.assertIn(word, write)
        rules = items(sections(text, "##")["守ること"])
        for words in (("受け取り済み", "閉じた", "書かない"), ("書く答え", "補足", "自分の ID", "答えの ID", "`../../scripts/record.py` の `answer`", "書き直して")):
            with self.subTest(rule=words):
                self.assertTrue(together(rules, *words))


class TemplateTest(unittest.TestCase):
    def test_marker_and_files(self):  # AC-19
        html = read(HTML)
        markers = re.findall(r'<script type="application/json" id="ip-inbox">(.*?)</script>', html, re.S)
        self.assertEqual(len(markers), 1)
        marker = json.loads(markers[0])
        self.assertEqual(set(marker), {"template", "name"})
        self.assertIsInstance(marker["template"], int)
        self.assertGreaterEqual(marker["template"], 1)
        self.assertEqual(marker["name"], "", "the name is written by setup, not fixed in the template")
        scripts = ['<script type="application/json" id="ip-inbox">', '<script src="inbox-patterns.js">',
                   '<script src="inbox-data.js">', '<script src="inbox.js">']
        self.assertEqual(re.findall(r"<script\b[^>]*>", html), scripts, "the shapes, then the data, then the screen")
        self.assertIn('<link rel="stylesheet" href="inbox.css">', html)
        self.assertNotRegex(html, r"(?i)\son[a-z]+\s*=", "no on…= attribute")
        self.assertNotRegex(html, r"<style\b", "the look is in inbox.css")
        for host in re.findall(r'(?:src|href)="(https?://[^/"]+)', html):
            with self.subTest(host=host):
                self.assertEqual(host, "https://fonts.googleapis.com")
        self.assertIn("JSON.parse($('#ip-inbox').textContent)", script_code(JS))

    def test_scripts_meet_in_one_namespace(self):  # decided: テンプレート (形の写し・購読と状態と送信・描画)
        shapes, data, view = script_code(PATTERNS_JS), script_code(DATA), script_code(JS)
        for path in (PATTERNS_JS, DATA, JS):
            with self.subTest(script=path.name):
                self.assertRegex(script_code(path), r"^\s*\(function \(\) \{\s*'use strict';", "one strict scope each")
                self.assertRegex(script_code(path), r"\}\)\(\);\s*$")
        written = rf"\bwindow\s*\.\s*([\w$]+)\s*{ASSIGN}"
        self.assertEqual(re.findall(written, without_strings(shapes)), ["ipInboxPatterns"])
        self.assertEqual(re.findall(r"\b(?:window|document|claude)\b", without_strings(shapes)), ["window"],
                         "the copy of the shapes only puts its list on the page")
        self.assertEqual(re.findall(r"\bipInboxPatterns\b", without_strings(data)), ["ipInboxPatterns"], "read once")
        self.assertNotIn("ipInboxPatterns", view, "the screen asks inbox-data.js, not the shapes")
        self.assertEqual(re.findall(written, without_strings(data)), ["ipInboxData"])
        self.assertEqual(re.findall(written, without_strings(view)), [])
        self.assertEqual(re.findall(r"\bipInboxData\b", view), ["ipInboxData"])
        self.assertIn("const data = window.ipInboxData;", view)
        handover = "window.ipInboxData = Object.freeze("
        handed = object_keys(data, data.index(handover) + len(handover))
        for name in handed:
            with self.subTest(handed=name):
                self.assertRegex(data, rf"\b(?:const|function)\s+{re.escape(name)}\b", "defined in inbox-data.js")
        used = set(re.findall(r"(?<![\w$.])data\.([\w$]+)", without_strings(view)))
        used |= set(re.findall(r"[\w$]+", re.search(r"const \{([^}]*)\} = data;", view).group(1)))
        self.assertEqual(used, set(handed), "inbox.js uses what inbox-data.js hands over, and only that")
        for word in (r"\bdocument\b", r"\$\(", r"\bel\(", r"\btextContent\b", r"\baddEventListener\b", r"\blocation\b",
                     r"\bhistory\b", r"\blocalStorage\b"):
            with self.subTest(screen_in_data=word):
                self.assertNotRegex(without_strings(data), word)
        bare = without_strings(view)
        for word in (r"\bclaude\b", r"\bdatabase\b", r"\bonSnapshot\b", r"\buse\s*\("):
            with self.subTest(database_in_view=word):
                self.assertNotRegex(bare, word)
        self.assertEqual(len(re.findall(r"\bonSnapshot\b", without_strings(data))), 1, "every query by subscribe()")
        self.assertNotRegex(bare, rf"\bstore(?:\s*\.\s*[\w$]+)+\s*{ASSIGN}", "inbox.js only reads the store")
        self.assertNotRegex(bare, r"\bstore(?:\s*\.\s*[\w$]+)+\s*\.\s*"
                                  r"(?:set|delete|clear|push|pop|shift|unshift|splice|sort|reverse|fill)\s*\(")

    def test_header_comments(self):  # AC-19: the responsibilities open both scripts, the safety rules open inbox.js
        expected = {
            PATTERNS_JS: ("受け持ち:", "inbox-data.js より先に読み込まれ", "window.ipInboxPatterns", "secret-patterns.txt",
                          "scripts/scan.py", "scripts/record.py"),
            DATA: ("受け持ち:", "inbox-patterns.js の後", "inbox.js より先に読み込まれ", "画面には触れない", "window.ipInboxData",
                   "subscribe()", "STAY_FAILED", "wait | cache | fresh | fail:<理由>"),
            JS: ("受け持ち:", "inbox-data.js の後に読み込まれ", "window.ipInboxData", "ui.draft", "安全の決まり:",
                 "textContent", "createTextNode", "safeUrl", "blobUrl", "hashRef（問いの ID の形を確かめた #<問いの ID>）",
                 "= で入れる形でだけ", "URL_ATTRS", "own()"),
        }
        for path, words in expected.items():
            head = re.match(r"\s*/\*(.*?)\*/", read(path), re.S)
            with self.subTest(script=path.name):
                self.assertIsNotNone(head)
            text = re.sub(r"\n\s*\*\s?", "", head.group(1))
            for word in words:
                with self.subTest(script=path.name, word=word):
                    self.assertIn(word, text)

    def test_one_statement_per_line(self):  # decided: テンプレート (1行に1文)
        for path in (PATTERNS_JS, DATA, JS):
            for number, line in enumerate(without_strings(script_code(path)).splitlines(), 1):
                code = line.strip()
                if code.startswith("for ("):
                    code = re.sub(r"^for \(.*?\) ", "", code)
                with self.subTest(script=path.name, line=number):
                    self.assertLessEqual(code.count(";"), 1, line)
                    self.assertTrue(";" not in code or code.endswith(";") or code.endswith("; }"), line)
        for number, line in enumerate(read(CSS).splitlines(), 1):
            with self.subTest(css=number):
                self.assertLessEqual(line.count("{"), 1, line)

    def test_names_are_spelled_out(self):  # decided: テンプレート (状態の名前は略さない)
        for path in (PATTERNS_JS, DATA, JS):
            with self.subTest(script=path.name):
                short = {name for name in bound_names(script_code(path)) if len(name) < 2} - {"$"}
                self.assertEqual(sorted(short), [])
        css = read(CSS)
        for state in STATE_NAMES:
            with self.subTest(state=state):
                self.assertIn(f".s-{state} {{", css)
        self.assertNotRegex(css, r"\b[sc]-(?:wait|done)\b|--(?:wait|done)\b")
        names = [function for function, _, _ in function_spans(page_code())]
        self.assertEqual(sorted(name for name in set(names) if names.count(name) > 1), [], "one function a name")

    def test_patterns_copy_secret_patterns(self):  # AC-19: inbox-patterns.js の形は secret-patterns.txt と名前と式が同じ
        table = re.search(r"const SHAPES = \[\n(.*?)\n  \];", script_code(PATTERNS_JS), re.S).group(1)
        entries = re.findall(r"\['([a-z0-9-]+)', ((?:String\.raw`[^`]*`(?:\s*\+\s*)?)+)\],", table)
        copied = [(name, "".join(re.findall(r"String\.raw`([^`]*)`", pieces))) for name, pieces in entries]
        self.assertEqual(copied, pattern_lines(), "the same names and expressions, in the same order")
        for name, source in pattern_lines():
            with self.subTest(name=name):  # String.raw keeps the expression as written only without ` and ${
                self.assertNotRegex(source, r"`|\$\{")

    def test_forbidden_functions_and_navigation(self):  # AC-19 (c), checked on comment-free code (e)
        bare = without_strings(page_code())
        for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "createContextualFragment",
                     "DOMParser", "setHTMLUnsafe", "parseHTMLUnsafe"):
            with self.subTest(sink=sink):
                self.assertNotIn(sink, bare)
        banned = {
            "eval": r"\beval\s*\(",
            "Function": r"\bFunction\s*\(",
            "dynamic import": r"\bimport\s*\(",
            "string timer": r"\bset(?:Timeout|Interval)\s*\(\s*(?!\(\s*\)\s*=>|function\b)",
            "window.open": r"\bopen\s*\(",
            "location writes": rf"\blocation\b(?:\s*\.\s*[\w$]+)?\s*(?:{ASSIGN}|\[)",
            "location methods": r"\blocation\s*\.\s*(?:assign|replace|reload)\s*\(",
            "navigation API": r"\bnavigation\s*\.",
            "style URLs": r"\.style\s*\.\s*(?:cssText|background)|setProperty\s*\(|url\(",
            "attribute nodes": r"\b(?:setAttributeNode(?:NS)?|createAttribute(?:NS)?|toggleAttribute)\s*\("
                               r"|\.\s*attributes\b",
        }
        for name, pattern in banned.items():
            with self.subTest(banned=name):
                self.assertNotRegex(bare, pattern)
        self.assertIn("textContent", bare)
        self.assertIn("createTextNode", bare)
        for name in ("window", "document", "location", "history", "localStorage", "setTimeout", "addEventListener"):
            with self.subTest(not_shadowed=name):  # a page name over a global would send the calls elsewhere
                self.assertNotIn(name, bound_names(page_code()))

    def test_checks_use_their_results(self):  # AC-19 (b): a check returns the value it checked, or null
        code = page_code()
        qid = "d-20261209-093000-k3x9"
        for name, good, bad in (
            ("safeUrl", ["https://example.com/x", "HTTPS://example.com"],
             ["javascript:alert(1)", "http://example.com", "//x", " https://x", "javascript:x//\nhttps://y",
              "\nhttps://y", "data:text/html,https://x"]),
            ("blobId", ["abc_123-X"], ["../x", "a/b", "a b", "", "%2e", "a?b", "abc\n", "\nabc", "x\nabc"]),
            ("decisionId", [qid], ["x d-1", "d-1/../x", "javascript:x", "d-", "x\nd-1", qid + "\n", "\n" + qid]),
        ):
            body, param = function_body(code, name), function_param(code, name)
            with self.subTest(check=name):
                pattern = regex_literal(body)
                self.assertRegex(flat(body), rf"^returntypeof{param}==='string'&&/.+/i?\.test\({param}\)"
                                             rf"\?{param}:null;$")
                for value in good:
                    self.assertTrue(pattern.search(value), value)
                for value in bad:
                    self.assertFalse(pattern.search(value), value)
        for name, check, prefix in (("blobUrl", "blobId", "'/_blob/'"), ("hashRef", "decisionId", "'#'")):
            with self.subTest(builder=name):
                param = function_param(code, name)
                self.assertRegex(flat(function_body(code, name)),
                                 rf"^const(\w+)={check}\({param}\);return\1\?{re.escape(prefix)}\+\1:null;$")

    def test_hash_links_follow_the_id_shape(self):  # AC-19 (b): #<問いの ID> only from the shape of record.md
        record = section(RECORD, "ID と名前の文字")
        wording = "d-<YYYYMMDD>-<HHMMSS>-<英小文字と数字4つ>"
        self.assertIn(f"`{wording}`", record)
        pieces = {"<YYYYMMDD>": "[0-9]{8}", "<HHMMSS>": "[0-9]{6}", "<英小文字と数字4つ>": "[a-z0-9]{4}"}
        shape = re.compile(re.sub("|".join(map(re.escape, pieces)), lambda m: pieces[m.group(0)], wording) + r"\Z")
        example = re.search(r"`(d-\d{8}-\d{6}-[a-z0-9]{4})`", record).group(1)
        samples = {example, example.upper(), "a" + example[1:], example + "\n", "\n" + example, "x\n" + example}
        for i in range(len(example)):
            samples |= {example[:i] + c + example[i + 1:] for c in "0aZ-_/#. \n%"}
            samples |= {example[:i] + example[i + 1:], example[:i] + "0" + example[i:]}
        code = page_code()
        checked = regex_literal(function_body(code, "decisionId"))
        for sample in sorted(samples):
            with self.subTest(sample=sample):
                self.assertEqual(bool(checked.search(sample)), bool(shape.match(sample)))
        self.assertEqual(re.findall(r"'#' \+ \w+", code), ["'#' + id"], "a hash link is made only in hashRef")
        self.assertIn("'#' + id", function_body(code, "hashRef"))
        self.assertIn("constid=decisionId(hash);if(id)openDrawer(id);elsecloseDrawer();",
                      flat(function_body(code, "route")))

    def test_hash_opens_the_detail(self):  # AC-19: an unreadable hash leaves the detail closed; closing drops the hash
        code = script_code(JS)
        self.assertRegex(flat(function_body(code, "route")),
                         r"try\{hash=decodeURIComponent\(location\.hash\.slice\(1\)\);\}catch\(error\)\{hash='';\}")
        self.assertIn("if(/^#d-/.test(location.hash))dropHash();", flat(function_body(code, "closeDrawer")))
        self.assertIn("try{window.history.replaceState(null,'',location.pathname+location.search);}catch",
                      flat(function_body(code, "dropHash")))
        self.assertIn("addEventListener('hashchange', route)", code)
        self.assertIn("event.key === 'Escape'", code)
        self.assertIn("$('#scrim').addEventListener('click', closeDrawer)", code)

    def test_elements_are_made_only_by_el(self):  # AC-19 (c)(d)
        code = page_code()
        bare = without_strings(code)
        made = [enclosing_function(code, m.start()) for m in re.finditer(r"\bcreateElement\w*\s*\(", bare)]
        self.assertEqual(made, ["el"])
        self.assertIn("const node = document.createElement(tag);", function_body(code, "el"))
        listed = re.search(r"const URL_ATTRS = new Set\(\[(.*?)\]\)", code, re.S).group(1)
        url_attrs = set(re.findall(r"'([\w:]+)'", listed))
        self.assertLessEqual(URL_ATTRIBUTES, url_attrs)
        calls = [m for m in re.finditer(r"(?<![\w$.])el\s*\(", bare) if not bare[:m.start()].endswith("function ")]
        self.assertTrue(calls)
        for match in calls:
            arguments = bracket_items(code, match.end() - 1)
            with self.subTest(el=code[match.start():match.start() + 60]):
                tag = re.fullmatch(r"'([a-z0-9]+)'", arguments[0][1])
                self.assertIsNotNone(tag, "the tag is written in the call")
                self.assertNotIn(tag.group(1), UNSAFE_TAGS)
                if len(arguments) < 2 or arguments[1][1] == "null":
                    continue
                self.assertTrue(arguments[1][1].startswith("{"), "the attributes are written in the call")
                for key in object_keys(code, arguments[1][0]):
                    self.assertRegex(key, r"^[\w-]+$", "a plain attribute name")
                    self.assertNotIn(key.lower(), url_attrs)
        body = function_body(code, "el")
        name = re.search(r"for \(const \[(\w+), \w+\] of Object\.entries\(attributes \|\| \{\}\)\)", body).group(1)
        self.assertLess(flat(body).index(f"if(URL_ATTRS.has({name}.toLowerCase()))thrownewTypeError("),
                        flat(body).index(f"setAttribute({name},"), "el() refuses URL attributes before setting any")

    def test_url_properties_take_only_checked_values(self):  # AC-19 (b)(d): links and images only from checked values
        code = page_code()
        bare = without_strings(code)
        url_names = {name.lower() for name in URL_PROPERTIES} | URL_ATTRIBUTES
        checks = {"href": ("safeUrl", "blobUrl", "hashRef"), "src": ("blobUrl",)}

        def line(position: int) -> str:
            return code[code.rfind("\n", 0, position) + 1:code.find("\n", position)].strip()

        written = []
        for match in re.finditer(rf"\.\s*({'|'.join(URL_PROPERTIES)})\b", bare):
            if not re.match(rf"\s*(?:{ASSIGN}|\+\+|--|(?:of|in)\b)", bare[match.end():]):
                continue  # read, not written
            with self.subTest(write=line(match.start())):
                statement = re.match(r"\s*=(?![=>])\s*([A-Za-z_$][\w$]*)\s*;", bare[match.end():])
                self.assertIsNotNone(statement, "only `= <name>;` (no +=, ||=, ??= and no other value)")
                self.assertIn(match.group(1), checks)
                name, function = statement.group(1), enclosing_function(code, match.start())
                body = without_strings(function_body(code, function))
                self.assertEqual(bound_names(body).count(name), 1, "the name is bound once in the function")
                value = re.search(rf"\bconst\s+{re.escape(name)}\s*=\s*([\w$]+)\(", body)
                self.assertIsNotNone(value, "a const that holds a call")
                self.assertIn(value.group(1), checks[match.group(1)])
                self.assertRegex(body[closing(body, value.end() - 1) + 1:], r"^\s*;", "the check is the whole value")
                written.append(match.group(1))
        self.assertEqual(sorted(set(written)), ["href", "src"])
        by_brackets = r"\[\s*['\"`](?:%s)['\"`]\s*\]" % "|".join(URL_PROPERTIES)
        self.assertNotRegex(code, by_brackets, "no URL property by brackets")
        for match in re.finditer(r"(?<=[\w$)\]])\[", bare):
            with self.subTest(computed=line(match.start())):
                after = re.compile(rf"\s*(?:{ASSIGN}|\+\+|--)").match(bare, closing(bare, match.start()) + 1)
                self.assertIsNone(after, "no property is written by a computed name")
        assigned = re.compile(rf"\s*{ASSIGN}|\s+(?:of|in)\b")
        for match in re.finditer(r"[\[{]", bare):
            if assigned.match(bare, closing(bare, match.start()) + 1):
                with self.subTest(destructuring=line(match.start())):
                    self.assertRegex(bare[:match.start()], r"\b(?:const|let|var)\s*$", "destructuring only declares")
        for match in re.finditer(r"\b(?:Object|Reflect)\b", bare):
            call = re.compile(r"(Object|Reflect)\s*\.\s*([\w$]+)\s*\(").match(bare, match.start())
            with self.subTest(call=line(match.start())):
                self.assertIsNotNone(call, "Object and Reflect only called directly (no alias, no brackets)")
                method = f"{call.group(1)}.{call.group(2)}"
                self.assertIn(method, OBJECT_CALLS | set(NAMED_SETTERS))
                arguments = bracket_items(code, call.end() - 1)
                if NAMED_SETTERS.get(method) == "key":
                    key = re.fullmatch(r"'([^'\\]*)'", arguments[1][1])
                    self.assertIsNotNone(key, "the property is named in the call")
                    self.assertNotIn(key.group(1).lower(), url_names)
                for start, text in arguments[1:] if NAMED_SETTERS.get(method) == "sources" else ():
                    self.assertTrue(text.startswith("{"), "the properties are written in the call")
                    for key in object_keys(code, start):
                        self.assertRegex(key, r"^[\w$-]+$", "a plain property name")
                        self.assertNotIn(key.lower(), url_names)
        for match in re.finditer(r"\.\s*setAttribute(NS)?\s*\(", bare):
            name = bracket_items(code, match.end() - 1)[1 if match.group(1) else 0][1]
            with self.subTest(setAttribute=line(match.start())):
                literal = re.fullmatch(r"'([^'\\]*)'", name)
                if literal:
                    self.assertNotIn(literal.group(1).lower(), url_names)
                else:
                    self.assertEqual(enclosing_function(code, match.start()), "el", "a name from a value only in el()")
        self.assertIn("rel: 'noopener noreferrer'", code)

    def test_tables_only_by_own_keys(self):  # AC-19
        code = page_code()
        own = re.search(r"const own = \(table, key\) => (.+);", code)
        self.assertIsNotNone(own)
        self.assertIn("Object.hasOwn(table, key)", own.group(1))
        for name in ("KIND", "VIA", "NOTE_LABEL", "STATE_LABEL", "ROLE"):
            with self.subTest(table=name):
                self.assertNotRegex(code, rf"\b{name}\s*\[")
                self.assertRegex(code, rf"own\({name},")
        for obj, key in re.findall(r"([\w$]+)\[([A-Za-z_$][\w$]*)\]", without_strings(code)):
            with self.subTest(lookup=f"{obj}[{key}]"):
                line = next(line for line in code.splitlines() if f"{obj}[{key}]" in line)
                self.assertIn(f"Object.hasOwn({obj}, {key})", line)

    def test_loading_on_screen(self):  # AC-19, decided: 読み込み (inbox-data.js の振る舞いは PageDataTest)
        view = script_code(JS)
        for name in ("statusText", "headline", "unloadedText", "emptyText"):
            with self.subTest(failure_first=name):  # a failure to read is told before "no questions"
                self.assertIn("data.feedFailed('decisions')", function_body(view, name))
        headline = function_body(view, "headline")
        self.assertLess(headline.index("feedFailed"), headline.index("store.decisions.length"))
        self.assertIn("store.slow", function_body(view, "statusText"), "the notice when the server is slow")
        self.assertIn("store.offline", function_body(view, "statusText"), "the notice when the box cannot be opened")
        self.assertEqual(called_in(view, "data.start"), [None], "started once, after the screen is ready")

    def test_answering_on_screen(self):  # AC-19, AC-20 (gate と送る順番は PageDataTest)
        view = script_code(JS)
        form = function_body(view, "makeForm")
        self.assertIn("button.disabled=sending||Boolean(reason);", flat(function_body(view, "sync")),
                      "the reason not to send stops the button")
        self.assertIn("data.gate()", function_body(view, "sync"))
        self.assertIn("data.gate()", function_body(view, "submit"))
        self.assertIn("data.send(", function_body(view, "submit"))
        self.assertIn("data.answerFrom(", function_body(view, "readAnswer"))
        self.assertIn("data.answerCount(", function_body(view, "submit"), "an earlier answer is confirmed first")
        self.assertIn("ui.syncForm = sync", form)
        self.assertIn("ui.syncForm()", function_body(view, "renderDrawer"), "the reason follows every update")

    @unittest.skipUnless(NODE, "Node が無いので残りの文字数を動かせない")
    def test_room_of_the_note(self):  # spec 写す量の上限: the field does not cut the note; the room left, or over, on input
        view = script_code(JS)
        self.assertNotIn("maxlength", view.lower(), "the limit comes from data.NOTE_MAX only, checked when sent (tooLong)")
        self.assertIn("oninput:showRoom", flat(function_body(view, "makeForm")), "counted on every input")
        self.assertEqual(called_in(view, "showRoom"), ["clear", "makeForm"], "shown at first and after a sent answer")
        body = function_body(view, "showRoom")
        script = ("const [notes, max] = JSON.parse(require('fs').readFileSync(0, 'utf8')); const data = { NOTE_MAX: max };"
                  f"console.log(JSON.stringify(notes.map((value) => {{ const note = {{ value }}, room = {{}};{body}"
                  " return room.textContent; })));")
        wide = "\U0001F600"
        notes = ["", " " + wide * 1999 + "\n", wide * 2000, "a" * 2003]
        done = subprocess.run([NODE, "-e", script], input=json.dumps([notes, 2000]), capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), ["あと 2000 文字", "あと 1 文字", "あと 0 文字", "3 文字超えています（2000 文字まで）"])

    def test_draft_survives_updates(self):  # AC-20: 購読の更新で、選んだ選択肢と書きかけの補足を消さない
        code = script_code(JS)
        bare = without_strings(code)
        self.assertEqual(flat(function_body(code, "emptyDraft")), "return{kind:'',option:null,note:''};")
        self.assertIn("draft: emptyDraft(),", code)
        emptied = [enclosing_function(code, m.start()) for m in re.finditer(rf"\bui\.draft\s*{ASSIGN}", bare)]
        self.assertEqual(emptied, ["clear", "resetDrawer"], "only by a sent answer, another question or closing")
        self.assertEqual(called_in(code, "resetDrawer"), ["openDrawer", "closeDrawer"])
        self.assertTrue(flat(function_body(code, "openDrawer")).startswith("if(ui.selectedId!==id)resetDrawer(id);"))
        self.assertEqual(called_in(code, "clear"), ["submit"])
        submit = flat(function_body(code, "submit"))
        self.assertLess(submit.index("if(problem)return"), submit.index("clear();"), "emptied only when sent")
        kept = {(m.group(1), enclosing_function(code, m.start()))
                for m in re.finditer(rf"\bui\.draft\.(\w+)\s*{ASSIGN}", bare)}
        self.assertEqual(kept, {("option", "optionCard"), ("kind", "changeKind"), ("note", "makeForm")})
        option = flat(function_body(code, "optionCard"))
        for part in ("constchoose=()=>(ui.draft.option=id);", "constchosen=ui.draft.option===id;",
                     "checked:chosen,onchange:choose"):
            with self.subTest(option=part):
                self.assertIn(part, option)
        form = flat(function_body(code, "makeForm"))
        for part in ("note.value=ui.draft.note;", "kindRadio(kind,ui.draft.kind||defaultKind,hasOptions)",
                     "constchangeNote=()=>(ui.draft.note=note.value);", "form.addEventListener('change',changeKind);",
                     "note.addEventListener('input',changeNote);"):
            with self.subTest(form=part):
                self.assertIn(part, form)
        self.assertEqual(flat(function_body(code, "changeKind")), "ui.draft.kind=form.elements.kind.value;sync();")

    def test_answers_shown_by_role(self):  # AC-20, decided: 画面の見せ方 (どの答えが何かは PageDataTest)
        view = script_code(JS)
        table = re.search(r"const ROLE = \{(.*?)\n  \};", view, re.S).group(1)
        roles = dict(re.findall(r"(\w+): \['([^']*)', '\w*'\],", table))
        self.assertEqual(set(roles), {"answer", "adopted", "conflict", "late", "unclaimed", "shape", "secret"},
                         "a label for every role historyOf gives")
        self.assertEqual({role: label for role, label in roles.items() if role != "answer"}, {
            "adopted": "採られた答え", "conflict": "食い違い", "late": "受け取りの後に届いた答え（使われない）",
            "unclaimed": "受け取られずに閉じた（使われない）", "shape": "形の違う答え（使われない）",
            "secret": "認証の値に見える文を含む答え（使われない）",
        })
        self.assertNotRegex(function_body(view, "answerHistory"), r"採られる|先の答え",
                            "no answer is named before it is taken")
        self.assertIn("data.historyOf(decision)", function_body(view, "answerHistory"))
        self.assertIn("own(ROLE, entry.role)", function_body(view, "answerBlock"))
        self.assertIn("data.answerCount(decision)", function_body(view, "cardAnswer"), "答え N 件 from inbox-data.js")
        self.assertIn("data.conflicting(decision)", function_body(view, "cardBadges"), "食い違いあり from inbox-data.js")

    def test_downloads_are_named_by_checked_ids(self):  # AC-20: 画像以外の材料はダウンロードのリンク
        code = script_code(JS)
        self.assertIn("if(item.asset&&item.type!=='image')parts.push('',fileLink(item.asset,item.type,'ダウンロード'));",
                      flat(function_body(code, "evidenceItem")))
        self.assertRegex(flat(function_body(code, "fileLink")),
                         r"^consturl=blobUrl\(asset\);if\(!url\)return.+;constanchor=el\('a',"
                         r"\{class:'dl',download:downloadName\(asset,type\)\},text\);anchor\.href=url;returnanchor;$")
        self.assertEqual(flat(function_body(code, "downloadName")),
                         "constid=blobId(asset);if(!id)returnnull;returntype==='file'?id+'.txt':id;",
                         "the checked ID and a fixed extension, nothing else from the question")
        self.assertIn('".txt"', read(SCAN), "the extension ask uploads a text material with")
        named = [enclosing_function(code, m.start()) for m in re.finditer(r"\bdownload\s*:", without_strings(code))]
        self.assertEqual(named, ["fileLink"])

    def test_look_and_behaviour(self):  # AC-20
        html, view = read(HTML), script_code(JS)
        columns = re.search(r"const COLUMNS = \[(.+?)\];", view, re.S).group(1)
        self.assertEqual(tuple(re.findall(r"\['(\w+)', '([^']+)'", columns)), tuple(zip(STATE_NAMES, STATES)))
        for word in ("状態で並べる", "タスクで並べる", 'id="chips"', 'id="q"', 'role="dialog"'):
            with self.subTest(word=word):
                self.assertIn(word, html)
        self.assertIn("data.groupByTask(", function_body(view, "column"), "a column groups its cards by task")
        self.assertIn("data.shownKeepDays()", function_body(view, "column"), "the closed column shows the days")
        self.assertIn("data.stateCounts()", function_body(view, "renderHead"))
        self.assertEqual(re.search(r"const KIND = (\{.+?\});", view).group(1),
                         "{ pick: '選ぶ', amend: '直して採る', text: '文章で返す', skip: '見送る' }")
        self.assertIn("data.needsOption(kind)", function_body(view, "kindRadio"), "pick and amend need options")
        drawer = flat(function_body(view, "renderDrawer"))
        self.assertIn("constanswerable=data.answerable(state);", drawer)
        self.assertIn("if(!answerable)$('#dw-form').replaceChildren();", drawer, "no form for taken and closed ones")

    def test_page_rules(self):  # AC-20: narrow screens, light and dark, the one remembered setting
        css = norm(read(CSS))
        self.assertRegex(css, r"@media \(max-width: \d+px\) \{ \.board \{[^}]*"
                              r"overflow-x: auto; scroll-snap-type: x mandatory")
        self.assertIn(".col { scroll-snap-align: start; }", css)
        self.assertIn("width: min(600px, 100vw)", css, "the detail fills a narrow screen")
        self.assertIn("color-scheme: light dark", css)
        self.assertIn("light-dark(", css)
        self.assertIn(":root[data-theme=light] { color-scheme: light; }", css)
        self.assertIn(":root[data-theme=dark] { color-scheme: dark; }", css)
        code = page_code()
        self.assertEqual(re.findall(r"localStorage\.(\w+)\('([^']+)'", code),
                         [("setItem", "ip-inbox-view"), ("getItem", "ip-inbox-view")])
        self.assertEqual(len(re.findall(r"try \{\s*(?:const \w+ = )?localStorage", code)), 2, "works without it")


JUDGE_QID = "d-20261209-093000-k3x9"
JUDGE_NOW = "2026-12-10T09:30:00+09:00"
TOKENS = ("ghp_" + A * 4, "ghp_" + D * 4)
# Where str.splitlines ends a line (\r\n is one end); what JavaScript's trim() takes away, and control and format
# characters it keeps (Python's isspace() differs at several of them).
SEPARATORS = ("\n", "\r", "\r\n", *map(chr, (0x0B, 0x0C, 0x1C, 0x1D, 0x1E, 0x85, 0x2028, 0x2029)))
JS_BLANK = tuple(map(chr, (0x09, 0x0A, 0x0B, 0x0C, 0x0D, 0x20, 0xA0, 0x1680, 0x2000, 0x200A, 0x2028, 0x2029, 0x202F, 0x205F,
                           0x3000, 0xFEFF)))
NOT_BLANK = tuple(map(chr, (0x1C, 0x1D, 0x1E, 0x1F, 0x85, 0x180E, 0x200B, 0x2060)))
# record.md 「答えの形の確かめ」 but for the credential shapes: the changes of a pick of A, and whether the answer fits.
ANSWER_SHAPES = {
    "pick": ({}, True),
    "pick with an empty note": ({"note": ""}, True),
    "pick with a note": ({"note": "理由"}, True),
    "pick of an option the question lacks": ({"option": "C"}, False),
    "pick without an option": ({"option": None}, False),
    "pick of a number": ({"option": 1}, False),
    "pick without a note field": ({"note": ...}, False),
    "pick with a number note": ({"note": 3}, False),
    "pick with a note of 2000": ({"note": "長" * 2000}, True),
    "pick with a note of 2000 emoji": ({"note": "\U0001F600" * 2000}, True),
    "pick with a note over 2000": ({"note": "長" * 2001}, False),
    "text over 2000": ({"kind": "text", "option": None, "note": "a" * 2001}, False),
    "amend": ({"kind": "amend", "note": "直す"}, True),
    "amend with a blank note": ({"kind": "amend", "note": " \n\t "}, False),
    "amend without a note": ({"kind": "amend"}, False),
    "amend without an option": ({"kind": "amend", "option": None, "note": "直す"}, False),
    "text": ({"kind": "text", "option": None, "note": "答え"}, True),
    "text with an option": ({"kind": "text", "note": "答え"}, False),
    "text with an empty note": ({"kind": "text", "option": None, "note": ""}, False),
    "skip": ({"kind": "skip", "option": None}, True),
    "skip with a reason": ({"kind": "skip", "option": None, "note": "後で"}, True),
    "skip with an option": ({"kind": "skip"}, False),
    "unknown kind": ({"kind": "choose", "option": None}, False),
    "no kind": ({"kind": ..., "option": None}, False),
    "from the chat": ({"via": "chat"}, True),
    "unknown via": ({"via": "mail"}, False),
    "no via": ({"via": ...}, False),
}


def judge_example(*answers, question: dict | None = None, qid: str = JUDGE_QID, state: str, reasons: list, adopted=None,
                  conflicts=(), invalid=(), write=None, problems=()) -> dict:
    """One example both judges go through: answers are (ref, changes), each a pick of A from the page changed by its
    changes (... leaves a field out; "updatedAt" is the server's time, which the page cannot see; by default the server's
    time and the answerer's ("at") follow the order given). What it must give: the state, why each answer is not used
    (None: used), and, as check takes it, the adopted ref, the conflicts' refs, the invalid list as [ref, by, reason]
    (masked), what is written ("take", "invalid" or None) and where the problems are."""
    return {"id": qid, "question": {"status": "open", "title": "t", "options": [{"id": "A"}, {"id": "B"}], **(question or {})},
            "answers": list(answers), "state": state, "reasons": list(reasons), "adopted": adopted, "conflicts": list(conflicts),
            "invalid": [list(entry) for entry in invalid], "write": write, "problems": list(problems)}


def taken_alone(changes: dict, ref: str = "u_o/a1", **question) -> dict:
    """One answer that fits: check takes it."""
    return judge_example((ref, changes), question=question, state="答えあり", reasons=[None], adopted=ref, write="take")


def left_alone(changes: dict, reason: str = "shape", ref: str = "u_o/a1", shown: tuple | None = None, **question) -> dict:
    """One answer that is not used: check adds it to invalid, shown as (ref, by) with the parts that have a shape masked."""
    shown = shown or (ref, ref.split("/")[0])
    return judge_example((ref, changes), question=question, state="未回答", reasons=[reason], invalid=[(*shown, reason)],
                         write="invalid")


def listed(ref: str, reason: str, by: str | None = None) -> dict:
    """An answer already in the question's invalid."""
    return {"ref": ref, "by": ref.split("/")[0] if by is None else by, "receivedAt": "2026-12-09T13:00:00+09:00", "reason": reason}


def taken_copy(ref: str, **changes) -> dict:
    """A copy in a taken question, as check writes it."""
    return {"ref": ref, "by": ref.split("/")[0], "kind": "pick", "option": "A", "note": None, "via": "page",
            "receivedAt": "2026-12-09T13:00:00+09:00", **changes}


def char_name(text: str) -> str:
    return "+".join(f"U+{ord(char):04X}" for char in text)


def judge_examples() -> dict[str, dict]:
    """The examples of the answers' judgment, in one place: record.py judge is held to them always, the page under Node."""
    token, other = TOKENS
    text = {"kind": "text", "option": None}
    found = {f"shape: {name}": taken_alone(changes) if fits else left_alone(changes) for name, (changes, fits) in ANSWER_SHAPES.items()}
    found["shape: a pick when the question has no options"] = left_alone({}, options=[])
    found.update({f"blank: {char_name(char)}": left_alone({**text, "note": char}) for char in JS_BLANK})
    found.update({f"not blank: {char_name(char)}": taken_alone({**text, "note": char}) for char in NOT_BLANK})
    found.update({f"lines: a shape cut at {char_name(end)}": taken_alone({**text, "note": "https://us" + end + "er:pw@example.com"})
                  for end in SEPARATORS})
    found.update({f"lines: a shape not cut at {char_name(char)}": left_alone({**text, "note": "https://us" + char + "er:pw@example.com"},
                                                                            "secret") for char in map(chr, (0x1F, 0x200B))})
    two = ("u_o/" + token, {}), ("u_o/" + other, {})
    found.update({
        "secret: a note": left_alone({"note": "鍵は " + token}, "secret"),
        "secret: an option": left_alone({"option": token}, "secret"),
        "secret: a shape and a secret": left_alone({"option": "Z", "note": token}, "secret"),
        "secret: the answer's ID": left_alone({}, "secret", ref="u_o/" + token, shown=("u_o/?", "u_o")),
        "secret: the answerer's ID": left_alone({}, "secret", ref=token + "/w1", shown=("?/w1", "?")),
        "secret: across the two IDs": left_alone({}, "secret", ref="bearer abcd1234/efgh5678ijkl", shown=("?", "bearer abcd1234")),
        "secret: two answers masked alike": judge_example(*two, state="未回答", reasons=["secret", "secret"],
                                                          invalid=[("u_o/?", "u_o", "secret")], write="invalid"),
        "listed: the reason stays": judge_example(("u_o/a1", {"note": token}), question={"invalid": [listed("u_o/a1", "shape")]},
                                                  state="未回答", reasons=["shape"], invalid=[("u_o/a1", "u_o", "shape")]),
        "listed: a secret stays": judge_example(("u_o/a1", {**text, "note": "値"}), question={"invalid": [listed("u_o/a1", "secret")]},
                                                state="未回答", reasons=["secret"], invalid=[("u_o/a1", "u_o", "secret")]),
        "listed: another reason reads as shape": judge_example(("u_o/a1", {}), question={"invalid": [listed("u_o/a1", "other")]},
                                                               state="未回答", reasons=["shape"], invalid=[("u_o/a1", "u_o", "other")]),
        "listed: masked alike": judge_example(*two, question={"invalid": [listed("u_o/?", "secret")]}, state="未回答",
                                              reasons=["secret", "secret"], invalid=[("u_o/?", "u_o", "secret")]),
        "listed: one of two": judge_example(("u_o/l1", {}), ("u_me/l2", {}), question={"invalid": [listed("u_o/l1", "secret")]},
                                            state="答えあり", reasons=["secret", None], adopted="u_me/l2",
                                            invalid=[("u_o/l1", "u_o", "secret")], write="take"),
        "listed: kept when its answer is gone": judge_example(("u_o/a1", {"via": "mail"}),
                                                              question={"invalid": [listed("u_x/x1", "shape")]},
                                                              state="未回答", reasons=["shape"],
                                                              invalid=[("u_x/x1", "u_x", "shape"), ("u_o/a1", "u_o", "shape")],
                                                              write="invalid"),
        "masked: the answer's ID": judge_example(("u_o/" + token, {}), ("u_o/c1", {}), question={"invalid": [listed("u_o/?", "shape")]},
                                                 state="答えあり", reasons=["shape", None], adopted="u_o/c1",
                                                 invalid=[("u_o/?", "u_o", "shape")], write="take"),
        "masked: the answerer's ID": judge_example((token + "/w1", {}), ("u_o/w1", {}), question={"invalid": [listed("?/w1", "shape")]},
                                                   state="答えあり", reasons=["shape", None], adopted="u_o/w1",
                                                   invalid=[("?/w1", "?", "shape")], write="take"),
        "masked: the whole ref": judge_example((token + "/a1", {}), ("u_o/a2", {}), question={"invalid": [listed("?", "shape")]},
                                               state="答えあり", reasons=["shape", None], adopted="u_o/a2", invalid=[("?", "?", "shape")],
                                               write="take"),
        "masked: someone else's": judge_example(("u_x/" + token, {}), question={"invalid": [listed("u_o/?", "shape")]}, state="未回答",
                                                reasons=["secret"], invalid=[("u_o/?", "u_o", "shape"), ("u_x/?", "u_x", "secret")],
                                                write="invalid"),
        "masked: a listed ref that shows a value": judge_example(("u_o/a2", {}), question={"invalid": [listed(token + "/a1", "shape")]},
                                                                 state="答えあり", reasons=[None], adopted="u_o/a2",
                                                                 invalid=[("?/a1", "?", "shape")], write="take"),
        "two answers": judge_example(("u_o/w1", {}), ("u_me/w2", {"option": "B", "via": "chat"}), state="答えあり", reasons=[None, None],
                                     adopted="u_o/w1", conflicts=["u_me/w2"], write="take"),
        "time: the server's, not the answerer's": judge_example(
            ("u_x/b1", {"at": "2026-12-09T13:00:01+09:00", "updatedAt": "2026-12-09T04:00:05.000000Z"}),
            ("u_o/a1", {"at": "2026-12-09T13:00:05+09:00", "updatedAt": "2026-12-09T04:00:01.000000Z"}),
            state="答えあり", reasons=[None, None], adopted="u_o/a1", conflicts=["u_x/b1"], write="take"),
        "time: a tie goes by the ref": judge_example(("u_x/b1", {"updatedAt": "2026-12-09T04:00:01.000000Z"}),
                                                     ("u_o/a1", {"updatedAt": "2026-12-09T04:00:01.000000Z"}),
                                                     state="答えあり", reasons=[None, None], adopted="u_o/a1", conflicts=["u_x/b1"],
                                                     write="take"),
        "time: offsets, Z and none": judge_example(("u_o/a1", {"updatedAt": "2026-12-09T04:00:02Z"}),
                                                   ("u_x/b1", {"updatedAt": "2026-12-09T13:00:01+09:00"}),
                                                   ("u_y/c1", {"updatedAt": "2026-12-09T04:00:00.500000"}),
                                                   state="答えあり", reasons=[None, None, None], adopted="u_y/c1",
                                                   conflicts=["u_x/b1", "u_o/a1"], write="take"),
        "IDs: an answer's ID that is no path": taken_alone({}, ref="u.1/a b"),
        "IDs: of 128 characters": taken_alone({}, ref="u" * 128 + "/" + "\U0001F600" * 128),  # counted by code points, as both do
        "IDs: an answerer's ID over 128": left_alone({}, ref="u" * 129 + "/a1"),
        "IDs: an answer's ID over 128": left_alone({}, ref="u_o/" + "\U0001F600" * 129),
        "closed: not taken": judge_example(("u_o/c1", {}), ("u_o/c2", {"via": "mail"}), question={"status": "closed"}, state="閉じた",
                                           reasons=[None, "shape"]),
        "closed: taken before": judge_example(("u_o/k1", {"kind": "skip", "option": None}),
                                              question={"status": "closed", "adopted": taken_copy("u_o/k1", kind="skip", option=None)},
                                              state="閉じた", reasons=[None], adopted="u_o/k1"),
        "taken": judge_example(("u_o/t1", {}), ("u_me/t2", {"option": "B"}), ("u_o/t3", {**text, "note": "値"}), ("u_o/t4", {}),
                               question={"status": "taken", "adopted": taken_copy("u_o/t1"),
                                         "conflicts": [taken_copy("u_me/t2", option="B")], "invalid": [listed("u_o/t3", "secret")]},
                               state="受け取り済み", reasons=[None, None, "secret", None], adopted="u_o/t1", conflicts=["u_me/t2"],
                               invalid=[("u_o/t3", "u_o", "secret")]),
        "problems: a listed reason record.md lacks": judge_example(("u_o/a1", {}), question={"invalid": [listed("u_x/x1", "other")]},
                                                                   state="答えあり", reasons=[None], adopted="u_o/a1",
                                                                   invalid=[("u_x/x1", "u_x", "other")],
                                                                   problems=["$.write.invalid[0].reason"]),
        "problems: a question's ID not of a path": judge_example(("u_o/a1", {}), qid="d-1", state="答えあり", reasons=[None], adopted="u_o/a1",
                                                                 problems=["$.decision.id"]),
    })
    return found


def judged_answer(example: dict, index: int) -> tuple[dict, str]:
    """An answer of an example as written in the DB: its document, and the server's time."""
    ref, changes = example["answers"][index]
    changes = dict(changes)
    updated = changes.pop("updatedAt", f"2026-12-09T04:00:{index:02d}.000000Z")
    data = {"decision": example["id"], "kind": "pick", "option": "A", "note": None, "via": "page",
            "at": f"2026-12-09T13:00:{index:02d}+09:00", **changes}
    return {field: value for field, value in data.items() if value is not ...}, updated


def judge_input(example: dict) -> dict:
    """What check gives record.py judge for an example: the question, the settled read and now."""
    answers = []
    for index, (ref, _) in enumerate(example["answers"]):
        data, updated = judged_answer(example, index)
        answers.append({"ref": ref, "version": index + 1, "updatedAt": updated, "data": data})
    return {"decision": {"id": example["id"], "data": example["question"]}, "answers": answers, "now": JUDGE_NOW}


def run_many(run, inputs: list) -> list:
    """run on each input, a few at a time (each is a process of its own)."""
    with ThreadPoolExecutor(max_workers=8) as pool:
        return list(pool.map(run, inputs))


@unittest.skipUnless(NODE, "Node が無いので inbox-data.js を動かせない")
class PageDataTest(unittest.TestCase):
    """inbox-data.js run under Node, checked by inputs and outputs (decided: テスト): the answer shape, the states and
    counts, filtering, the order of sending, the gate, connecting and retrying. The messages are only checked to be
    there, not for their wording."""

    AT = "2026-12-09T12:00:00+09:00"
    OPEN = {"status": "open", "title": "t", "options": [{"id": "A"}, {"id": "B"}]}

    @classmethod
    def question(cls, **fields) -> dict:
        return {**cls.OPEN, **fields}

    @classmethod
    def answer(cls, decision: str, minute: int = 0, **fields) -> dict:
        """A well-formed pick of A, changed by fields (a field given as ... is left out)."""
        made = {"decision": decision, "kind": "pick", "option": "A", "note": None, "via": "page",
                "at": f"2026-12-09T12:{minute:02d}:00+09:00", **fields}
        return {key: value for key, value in made.items() if value is not ...}

    @staticmethod
    def copy(ref: str, **fields) -> dict:
        return {"ref": ref, "by": ref.split("/")[0], "receivedAt": "2026-12-09T13:00:00+09:00", **fields}

    def test_judging_the_shared_examples(self):  # record.md 答えの形の確かめ, decided: 状態, AC-24 (the examples record.py judge has)
        examples = judge_examples()
        given = [{"id": example["id"], "question": example["question"],
                  "answers": [[ref, judged_answer(example, index)[0]] for index, (ref, _) in enumerate(example["answers"])]}
                 for example in examples.values()]
        found = run_page_data("""
          await data.start(() => null);
          deliverDoc('meta/settings', undefined);
          const results = [];
          for (const example of input) {
            deliver('decisions', [[example.id, example.question]]);
            const byAnswerer = new Map();
            for (const [ref, fields] of example.answers) {
              const cut = ref.indexOf('/');
              if (!byAnswerer.has(ref.slice(0, cut))) byAnswerer.set(ref.slice(0, cut), []);
              byAnswerer.get(ref.slice(0, cut)).push([ref.slice(cut + 1), fields]);
            }
            deliver('answers', [...byAnswerer.keys()].map((uid) => [uid, { role: 'answerer' }]));
            for (const [uid, items] of byAnswerer) deliver('answers/' + uid + '/items', items);
            const decision = data.findDecision(example.id);
            const history = data.historyOf(decision).map((entry) => [entry.role, entry.by, entry.at]);
            results.push([data.stateOf(decision), data.answerCount(decision), data.conflicting(decision), history]);
          }
          return results;
        """, given)
        states = dict(zip(STATE_NAMES, STATES))
        self.assertEqual(len(found), len(examples))
        for (name, example), (state, count, conflicting, history) in zip(examples.items(), found):
            question = example["question"]
            with self.subTest(example=name):
                self.assertEqual(states[state], example["state"])
                if question["status"] == "open" or not question.get("adopted"):  # each answer with its reason as its role
                    roles = {(by, at): role for role, by, at in history}
                    self.assertEqual(len(roles), len(example["answers"]))
                    shown = [roles[(ref.split("/", 1)[0], judged_answer(example, index)[0]["at"])]
                             for index, (ref, _) in enumerate(example["answers"])]
                    self.assertEqual([None if role in ("answer", "unclaimed") else role for role in shown], example["reasons"])
                    used = example["reasons"].count(None)  # the page counts the answers that fit; it marks conflicts while open
                    self.assertEqual((count, conflicting), (used, question["status"] == "open" and used > 1))
                else:  # after taking, the copies the question holds, in the order check wrote them
                    invalid = ["secret" if copy["reason"] == "secret" else "shape" for copy in question.get("invalid", [])]
                    copies = ["adopted", *["conflict"] * len(question.get("conflicts", [])), *invalid]
                    self.assertEqual([role for role, _, _ in history][:len(copies)], copies)

    def test_states_and_history(self):  # decided: 状態, 画面の見せ方; AC-20
        answer, copy = self.answer, self.copy
        decisions = {
            "malformed": self.question(),
            "listed-secret": self.question(invalid=[copy("u_o/s1", reason="secret")]),
            "listed-unknown": self.question(invalid=[copy("u_o/u1", reason="other")]),
            "one": self.question(),
            "two": self.question(),
            "two-one-listed": self.question(invalid=[copy("u_o/l1", reason="secret")]),
            "taken": self.question(status="taken", adopted=copy("u_o/t1", kind="pick", option="A", note=None,
                                                                via="page"),
                                   conflicts=[copy("u_me/t2", kind="pick", option="B", note=None, via="chat")],
                                   invalid=[copy("u_o/t3", reason="secret")]),
            "closed-unclaimed": self.question(status="closed", closedAt="2026-12-09T15:00:00+09:00"),
            "closed-taken": self.question(status="closed", adopted=copy("u_o/k1", kind="skip", option=None, note=None,
                                                                         via="page")),
        }
        items = {
            "u_o": {"m1": answer("malformed", option="Z"), "s1": answer("listed-secret", kind="text", option=None,
                                                                         note="値"),
                    "u1": answer("listed-unknown"), "o1": answer("one"), "w1": answer("two", 1),
                    "l1": answer("two-one-listed", 1), "t1": answer("taken", 1),
                    "t3": answer("taken", 3, kind="text", option=None, note="値"), "t4": answer("taken", 4),
                    "c1": answer("closed-unclaimed", 1), "c2": answer("closed-unclaimed", 2, via="mail"),
                    "k1": answer("closed-taken", kind="skip", option=None)},
            "u_me": {"w2": answer("two", 2), "l2": answer("two-one-listed", 2), "t2": answer("taken", 2, option="B")},
        }
        found = run_page_data("""
          await fill(input.decisions, input.items);
          const of = (id) => data.findDecision(id);
          const roles = (id) => data.historyOf(of(id)).map((entry) => entry.role);
          const judged = (id) => [data.stateOf(of(id)), data.answerCount(of(id)), data.conflicting(of(id)), roles(id)];
          const states = ['waiting', 'answered', 'taken', 'closed'];
          return {
            judged: Object.fromEntries(Object.keys(input.decisions).map((id) => [id, judged(id)])),
            taken: data.historyOf(of('taken')),
            answerable: states.map(data.answerable),
          };
        """, {"decisions": decisions, "items": items})
        self.assertEqual(found["judged"], {
            "malformed": ["waiting", 0, False, ["shape"]],
            "listed-secret": ["waiting", 0, False, ["secret"]],
            "listed-unknown": ["waiting", 0, False, ["shape"]],
            "one": ["answered", 1, False, ["answer"]],
            "two": ["answered", 2, True, ["answer", "answer"]],
            "two-one-listed": ["answered", 1, False, ["secret", "answer"]],
            "taken": ["taken", 3, False, ["adopted", "conflict", "secret", "late"]],
            "closed-unclaimed": ["closed", 1, False, ["unclaimed", "shape"]],
            "closed-taken": ["closed", 1, False, ["adopted"]],
        })
        adopted, conflict, invalid, late = found["taken"]
        self.assertEqual((adopted["by"], adopted["option"], adopted["received"]), ("u_o", "A", True))
        self.assertEqual((conflict["by"], conflict["option"], conflict["via"]), ("u_me", "B", "chat"))
        self.assertEqual(invalid, {"role": "secret", "by": "u_o", "at": "2026-12-09T13:00:00+09:00", "received": True,
                                   "kind": "text", "option": None, "note": "値", "via": "page"},
                         "the content of an invalid copy comes from the answer")
        self.assertEqual((late["at"], late["received"]), ("2026-12-09T12:04:00+09:00", False))
        self.assertEqual(found["answerable"], [True, True, False, False])

    def test_counts_and_tasks(self):  # decided: 画面の見せ方 (状態の数・タスクで並べる)
        def task(key: str) -> dict:
            return {"key": key, "title": "タスク " + key}

        def at(hour: int) -> str:
            return f"2026-12-09T{hour:02d}:00:00+09:00"

        decisions = {
            "w1": self.question(task=task("PROJ-1"), asker="auto/develop", createdAt=at(9)),
            "a1": self.question(task=task("PROJ-1"), asker="dev:build", createdAt=at(10)),
            "t1": self.question(task=task("PROJ-2"), asker="auto/develop", createdAt=at(12), status="taken",
                                adopted=self.copy("u_o/x3")),
            "c1": self.question(task=task("PROJ-2"), createdAt=at(7), status="closed", closedAt=at(14)),
            "c2": self.question(task=task("PROJ-3"), createdAt=at(6), status="closed", closedAt=at(15)),
            "n1": self.question(asker="", createdAt=at(11)),
        }
        items = {"x1": self.answer("w1", option="Z"), "x2": self.answer("a1"), "x3": self.answer("t1"),
                 "x4": self.answer("c1")}
        found = run_page_data("""
          await fill(input.decisions, { u_o: input.items });
          const ids = (decisions) => decisions.map((decision) => decision.id);
          const summary = (group) => [group.key, group.answered, group.waiting, ids(group.decisions)];
          return {
            counts: [...data.stateCounts()],
            askers: data.askers(),
            tasks: data.taskSummaries(data.store.decisions).map(summary),
            columns: input.states.map((state) => ids(data.inState(data.store.decisions, state))),
          };
        """, {"decisions": decisions, "items": items, "states": list(STATE_NAMES)})
        self.assertEqual(found["counts"], [["waiting", 2], ["answered", 1], ["taken", 1], ["closed", 2]])
        self.assertEqual(found["askers"], ["auto/develop", "dev:build"])
        self.assertEqual(found["tasks"], [["", 0, 1, ["n1"]], ["PROJ-1", 1, 1, ["w1", "a1"]],
                                          ["PROJ-2", 1, 0, ["c1", "t1"]], ["PROJ-3", 0, 0, ["c2"]]],
                         "tasks with a waiting question first (PROJ-2 is newer), then the newest; 答えあり counts "
                         "usable answers and taken answers")
        self.assertEqual(found["columns"], [["w1", "n1"], ["a1"], ["t1"], ["c2", "c1"]])

    def test_filter_and_search(self):  # decided: 画面の見せ方 (呼ぶ側の絞り込み・探す)
        decisions = {
            "f1": self.question(title="CSV の重複を上書きするか", task={"key": "PROJ-31", "title": "取り込み"},
                                asker="auto/develop"),
            "f2": self.question(title="ログアウト", task={"key": "PROJ-20", "title": "書きかけ"}, asker="dev:build"),
            "f3": self.question(title="Export", asker="auto/develop"),
        }
        cases = [("", "", ["f1", "f2", "f3"]), ("auto/develop", "", ["f1", "f3"]), ("", "  csv ", ["f1"]),
                 ("", "proj-20", ["f2"]), ("", "取り込み", ["f1"]), ("", "DEV:BUILD", ["f2"]), ("", "export", ["f3"]),
                 ("dev:build", "csv", []), ("nobody", "", [])]
        found = run_page_data("""
          await fill(input.decisions);
          const ids = (decisions) => decisions.map((decision) => decision.id);
          return input.cases.map(([asker, query]) => ids(data.filterDecisions(asker, query)));
        """, {"decisions": decisions, "cases": [case[:2] for case in cases]})
        for (asker, query, expected), got in zip(cases, found):
            with self.subTest(asker=asker, query=query):
                self.assertEqual(got, expected)

    def test_sending_order(self):  # AC-20, decided: 読み込み (送る直前に読み直す)・答える欄
        found = run_page_data("""
          await fill({ d1: input.question }, { u_o: {} });
          const answer = data.answerFrom('d1', 'pick', 'A', '');
          const reports = [];
          async function attempt(prepare) {
            prepare();
            log.length = 0;
            const problem = await data.send(answer, (text) => reports.push(text));
            return [Boolean(problem), log.map(([operation, path]) => operation + ' ' + path)];
          }
          const open = () => (fake.docs['decisions/d1'] = { status: 'open' });
          const first = await attempt(open);
          const marked = log[1][2];
          const steps = [first, await attempt(() => {
            deliver('answers', [['u_o', {}], ['u_me', {}]]);
            deliver('answers/u_me/items', []);
          })];
          steps.push(await attempt(() => (fake.getFromCache = true)));
          steps.push(await attempt(() => {
            fake.getFromCache = false;
            delete fake.docs['decisions/d1'];
          }));
          steps.push(await attempt(() => (fake.docs['decisions/d1'] = { status: 'taken' })));
          steps.push(await attempt(() => (fake.docs['decisions/d1'] = { status: 'closed' })));
          steps.push(await attempt(() => {
            open();
            fake.writeError = 'invalid_argument';
          }));
          return { steps, marked, reported: reports.length > 0 };
        """, {"question": self.question()})
        get, add = "get decisions/d1", "add answers/u_me/items"
        self.assertEqual(found["steps"], [
            [False, [get, "set answers/u_me", add]],  # the marker is set before the first answer is added
            [False, [get, add]],  # an answerer already has the marker
            [True, [get]],  # only the cache could be read again: nothing is sent
            [True, [get]],  # the question is gone
            [True, [get]],  # taken
            [True, [get]],  # closed
            [True, [get, add]],  # the server refused the write
        ])
        self.assertEqual(found["marked"], {"role": "answerer"})
        self.assertTrue(found["reported"])

    def test_gate(self):  # AC-19, decided: 読み込み (届くまでと、購読が失敗している間は送らない)
        found = run_page_data("""
          const closed = [];
          const answer = { decision: 'd1', kind: 'skip', option: null, note: null, via: 'page', at: '' };
          async function look() {
            log.length = 0;
            const problem = await data.send(answer, () => null);
            closed.push([Boolean(data.gate()), Boolean(problem), log.length]);
          }
          fake.docs['decisions/d1'] = { status: 'open' };
          await look();
          await data.start(() => null);
          await look();
          deliver('decisions', [['d1', fake.docs['decisions/d1']]]);
          await look();
          deliver('answers', [['u_o', {}]]);
          await look();
          deliver('answers/u_o/items', []);
          deliver('decisions', [['d1', fake.docs['decisions/d1']]], true);
          await look();
          deliver('decisions', [['d1', fake.docs['decisions/d1']]]);
          await look();
          const retry = added(() => fail('answers/u_o/items', 'unavailable'));
          await look();
          const named = data.gate().includes('unavailable');
          for (const timer of retry) timer.run();
          await look();
          deliver('answers/u_o/items', []);
          await look();
          return [closed, named];
        """)
        closed, named = found
        self.assertTrue(named, "the reason names the failure")
        self.assertEqual(closed, [
            [True, True, 0],  # not started
            [True, True, 0],  # nothing has come
            [True, True, 0],  # the answerers have not come
            [True, True, 0],  # the answers of u_o have not come
            [True, True, 0],  # the questions came only from the cache
            [False, False, 3],  # everything came from the server: read again, marked, then added
            [True, True, 0],  # a subscription failed
            [True, True, 0],  # subscribed again, nothing has come yet
            [False, False, 3],
        ])
        without_me = run_page_data("""
          user.id = async () => {
            throw new Error('signed out');
          };
          await fill({ d1: { status: 'open' } });
          return [Boolean(data.gate()), data.store.me, listeners.map((listener) => listener.path)];
        """)
        self.assertEqual(without_me, [True, None, ["decisions", "answers", "meta/settings"]])

    def test_retry_intervals(self):  # AC-19, decided: 読み込み (5 秒から倍にして 5 分まで)
        found = run_page_data("""
          await data.start(() => null);
          const delays = [];
          for (let round = 0; round < 8; round += 1) {
            const retry = added(() => fail('decisions', 'unavailable'));
            delays.push(retry.map((timer) => timer.ms));
            for (const timer of retry) timer.run();
          }
          const retrying = [data.feed('decisions'), live('decisions').length, listeners.length];
          const old = listeners.filter((listener) => listener.path === 'decisions')[0];
          old.next({ docs: [], metadata: { fromCache: false } });
          const ignored = [data.feed('decisions'), added(() => old.error({ code: 'unavailable' })).length];
          deliver('decisions', []);
          const fresh = data.feed('decisions');
          const reset = added(() => fail('decisions', 'unavailable')).map((timer) => timer.ms);
          return { delays, retrying, ignored, fresh, reset };
        """)
        self.assertEqual(found["delays"], [[5000], [10000], [20000], [40000], [80000], [160000], [300000], [300000]])
        self.assertEqual(found["retrying"], ["fail:unavailable", 1, 11], "each failed listener is taken off")
        self.assertEqual(found["ignored"], ["fail:unavailable", 0], "news from a taken-off listener is dropped")
        self.assertEqual(found["fresh"], "fresh")
        self.assertEqual(found["reset"], [5000], "data that comes starts the delay over")

    def test_lasting_failures_stay(self):  # decided: 読み込み (やり直しても変わらない理由では付け直さない)
        scenario = """
          await data.start(() => null);
          const retry = added(() => fail('decisions', input));
          return [data.feed('decisions'), retry.map((timer) => timer.ms)];
        """
        for code in ("revoked", "invalid_argument", "not_granted", "capability_disabled", "capability_removed"):
            with self.subTest(code=code):
                self.assertEqual(run_page_data(scenario, code), ["fail:" + code, []])
        for code, feed in (("unavailable", "fail:unavailable"), ("", "fail:unknown")):
            with self.subTest(code=code):
                self.assertEqual(run_page_data(scenario, code), [feed, [5000]])

    def test_every_subscription_retries(self):  # AC-19, decided: 読み込み (同期の例外も含めて)
        found = run_page_data("""
          await data.start(() => null);
          deliver('answers', [['u_o', {}], ['u_x', {}]]);
          deliver('answers', [['u_o', {}], ['u_x', {}]]);
          const paths = listeners.map((listener) => listener.path);
          const names = ['decisions', 'answers', 'items:u_o', 'settings'];
          const sources = ['decisions', 'answers', 'answers/u_o/items', 'meta/settings'];
          const retried = sources.map((path) => added(() => fail(path, 'unavailable')).map((timer) => timer.ms));
          return { paths, retried, feeds: names.map(data.feed) };
        """)
        self.assertEqual(found["paths"], ["decisions", "answers", "meta/settings", "answers/u_o/items",
                                          "answers/u_x/items"], "once for each query")
        self.assertEqual(found["retried"], [[5000]] * 4)
        self.assertEqual(found["feeds"], ["fail:unavailable"] * 4)
        thrown = run_page_data("""
          fake.throwOn = ['decisions'];
          const first = added(() => data.start(() => null));
          await settled();
          const firstRetry = timers.filter((timer) => timer.ms !== 10000).map((timer) => timer.ms);
          const second = added(() => timers.find((timer) => timer.ms === 5000).run()).map((timer) => timer.ms);
          fake.throwOn = [];
          timers.find((timer) => timer.ms === 10000 && timer !== first[0]).run();
          deliver('decisions', []);
          return [firstRetry, second, data.feed('decisions')];
        """)
        self.assertEqual(thrown, [[5000], [10000], "fresh"], "a throw from onSnapshot is a failure too")

    def test_connecting(self):  # AC-19, decided: 読み込み (db が null の案内・10 秒の知らせ)
        offline = """
          globalThis.claude = input === 'none' ? undefined : {
            use: async (name) => {
              if (name !== 'db') return user;
              if (input === 'throws') throw new Error('no db');
              return null;
            },
          };
          await data.start(() => null);
          return [Boolean(data.store.offline), Boolean(data.gate()), listeners.length];
        """
        for case in ("none", "throws", "null"):
            with self.subTest(db=case):
                self.assertEqual(run_page_data(offline, case), [True, True, 0])
        found = run_page_data("""
          const seen = [];
          await data.start(() => seen.push(data.store.slow));
          const load = timers[0];
          const before = seen.length;
          load.run();
          const slow = data.store.slow;
          const told = seen.length > before;
          deliver('decisions', [], true);
          const fromCache = data.store.slow;
          deliver('decisions', []);
          return { ms: load.ms, slow, fromCache, after: data.store.slow, told };
        """)
        self.assertEqual(found, {"ms": 10000, "slow": True, "fromCache": True, "after": False, "told": True})
        settled = run_page_data("""
          await data.start(() => null);
          deliver('decisions', []);
          return [timers[0].cleared, data.store.slow, data.store.offline];
        """)
        self.assertEqual(settled, [True, False, ""], "the server came within the time")

    def test_keep_days(self):  # decided: 残す期間 (meta/settings の keepDays、無ければ 90)
        cases = [({"keepDays": 30}, False, 30), ({"keepDays": 0}, False, 0), (None, False, 90), (None, True, None),
                 ({"keepDays": -1}, False, None), ({"keepDays": 1.5}, False, None), ({"keepDays": "30"}, False, None),
                 ({}, False, None)]
        found = run_page_data("""
          await data.start(() => null);
          const shown = input.map(([value, fromCache]) => {
            deliverDoc('meta/settings', value === null ? undefined : value, fromCache);
            return data.shownKeepDays();
          });
          deliverDoc('meta/settings', { keepDays: 30 });
          fail('meta/settings', 'unavailable');
          return [shown, data.shownKeepDays()];
        """, [case[:2] for case in cases])
        for (value, from_cache, expected), got in zip(cases, found[0]):
            with self.subTest(value=value, from_cache=from_cache):
                self.assertEqual(got, expected)
        self.assertIsNone(found[1], "not shown while meta/settings cannot be read")

    def test_answer_from_the_form(self):  # AC-20, decided: 答える欄
        cases = [("pick", None, "", None), ("pick", "A", "", ["A", None]), ("pick", "B", "理由", ["B", "理由"]),
                 ("amend", "A", "", None), ("amend", None, "直す", None), ("amend", "A", "直す", ["A", "直す"]),
                 ("text", None, "", None), ("text", "A", "答え", [None, "答え"]), ("skip", None, "", [None, None]),
                 ("skip", "A", "後で", [None, "後で"])]
        given = [case[:3] for case in cases]
        found = run_page_data("""
          const made = input.cases.map(([kind, option, note], at) => data.answerFrom('d' + at, kind, option, note));
          const usable = made.map((answer, at) => [at, answer]).filter(([, answer]) => typeof answer !== 'string');
          const decisions = Object.fromEntries(usable.map(([number]) => ['d' + number, input.question]));
          await fill(decisions, { u_me: Object.fromEntries(usable.map(([number, answer]) => ['a' + number, answer])) });
          const states = Object.keys(decisions).map((id) => data.stateOf(data.findDecision(id)));
          return { made, states };
        """, {"cases": given, "question": self.question()})
        for number, ((kind, option, note, expected), made) in enumerate(zip(cases, found["made"])):
            with self.subTest(kind=kind, option=option, note=note):
                if expected is None:
                    self.assertIsInstance(made, str)
                    self.assertTrue(made)
                    continue
                self.assertEqual({key: made[key] for key in ("decision", "kind", "option", "note", "via")},
                                 {"decision": f"d{number}", "kind": kind, "option": expected[0], "note": expected[1],
                                  "via": "page"})
                self.assertRegex(made["at"], r"^\d{4}-\d\d-\d\dT")
        self.assertEqual(found["states"], ["answered"] * 6, "what the page writes passes the shape check")

    def test_patterns_load_as_written(self):  # AC-19: inbox-patterns.js の形は secret-patterns.txt と名前と式が同じ
        found = run_page_data("""
          const patterns = window.ipInboxPatterns;
          const compiles = (pattern) => {
            try {
              return Boolean(new RegExp(pattern.source));
            } catch (error) {
              return false;
            }
          };
          const frozen = Object.isFrozen(patterns) && patterns.every((pattern) => Object.isFrozen(pattern));
          return [patterns.map((pattern) => [pattern.name, pattern.source]), frozen, patterns.every(compiles)];
        """)
        self.assertEqual(found, [[list(line) for line in pattern_lines()], True, True])

    def test_secret_shapes_match_scan(self):  # decided: 答えの形の確かめ (ページは送る前に同じ形で確かめる)
        names = pattern_names()
        self.assertEqual(len(SAMPLES), len(names))
        extra = ["Bearer\n" + A * 2, "Bearer\r\n" + A * 2, "x?access_" + "token=abcd\x1cefghij",
                 "x?access_" + "token=abcd\u2028efghij", "x?access_" + "token=abcd\x85efghij",
                 "x?access_" + "token=abcd\x1fefghij", "x?access_" + "token=abcd\ufeffefghij",
                 "password　=　" + A, "éBearer " + A * 2, "ghp_" + A * 4 + "\n" + "sk_live_" + A * 3,
                 "password=" + "\U0001F600" * 4, "password=" + "\U0001F600" * 8, "x?access_" + "token=" + "\U0001F600" * 4]
        for end in (*SEPARATORS, chr(0x1F), chr(0x200B)):  # the lines end where str.splitlines ends them, and only there
            extra += ["password=" + end + "hunter2hunter2", "Bearer" + end + A * 2, "x" + end + "ghp_" + A * 4,
                      "x?access_" + "token=abcd" + end + "efghij"]
        texts = [text for hits, misses in SAMPLES for text in hits + misses] + extra
        with tempfile.TemporaryDirectory() as scratch:
            _, out = run_scan(Path(scratch), {"notes": texts})
        expected = [set() for _ in texts]
        for finding in json.loads(out)["findings"]:
            expected[int(re.fullmatch(r"\$\.notes\[(\d+)\]", finding["where"]).group(1))].add(finding["pattern"])
        found = run_page_data("""
          return input.map((note) => data.answerFrom('d1', 'text', null, note));
        """, texts)
        shown = [set(re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", made)) & set(names) if isinstance(made, str) else set()
                 for made in found]
        for text, page, scan in zip(texts, shown, expected):
            with self.subTest(text=text):
                self.assertEqual(page, scan, "the page names the same shapes as scan.py")
        at = 0
        for name, (hits, misses) in zip(names, SAMPLES):
            for text in hits + misses:
                with self.subTest(name=name, text=text):
                    self.assertEqual(name in shown[at], text in hits)
                    if text in misses:
                        self.assertIsInstance(found[at], dict, "a text no shape catches is sent")
                at += 1

    def test_masked_invalid_refs(self):  # decided: 答えの形の確かめ (invalid の ref は当たった部分が ? に伏せられる)
        # before taking, the masked refs are among the shared examples (judge_examples); here, the history after taking
        tokens = ["ghp_" + A * 4, "ghp_" + D * 4]
        answer, copy = self.answer, self.copy
        decisions = {"taken": self.question(status="taken", adopted=copy("u_o/t1", kind="pick", option="A", note=None, via="page"),
                                            invalid=[copy("u_o/?", reason="secret")])}
        items = {"u_o": {"t1": answer("taken", 1), tokens[1]: answer("taken", 2, kind="text", option=None, note="値"),
                         "t5": answer("taken", 5)}}
        found = run_page_data("""
          await fill(input.decisions, input.items);
          const taken = data.findDecision('taken');
          return [data.stateOf(taken), data.historyOf(taken).map((entry) => entry.role), data.historyOf(taken)[1]];
        """, {"decisions": decisions, "items": items})
        state, roles, invalid = found
        self.assertEqual((state, roles), ("taken", ["adopted", "secret", "late"]), "the masked answer is not shown again as late")
        self.assertEqual((invalid["by"], invalid["kind"], invalid["note"]), ("u_o", "text", "値"))

    def test_unreadable_patterns_stop_sending(self):  # decided: 答えの形の確かめ (確かめられなければ送らない)
        scenario = """
          await fill({ d1: input.question }, { u_o: { a1: input.answer } });
          const made = [data.answerFrom('d1', 'text', null, '答え'), data.answerFrom('d1', 'skip', null, '')];
          return [made.map((answer) => typeof answer), data.stateOf(data.findDecision('d1'))];
        """
        secret = self.answer("d1", kind="text", option=None, note="ghp_" + A * 4)
        broken = [{"name": "broken", "source": "("}, {"name": "github-token", "source": "gh[pousr]_[A-Za-z0-9]{30,}"}]
        for label, patterns, state in (("one broken", broken, "waiting"), ("none", None, "answered")):
            with self.subTest(patterns=label):
                found = run_page_data(scenario, {"patterns": patterns, "question": self.question(), "answer": secret})
                self.assertEqual(found, [["string", "object"], state], "a note is not sent unchecked")

    def test_answerers_no_longer_listed(self):  # code-review: 一覧から外れた人の items の購読を外して忘れる
        found = run_page_data("""
          const good = (id) => ({ decision: 'd1', kind: 'pick', option: 'A', note: null, via: 'page', at: id });
          const answers = { u_o: { a1: good('1') }, u_x: { x1: good('2') }, u_y: { y1: good('3') } };
          await fill({ d1: input }, answers);
          const count = () => data.answerCount(data.findDecision('d1'));
          const before = count();
          const old = live('answers/u_y/items')[0];
          const retry = added(() => fail('answers/u_x/items', 'unavailable'));
          const blocked = Boolean(data.gate());
          deliver('answers', [['u_o', {}]]);
          old.next({ docs: [{ id: 'y1', data: () => good('3') }], metadata: { fromCache: false } });
          const kept = [...data.store.answersByAnswerer.keys()];
          const after = [count(), data.feed('items:u_x'), kept, Boolean(data.gate())];
          const listening = live('answers/u_x/items').length;
          const dropped = [retry.map((timer) => timer.cleared), old.live, listening];
          deliver('answers', [['u_o', {}], ['u_x', {}]]);
          const relisted = [live('answers/u_x/items').length, Boolean(data.gate())];
          deliver('answers/u_x/items', Object.entries(answers.u_x));
          relisted.push(count(), Boolean(data.gate()));
          return { before, blocked, after, dropped, relisted };
        """, self.question())
        self.assertEqual(found, {
            "before": 3, "blocked": True,
            "after": [1, "wait", ["u_o"], False],  # not counted, and their failure no longer stops sending
            "dropped": [[True], False, 0],  # the retry is called off, the listener taken off, its news dropped
            "relisted": [1, True, 2, False],
        })

    def test_names(self):  # decided: 画面の見せ方 (名前は保存せず引き直す)
        decisions = {"t1": self.question(status="taken", adopted=self.copy("u_x/a"), conflicts=[self.copy("u_o/b")],
                                         invalid=[self.copy("u_y/c")])}
        found = run_page_data("""
          fake.profiles = { u_o: { name: '同僚' }, u_x: { name: 'X' }, u_y: 'no name' };
          let changed = 0;
          await data.start(() => (changed += 1));
          deliver('answers', [['u_o', {}], ['u_me', {}]]);
          deliver('decisions', Object.entries(input));
          const before = changed;
          await settled();
          return [fake.profiled.at(-1).slice().sort(), [...data.store.names], changed > before];
        """, decisions)
        self.assertEqual(found, [["u_o", "u_x", "u_y"], [["u_o", "同僚"], ["u_x", "X"]], True],
                         "everyone who answered or was copied but me, told when a name comes")


class ScanTest(unittest.TestCase):
    def test_every_pattern_catches_its_samples(self):  # AC-23 (g)
        positives = [text for good, _ in SAMPLES for text in good]
        negatives = [text for _, bad in SAMPLES for text in bad]
        with tempfile.TemporaryDirectory() as tmp:
            code, out = run_scan(Path(tmp), {"p": positives, "n": negatives})
        result = json.loads(out)
        self.assertEqual(code, 1)
        found: dict[str, set[str]] = {}
        for finding in result["findings"]:
            found.setdefault(finding["where"], set()).add(finding["pattern"])
        names, index = pattern_names(), 0
        for number, (good, bad) in enumerate(SAMPLES):
            for text in good:
                with self.subTest(pattern=names[number], sample=index):
                    self.assertIn(names[number], found.get(f"$.p[{index}]", set()))
                index += 1
        for index, text in enumerate(negatives):
            with self.subTest(negative=index):
                self.assertNotIn(f"$.n[{index}]", found, text)
        for text in positives:
            self.assertNotIn(text, out, "the matched value is never shown")

    def test_values_in_keys_are_hidden(self):  # AC-23: a credential used as a key is found and never shown as the place
        positives = [text for good, _ in SAMPLES for text in good]
        deep: dict = {}
        level = deep
        for _ in range(60):
            level = level.setdefault("x", {})
        level.update({text: index for index, text in enumerate(positives)})
        question = {"flat": {text: index for index, text in enumerate(positives)}, "deep": deep,
                    "decision": {"title": positives[0], "note": "普通の文"}}
        with tempfile.TemporaryDirectory() as tmp:
            code, out = run_scan(Path(tmp), question)
        result = json.loads(out)
        self.assertEqual(code, 1)
        for text in positives:
            self.assertNotIn(text, out, "no part of the output holds the value")
        deep_place = "$.deep" + ".x" * 60 + ".?"
        for place in ("$.flat.?", deep_place):
            with self.subTest(place=place[:20]):
                shapes = {f["pattern"] for f in result["findings"] if f["where"] == place}
                self.assertEqual(shapes, set(pattern_names()), "every shape is found in a key")
        places = {f["where"] for f in result["findings"]}
        self.assertEqual(places, {"$.flat.?", deep_place, "$.decision.title"}, "a plain key that matches nothing keeps its name")

    def test_paths_are_hidden(self):  # AC-23, M13 (b): a material's path that holds a credential shape is shown as ?
        token = "ghp_" + A * 4
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / f"{token}.txt").write_text("ログ\n", encoding="utf-8")
            code, out = run_scan(work, {}, [f"{token}.txt", f"missing-{token}.txt"])
        result = json.loads(out)
        self.assertEqual(code, 1)
        self.assertEqual([(f["path"], f["type"]) for f in result["files"]], [("?", "file")])
        self.assertEqual([r["path"] for r in result["refused"]], ["?"])
        self.assertIn("無い", result["refused"][0]["reason"])
        self.assertNotIn(token, out)

    def test_where_and_line(self):  # AC-23
        token = "ghp_" + A * 4
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "log.txt").write_text("ok\nok\ntoken " + token + "\n", encoding="utf-8")
            code, out = run_scan(work, {"decision": {"background": "line one\nsee " + token}}, ["log.txt"])
        findings = json.loads(out)["findings"]
        self.assertEqual(code, 1)
        self.assertEqual([(f["where"], f["line"], f["pattern"]) for f in findings],
                         [("$.decision.background", 2, "github-token"), ("log.txt", 3, "github-token")])
        self.assertNotIn(token, out)

    def test_long_lines_end_quickly(self):  # AC-23: one line of 200,000 characters is checked within a second
        lines = {"letters and digits": A * 20000, "secret- repeated": "secret-" * 28572, "eyJ repeated": "eyJ" * 66667,
                 "a scheme before a long run": "a" * 31 + "://" + "b" * 200000, "spaces": " " * 200000,
                 "password= repeated": "password=abc" * 16667}
        with tempfile.TemporaryDirectory() as tmp:
            for name, line in lines.items():
                with self.subTest(line=name):
                    self.assertGreaterEqual(len(line), 200000)
                    began = time.monotonic()
                    code, out = run_scan(Path(tmp), {"title": line})
                    self.assertLess(time.monotonic() - began, 1.0)
                    self.assertIn(code, (0, 1), out)

    def test_clean_input(self):  # AC-23
        with tempfile.TemporaryDirectory() as tmp:
            code, out = run_scan(Path(tmp), {"decision": {"title": "並び順を変えてよいか"}})
        self.assertEqual((code, json.loads(out)["copies"]), (0, None), "no files, no copies")

    def test_unreadable_input(self):  # AC-23: exit code 2 and the reason as JSON, never a silent failure
        cases = {"not JSON": "{not json", "not UTF-8": b"\xff\xfe{}", "nested too deep": "[" * 100000 + "]" * 100000,
                 "a number too long": "1" * 5000}
        with tempfile.TemporaryDirectory() as tmp:
            for name, raw in cases.items():
                with self.subTest(input=name):
                    code, out = run_scan(Path(tmp), raw)
                    self.assertEqual(code, 2)
                    self.assertIsInstance(json.loads(out)["error"], str)
            for args in (("--no-such-option",), ("--clean", str(Path(tmp) / "ip-inbox-snap-x"))):  # --clean is copies.py's
                with self.subTest(args=args[0]):
                    code, out = run_scan(Path(tmp), "{}", args=args)
                    self.assertEqual(code, 2)
                    self.assertIsInstance(json.loads(out)["error"], str)

    def test_materials(self):  # AC-23: kinds told by content, size, places under the working directory and not secret
        heads = {"a.png": png_holding(b"0" * 16), "b.jpeg": b"\xff\xd8\xff\xe0" + b"0" * 16, "c.gif": b"GIF89a" + b"0" * 16,
                 "d.webp": b"RIFF\x10\x00\x00\x00WEBPVP8 " + b"0" * 8, "png-named.txt": png_holding(b"0" * 8),
                 "page.html": "<p>テキスト</p>\n".encode("utf-8"), "work/config": b"x\n",
                 "serviceaccount.yaml": b"kind: ServiceAccount\n"}  # a manifest, not the JSON of a key
        # Places that keep secrets, written from the spec (「材料にできるもの」) rather than from scan.py's constants.
        secrets = [".ssh/id_rsa", ".aws/config", ".gnupg/x", ".kube/config", ".docker/config.json", ".azure/x", ".config/gh/hosts.yml",
                   ".config/gcloud/x", ".env", ".env.local", ".netrc", ".npmrc", ".pypirc", ".pgpass", "config/credentials.json",
                   "id_dsa", "id_ecdsa", "id_ed25519.pub", "keys/server.pem", "x.key", "x.p12", "x.pfx", ".SSH/id_rsa", ".SSH/notes.txt",
                   ".Env", "Credentials.json", "dirlink/id_rsa", "dirlink/known_hosts", ".git/config", ".dockercfg", ".vault-token",
                   ".htpasswd", ".s3cfg", "aws_credentials", "my-kubeconfig.yaml", "terraform.tfstate", "terraform.tfstate.backup",
                   "prod.tfstate", "secret.txt", "app-secrets.yaml", "Secrets/notes.txt", "MY_SECRET", "service-account.json",
                   "gcp-ServiceAccount-key.json", "keys/service_account.JSON", "AuthKey_ABC.p8", "release.jks", "debug.KEYSTORE"]
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            work = base / "repo"
            for name in secrets:
                (work / name).parent.mkdir(parents=True, exist_ok=True)
                if name.startswith("dirlink/"):
                    continue
                (work / name).write_text("x\n", encoding="utf-8")
            (work / "work").mkdir()
            (work / ".ssh" / "known_hosts").write_text("x\n", encoding="utf-8")
            (work / "dirlink").rmdir()
            (work / "dirlink").symlink_to(work / ".ssh")  # a link to a directory that keeps secrets
            for name, data in heads.items():
                (work / name).write_bytes(data)
            (work / "binary.bin").write_bytes(b"\x00\x01\x02")
            (work / "latin1.txt").write_bytes("café".encode("latin-1"))
            with (work / "big.txt").open("wb") as big:
                big.truncate(32 * 1024 * 1024 + 1)  # refused before it is read
            (base / "outside.txt").write_text("x\n", encoding="utf-8")
            (work / "out-link.txt").symlink_to(base / "outside.txt")
            (work / "env-link.txt").symlink_to(work / ".env")
            accepted = {"a.png": ("image", ".png"), "b.jpeg": ("image", ".jpg"), "c.gif": ("image", ".gif"), "d.webp": ("image", ".webp"),
                        "png-named.txt": ("image", ".png"), "page.html": ("file", ".txt"), "work/config": ("file", ".txt"),
                        "serviceaccount.yaml": ("file", ".txt")}
            refused = [*secrets, "binary.bin", "latin1.txt", "big.txt", "../outside.txt", str(base / "outside.txt"), "out-link.txt",
                       "env-link.txt", "missing.txt", "work", "work/../.env"]
            code, out = run_scan(work, {}, [*accepted, *refused], home=base / "home")
        result = json.loads(out)
        self.assertEqual(code, 1)
        self.assertEqual({f["path"]: (f["type"], f["ext"]) for f in result["files"]}, accepted)
        self.assertEqual([r["path"] for r in result["refused"]], refused)
        reasons = {r["path"]: r["reason"] for r in result["refused"]}
        self.assertIn("32 MiB", reasons["big.txt"])
        for name in secrets:
            with self.subTest(secret=name):
                self.assertIn("秘密", reasons[name])
        self.assertEqual(result["findings"], [])
        self.assertEqual((result["copies"], {f["copy"] for f in result["files"]}), (None, {None}), "a refusal: no copies")

    def test_secret_names_on_links(self):  # AC-23, M13 (a): a secret place's name counts before the link is followed
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "work"
            (work / "awsconf").mkdir(parents=True)
            (work / "awsconf" / "config").write_text("[default]\nregion = x\n", encoding="utf-8")
            (work / "config").mkdir()
            (work / "config" / "dev.env").write_text("DEBUG=1\n", encoding="utf-8")
            (work / ".aws").symlink_to(work / "awsconf")
            (work / ".env").symlink_to(work / "config" / "dev.env")
            code, out = run_scan(work, {}, [".aws/config", ".env", "awsconf/config", "config/dev.env"], home=Path(tmp) / "home")
        result = json.loads(out)
        self.assertEqual(code, 1)
        self.assertEqual([r["path"] for r in result["refused"]], [".aws/config", ".env"])
        for refusal in result["refused"]:
            with self.subTest(refused=refusal["path"]):
                self.assertIn("秘密", refusal["reason"])
        self.assertEqual([f["path"] for f in result["files"]], ["awsconf/config", "config/dev.env"], "the targets are normal places")

    def test_working_directory_in_or_above_secrets(self):  # AC-23: the whole path counts, and home or above refuses all
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            home = base / "home"
            for name in (".config/gh/hosts.yml", "notes.txt", "work/notes.txt", "keys/.ssh/work/notes.txt"):
                (home / name).parent.mkdir(parents=True, exist_ok=True)
                (home / name).write_text("x\n", encoding="utf-8")
            cases = [(home / ".config", "gh/hosts.yml", "秘密"), (home / "keys" / ".ssh" / "work", "notes.txt", "秘密"),
                     (home, "notes.txt", "ホーム"), (base, "home/notes.txt", "ホーム")]
            for cwd, given, reason in cases:
                with self.subTest(cwd=relative_to(cwd, base), file=given):
                    code, out = run_scan(cwd, {}, [given], home=home)
                    result = json.loads(out)
                    self.assertEqual(code, 1)
                    self.assertEqual([r["path"] for r in result["refused"]], [given])
                    self.assertIn(reason, result["refused"][0]["reason"])
                    self.assertFalse((cwd / ".ip-inbox-copies").exists(), "refused: no copy place is made")
            self.assertEqual(run_scan(home / "work", {}, ["notes.txt"], home=home)[0], 0, "below home and not secret: fine")

    def test_text_behind_an_image_head(self):  # AC-23, R1: an image is read one byte to one character and matched too
        token = "ghp_" + A * 4
        images = {"x.gif": b"GIF89a\n" + token.encode(), "x.png": png_holding(b"\xff\x85" + token.encode() + b"\n\x00"),
                  "x.jpg": b"\xff\xd8\xff\xe0 password = hunter2hunter2", "plain.gif": b"GIF89a" + bytes(range(256))}
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            for name, data in images.items():
                (work / name).write_bytes(data)
            code, out = run_scan(work, {}, list(images))
            self.assertFalse((work / ".ip-inbox-copies").exists())
        result = json.loads(out)
        self.assertEqual(code, 1)
        self.assertEqual([(f["where"], f["line"], f["pattern"]) for f in result["findings"]],
                         [("x.gif", 2, "github-token"), ("x.png", 4, "github-token"), ("x.jpg", 1, "password")])
        self.assertEqual({f["path"]: f["type"] for f in result["files"]}, dict.fromkeys(images, "image"))
        self.assertEqual(result["copies"], None)
        self.assertNotIn(token, out)

    def test_compressed_png_texts(self):  # AC-23, spec 材料にできるもの: a PNG's zTXt and iTXt are inflated and matched
        token, past = "ghp_" + A * 4, b"x" * (4 * 1024 * 1024 + 1)
        images = {"itxt.png": png_text(("メモ " + token).encode()), "ztxt.png": png_text(b"password = hunter2hunter2", b"zTXt"),
                  "plain.png": png((b"IHDR", bytes(13)), (b"zTXt", b"Comment\x00\x00" + zlib.compress(b"ok")),
                                   (b"iTXt", b"Comment\x00\x00\x00\x00\x00plain"), (b"IEND", b"")),
                  "not-zlib.png": png((b"zTXt", b"Comment\x00\x00not zlib")),
                  "cut.png": png((b"zTXt", b"Comment\x00\x00" + zlib.compress(b"text")[:-3])),
                  "another-method.png": png((b"zTXt", b"Comment\x00\x01" + zlib.compress(b"text"))),
                  "a-flag-of-2.png": png((b"iTXt", b"Comment\x00\x02\x00\x00\x00text")),
                  "too-large.png": png_text(past), "too-large-in-all.png": png(*[(b"zTXt", b"C\x00\x00" + zlib.compress(past[:3 << 20]))] * 2),
                  "no-iend.png": png((b"IHDR", bytes(13))), "after-iend.png": png_text(b"ok") + b"x",
                  **png_hiding(("メモ " + token).encode())}  # chunks that do not fill the bytes up to IEND: broken
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            for name, data in images.items():
                (work / name).write_bytes(data)
            code, out = run_scan(work, {}, list(images))
        result = json.loads(out)
        self.assertEqual(code, 1)
        self.assertEqual(sorted((f["where"], f["pattern"]) for f in result["findings"]), [("itxt.png", "github-token"),
                                                                                         ("ztxt.png", "password")])
        self.assertEqual([f["path"] for f in result["files"]], ["itxt.png", "ztxt.png", "plain.png"])
        reasons = {r["path"]: r["reason"] for r in result["refused"]}
        for name in ("not-zlib.png", "cut.png", "another-method.png", "a-flag-of-2.png", "no-iend.png", "after-iend.png",
                     "false-length.png", "behind-a-long-chunk.png"):
            with self.subTest(broken=name):
                self.assertIn("壊れている", reasons.pop(name))
        for name in ("too-large.png", "too-large-in-all.png"):
            with self.subTest(too_large=name):
                self.assertIn("4 MiB", reasons.pop(name))
        self.assertEqual(reasons, {})
        self.assertNotIn(token, out)

    def test_patterns_spell_out_the_case(self):  # spec: 答えの形の確かめ (forms that Python and JavaScript read the same)
        for name, source in pattern_lines():
            with self.subTest(pattern=name):  # no flags, shorthand classes or word boundaries, which the two read differently
                self.assertNotRegex(source, r"\(\?[aiLmsux-]|\(\?P|\(\?#|\(\?>|\\[bBsSdDwWAZzG]|[*+?}]\+")
        compiled = dict((name, re.compile(source)) for name, source in pattern_lines())
        for number, (good, _) in enumerate(SAMPLES):  # the shapes that ignored the case still do, spelled out letter by letter
            name = pattern_names()[number]
            if name not in ("bearer-token", "auth-header", "password", "key-assignment"):
                continue
            for text in good:
                for variant in (text.upper(), text.lower(), text.swapcase()):
                    with self.subTest(pattern=name, text=variant[:24]):
                        self.assertTrue(compiled[name].search(variant))

    @unittest.skipUnless(NODE, "Node が無いので JavaScript の読み方を確かめられない")
    def test_patterns_read_the_same_in_javascript(self):  # spec: 答えの形の確かめ (the page uses the same forms)
        lines = pattern_lines()
        texts = [text for good, bad in SAMPLES for text in good + bad]
        texts += [variant for text in list(texts) for variant in (text.upper(), text.lower(), text.swapcase())]
        texts += ["x?access_" + "token=abcd\x1fefghij", "x?access_" + "token=abcd\ufeffefghij", "トークンbearer " + A * 2,
                  "bearer" + " " * 17 + A * 2, "password =\u3000" + A, "https://user\u3000x:" + "pw" + "@example.com"]
        script = ("const [lines, texts] = JSON.parse(require('fs').readFileSync(0, 'utf8'));"
                  "console.log(JSON.stringify(lines.map(([, source]) => texts.map((text) => new RegExp(source, 'u').test(text)))));")
        done = subprocess.run([NODE, "-e", script], input=json.dumps([lines, texts]), capture_output=True, text=True, timeout=60,
                              check=True)
        javascript = json.loads(done.stdout)
        differ = [(name, text) for (name, source), row in zip(lines, javascript) for text, hit in zip(texts, row)
                  if hit != bool(re.search(source, text))]
        self.assertEqual(differ, [])

    def test_copies(self):  # AC-23, M7, R6: the checked bytes are copied to the working directory's copy place, for the user only
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            work = base / "work"
            work.mkdir()
            data = {"notes.md": "ログ\n".encode("utf-8"), "shot.png": png_holding(b"0" * 8)}
            for name, content in data.items():
                (work / name).write_bytes(content)
            code, out = run_scan(work, {}, list(data))
            result = json.loads(out)
            self.assertEqual(code, 0, out)
            folder, place = Path(result["copies"]), work.resolve() / ".ip-inbox-copies"
            self.assertEqual(folder.parent, place, "directly in .ip-inbox-copies/ under the working directory")
            self.assertTrue(folder.name.startswith(allow_module().copies.PREFIX))
            self.assertEqual((place / ".gitignore").read_text(encoding="utf-8"), "*\n", "git shows none of the copies")
            for path, mode in ((place, 0o700), (folder, 0o700), (place / ".gitignore", 0o600)):
                with self.subTest(mode=path.name):
                    self.assertEqual(stat.S_IMODE(path.lstat().st_mode), mode)
            for item, (name, content) in zip(result["files"], data.items()):
                with self.subTest(copy=name):
                    copy = Path(item["copy"])
                    self.assertEqual(copy.parent, folder)
                    self.assertTrue(copy.name.endswith(item["ext"]))
                    self.assertEqual(stat.S_IMODE(copy.lstat().st_mode), 0o600)
                    self.assertEqual(copy.read_bytes(), content)
            self.assertEqual(sorted(p.name for p in folder.iterdir()), sorted(Path(f["copy"]).name for f in result["files"]))
            (work / "token.txt").write_text("token ghp_" + A * 4 + "\n", encoding="utf-8")
            before = sorted(place.iterdir())
            code, out = run_scan(work, {}, ["notes.md", "token.txt"])
            self.assertEqual((code, json.loads(out)["copies"]), (1, None))
            self.assertEqual(sorted(place.iterdir()), before, "a finding: no copies are made")
            kept = base / "kept"  # a copy place without its .gitignore gets one; a .gitignore already there is left
            (kept / ".ip-inbox-copies").mkdir(parents=True)
            (kept / "notes.md").write_bytes(data["notes.md"])
            self.assertEqual(run_scan(kept, {}, ["notes.md"])[0], 0)
            self.assertEqual((kept / ".ip-inbox-copies" / ".gitignore").read_text(encoding="utf-8"), "*\n")
            (kept / ".ip-inbox-copies" / ".gitignore").write_text("*\n# mine\n", encoding="utf-8")
            self.assertEqual(run_scan(kept, {}, ["notes.md"])[0], 0)
            self.assertEqual((kept / ".ip-inbox-copies" / ".gitignore").read_text(encoding="utf-8"), "*\n# mine\n")
            linked = base / "linked"  # a copy place that is a link is not used: no copy, the reason as JSON
            linked.mkdir()
            (linked / ".ip-inbox-copies").symlink_to(kept / ".ip-inbox-copies")
            (linked / "notes.md").write_bytes(data["notes.md"])
            code, out = run_scan(linked, {}, ["notes.md"])
            self.assertEqual(code, 2, out)
            self.assertIsInstance(json.loads(out)["error"], str)

    def test_clean(self):  # AC-23, M7, R6: copies.py --clean removes one copy directory of the working directory's place
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            work, other = base / "work", base / "other"
            for folder in (work, other):
                folder.mkdir()
                (folder / "notes.txt").write_text("ログ\n", encoding="utf-8")
            folder = json.loads(run_scan(work, {}, ["notes.txt"])[1])["copies"]
            foreign = json.loads(run_scan(other, {}, ["notes.txt"])[1])["copies"]
            self.assertEqual(run_copies(work, "--clean", folder), (0, {"cleaned": folder}))
            self.assertFalse(Path(folder).exists())
            self.assertEqual(run_copies(work, "--clean", folder), (0, {"cleaned": folder}), "already gone: nothing to do")
            place = work.resolve() / ".ip-inbox-copies"
            (place / "kept").mkdir()
            (place / "ip-inbox-snap-file").write_text("x", encoding="utf-8")
            (place / "ip-inbox-snap-link").symlink_to(place / "kept")
            (work / "ip-inbox-snap-beside").mkdir()
            refused = {"a directory not named as a copy": str(place / "kept"), "the copy place": str(place),
                       "the working directory": str(work.resolve()), "a relative name": ".ip-inbox-copies/ip-inbox-snap-x",
                       "a name with ..": f"{place}/kept/../ip-inbox-snap-x", "a name with //": f"{place}//ip-inbox-snap-x",
                       "a file": str(place / "ip-inbox-snap-file"),
                       "a link to a directory": str(place / "ip-inbox-snap-link"),
                       "a copy beside the place": str(work.resolve() / "ip-inbox-snap-beside"),
                       "a copy of another working directory": foreign}
            for name, given in refused.items():
                with self.subTest(refused=name):
                    code, out = run_copies(work, "--clean", given)
                    self.assertEqual(code, 2, out)
                    self.assertIn("写しのディレクトリでない", out["error"], "refused before anything is removed")
            for kept in (work / "notes.txt", place / "kept", place / "ip-inbox-snap-file", work / "ip-inbox-snap-beside", Path(foreign)):
                with self.subTest(kept=kept.name):
                    self.assertTrue(kept.exists())
            for args in ((), ("--clean",), ("--clean", foreign, "--file", "a.txt"), ("--sweep",)):
                with self.subTest(arguments=args):
                    code, out = run_copies(work, *args)
                    self.assertEqual(code, 2)
                    self.assertIsInstance(out["error"], str)

    def test_old_copies_are_removed(self):  # AC-23, M7, R6: scan.py and copies.py remove the place's copies older than an hour
        for script in ("scan.py", "copies.py"):
            with self.subTest(script=script), tempfile.TemporaryDirectory() as tmp:
                work = Path(tmp)
                place = work / ".ip-inbox-copies"
                old = time.time() - 2 * 3600
                for folder in (place, work):
                    for name in ("ip-inbox-snap-old", "ip-inbox-snap-new", "other-old"):
                        (folder / name).mkdir(parents=True)
                        (folder / name / "1.txt").write_text("x", encoding="utf-8")
                        if name.endswith("old"):
                            os.utime(folder / name, (old, old))
                if script == "scan.py":
                    self.assertEqual(run_scan(work, {})[0], 0)
                else:
                    self.assertEqual(run_copies(work, "--clean", str(place.resolve() / "ip-inbox-snap-gone"))[0], 0)
                self.assertEqual(sorted(p.name for p in place.iterdir()), ["ip-inbox-snap-new", "other-old"])
                self.assertEqual(sorted(p.name for p in work.iterdir()),
                                 [".ip-inbox-copies", "ip-inbox-snap-new", "ip-inbox-snap-old", "other-old"], "nothing out of the place")

    def test_links_are_not_swept(self):  # AC-23, M7, R6: the hourly sweep follows no link: a place, or a copy, that is a link
        old = time.time() - 2 * 3600
        for script in ("scan.py", "copies.py"):
            with self.subTest(script=script), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                elsewhere, linked, real = base / "elsewhere", base / "linked", base / "real"
                for name in ("ip-inbox-snap-old", "kept-old"):
                    (elsewhere / name).mkdir(parents=True)
                    (elsewhere / name / "1.txt").write_text("x", encoding="utf-8")
                    os.utime(elsewhere / name, (old, old))
                linked.mkdir()
                (linked / ".ip-inbox-copies").symlink_to(elsewhere)  # the place itself is a link
                place = real / ".ip-inbox-copies"
                place.mkdir(parents=True, mode=0o700)
                (place / "ip-inbox-snap-link").symlink_to(elsewhere / "kept-old")  # a copy directory that is a link
                os.utime(place / "ip-inbox-snap-link", (old, old), follow_symlinks=False)
                os.mkfifo(place / "ip-inbox-snap-fifo")  # nor is a FIFO named as a copy opened or removed
                os.utime(place / "ip-inbox-snap-fifo", (old, old))
                for work in (linked, real):
                    if script == "scan.py":
                        self.assertEqual(run_scan(work, {}, timeout=10)[0], 0)
                    else:
                        gone = str(work.resolve() / ".ip-inbox-copies" / "ip-inbox-snap-gone")
                        self.assertEqual(run_copies(work, "--clean", gone)[0], 2 if work is linked else 0,
                                         "a place that is a link is not used")
                self.assertEqual(sorted(p.name for p in elsewhere.iterdir()), ["ip-inbox-snap-old", "kept-old"])
                for name in ("ip-inbox-snap-old", "kept-old"):
                    self.assertTrue((elsewhere / name / "1.txt").exists(), name)
                self.assertEqual(sorted(p.name for p in place.iterdir()), ["ip-inbox-snap-fifo", "ip-inbox-snap-link"])

    def test_fifos_are_refused_at_once(self):  # AC-23, R6: a FIFO given as a material, or reached by a link, is told and never read
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            os.mkfifo(work / "pipe.txt")
            (work / "link.txt").symlink_to(work / "pipe.txt")
            (work / "notes.txt").write_text("ログ\n", encoding="utf-8")
            code, out = run_scan(work, {}, ["pipe.txt", "link.txt", "notes.txt"], timeout=10)
        result = json.loads(out)
        self.assertEqual((code, [r["path"] for r in result["refused"]], result["copies"]), (1, ["pipe.txt", "link.txt"], None))
        for refusal in result["refused"]:
            with self.subTest(refused=refusal["path"]):
                self.assertIn("ふつうのファイルでない", refusal["reason"])

    def test_text_in_the_middle_and_at_the_end_of_an_image(self):  # AC-23, R1: every byte of an image is read, not its head only
        token = "ghp_" + A * 4
        filler = b"\x00\xff" * (1024 * 1024)  # 2 MiB with no line separator in it
        images = {"middle.png": png_holding(filler + token.encode() + filler), "end.gif": b"GIF89a" + filler + token.encode(),
                  "last-line.jpg": b"\xff\xd8\xff\xe0" + filler + b"\n" + filler + b" password = hunter2hunter2"}
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            for name, data in images.items():
                (work / name).write_bytes(data)
            code, out = run_scan(work, {}, list(images))
        result = json.loads(out)
        self.assertEqual(code, 1)
        self.assertEqual([(f["where"], f["line"], f["pattern"]) for f in result["findings"]],
                         [("middle.png", 3, "github-token"), ("end.gif", 1, "github-token"), ("last-line.jpg", 2, "password")])
        self.assertEqual((result["refused"], result["copies"]), ([], None))
        self.assertNotIn(token, out)

    def test_line_separators(self):  # AC-23, R1: a line ends at each str.splitlines separator, and only there, as in the page
        singles = [chr(code) for code in range(0x110000) if len(("a" + chr(code) + "b").splitlines()) == 2]
        self.assertEqual(sorted(singles), sorted(end for end in SEPARATORS if len(end) == 1), "every separator of str.splitlines is tested")
        token, kept = "ghp_" + A * 4, (chr(0x1F), chr(0x200B))
        values = {"cut": ["https://us" + end + "er:pw@example.com" for end in SEPARATORS], "after": ["x" + end + token for end in SEPARATORS],
                  "kept": ["https://us" + char + "er:pw@example.com" for char in kept]}
        with tempfile.TemporaryDirectory() as tmp:
            work, files = Path(tmp), []
            for number, end in enumerate(SEPARATORS):
                (work / f"{number}.txt").write_bytes(("x" + end + token + "\n").encode("utf-8"))
                files.append(f"{number}.txt")
                if all(ord(char) < 0x100 for char in end):  # an image is read one byte to one character
                    (work / f"{number}.gif").write_bytes(b"GIF89a" + end.encode("latin-1") + token.encode())
                    files.append(f"{number}.gif")
            code, out = run_scan(work, values, files)
        found = {(f["where"], f["line"], f["pattern"]) for f in json.loads(out)["findings"]}
        expected = {*((f"$.after[{number}]", 2, "github-token") for number in range(len(SEPARATORS))),
                    *((f"$.kept[{number}]", 1, "url-credentials") for number in range(len(kept))),
                    *((name, 2, "github-token") for name in files)}
        self.assertEqual((code, found), (1, expected))


def relative_to(path: Path, base: Path) -> str:
    return path.relative_to(base).as_posix() or "."


class RecordScriptTest(unittest.TestCase):
    """record.py run as the skills run it (spec: 形と判定のスクリプト, AC-24); its writes beside the hook are in HookTest."""

    def test_judge_examples(self):  # AC-14, AC-24: the shared examples give their results, with Node or without it
        examples = judge_examples()
        results = run_many(lambda example: run_record("judge", judge_input(example)), list(examples.values()))
        for (name, example), (code, result) in zip(examples.items(), results):
            question, opened = example["question"], example["question"]["status"] == "open"
            with self.subTest(example=name):
                self.assertEqual(code, 1 if example["problems"] else 0, result)
                self.assertEqual((result["state"], result["reasons"]), (example["state"], example["reasons"]))
                adopted = result["adopted"]["ref"] if result["adopted"] else None
                self.assertEqual((adopted, [copy["ref"] for copy in result["conflicts"]]), (example["adopted"], example["conflicts"]))
                self.assertEqual([[copy["ref"], copy["by"], copy["reason"]] for copy in result["invalid"]], example["invalid"])
                self.assertEqual([problem["where"] for problem in result["problems"]], example["problems"])
                unused = sum(reason is not None for reason in example["reasons"]) if opened else len(question.get("invalid", []))
                self.assertEqual(result["unused"], unused)
                written = {"take": {"status": "taken", "takenAt": JUDGE_NOW, "adopted": result["adopted"], "conflicts": result["conflicts"],
                                    "conflictsMore": 0, "invalid": result["invalid"], "invalidMore": 0},
                           "invalid": {"invalid": result["invalid"], "invalidMore": 0}, None: None}[example["write"]]
                self.assertEqual((result["conflictsMore"], result["invalidMore"]), (0, 0))
                self.assertEqual(result["write"], written)
                for token in TOKENS:  # a value with a shape is never in the output (masked in invalid, never copied)
                    self.assertNotIn(token, json.dumps(result))
                if not opened:
                    self.assertEqual((result["adopted"], result["conflicts"]), (question.get("adopted"), question.get("conflicts", [])))
                    continue
                by_ref = {ref: judged_answer(example, index) for index, (ref, _) in enumerate(example["answers"])}
                for copy in ([result["adopted"]] if result["adopted"] else []) + result["conflicts"]:  # record.md 「問い」 の写しの形
                    data, updated = by_ref[copy["ref"]]
                    self.assertEqual(copy, {"ref": copy["ref"], "by": copy["ref"].split("/")[0],
                                            **{field: data[field] for field in ("kind", "option", "note", "via")}, "receivedAt": updated})
                times = {by_ref[ref][1] for (ref, _), reason in zip(example["answers"], example["reasons"]) if reason}
                for entry in result["invalid"][len(question.get("invalid", [])):]:  # an added one: the server's time of its answer
                    self.assertIn(entry["receivedAt"], times)

    def test_write(self):  # AC-24: where and why for each op, never a value; exit code 1 when anything does not fit
        token, qid = TOKENS[0], JUDGE_QID
        ops = [{"op": "update", "path": f"decisions/{qid}", "ifVersion": 2, "data": {"notifiedAt": "see " + token}},
               {"op": "set", "path": "notes/x", "data": {token: 1, "__delete__": True}},
               {"op": "delete", "path": f"decisions/{qid}"}, "x", {"op": "set", "path": f"uploads/{qid}", "data": {"assets": []}}]
        code, result = run_record("write", {"ops": ops})
        self.assertEqual((code, result["ok"]), (1, False))
        self.assertNotIn(token, json.dumps(result))
        places = [problem["where"] for problem in result["problems"]]
        for place in ("$.ops[0].data.notifiedAt", "$.ops[1].path", "$.ops[1].data.__delete__", "$.ops[1].data.?", "$.ops[2].ifVersion",
                      "$.ops[3]"):
            with self.subTest(place=place):
                self.assertIn(place, places)
        self.assertFalse([place for place in places if place.startswith("$.ops[4]")], "the op in shape has no problem")
        for problem in result["problems"]:
            self.assertEqual((set(problem), bool(problem["reason"])), ({"where", "reason"}, True))
        self.assertEqual(run_record("write", {"ops": [ops[4]]}), (0, {"ok": True, "problems": []}))

    def test_unreadable_input(self):  # AC-24: exit code 2 and the reason as JSON, never a silent failure
        good = judge_input(judge_examples()["two answers"])
        answer = good["answers"][0]

        def judged(**change) -> dict:
            return {**good, **change}

        def answered(**change) -> dict:
            return judged(answers=[{key: value for key, value in {**answer, **change}.items() if value is not ...}])

        cases = {"judge": {
            "not JSON": "{", "not UTF-8": b"\xff{}", "a list": [], "without now": {"decision": good["decision"], "answers": []},
            "with more": judged(slug="x"), "a decision without data": judged(decision={"id": JUDGE_QID}),
            "a decision ID as a number": judged(decision={"id": 1, "data": good["decision"]["data"]}),
            "a question as a list": judged(decision={"id": JUDGE_QID, "data": []}),
            "a status record.md lacks": judged(decision={"id": JUDGE_QID, "data": {**good["decision"]["data"], "status": "maybe"}}),
            "answers as an object": judged(answers={}), "now as a number": judged(now=1),
            "an answer without updatedAt": answered(updatedAt=...), "an answer with more": answered(at="x"),
            "a ref of one part": answered(ref="u_o"), "a ref of three parts": answered(ref="u_o/a/b"),
            "a ref with an empty part": answered(ref="u_o/"),
            "a ref as a number": answered(ref=1), "the same ref twice": judged(answers=[answer, answer]),
            "an answer of another question": answered(data={**answer["data"], "decision": "d-20261209-093000-zzzz"}),
            "an answer as a string": answered(data="x"), "updatedAt as a number": answered(updatedAt=1),
            "updatedAt as null": answered(updatedAt=None),
        }, "write": {"not JSON": "{", "a list": [], "without ops": {}, "with more": {"ops": [], "slug": "x"}}}
        for kind, inputs in cases.items():
            for name, given in inputs.items():
                with self.subTest(kind=kind, input=name):
                    code, out = run_record(kind, given)
                    self.assertEqual(code, 2, out)
                    self.assertIsInstance(out["error"], str)
        for args in ((), ("check",), ("write", "judge"), ("--file", "x")):
            with self.subTest(args=args):
                code, out = run_record("", "{}", args=args)
                self.assertEqual(code, 2)
                self.assertIsInstance(out["error"], str)

    def test_server_times(self):  # AC-14, AC-24: updatedAt as RFC 3339 in any form, by any python3 and in any time zone
        forms = {"u_a/a1": "2026-12-09T13:00:00.9+09:00", "u_b/b1": "2026-12-09T04:00:00.25Z", "u_c/c1": "2026-12-09T04:00:00.125",
                 "u_d/d1": "2026-12-09T04:00:00.123456789Z", "u_e/e1": "2026-12-09t04:00:00.5z", "u_f/f1": "2026-12-08T23:00:01-05:00",
                 "u_g/g1": "2026-12-09 04:00:00.1234561Z", "u_h/h1": "2026-12-09T04:00:00.6+0000",
                 "u_i/i1": "2026-12-09T12:59:60.5+0900"}  # one digit to nine, offsets with and without :, none (UTC), lower case,
        # a space, a leap second (read as :59, so before the next minute)
        order = ["u_i/i1", "u_d/d1", "u_g/g1", "u_c/c1", "u_b/b1", "u_e/e1", "u_h/h1", "u_a/a1", "u_f/f1"]  # g ties d past µs: by ref
        question = judge_example(state="", reasons=[])["question"]
        given = {"decision": {"id": JUDGE_QID, "data": question}, "now": JUDGE_NOW, "answers": [
            {"ref": ref, "version": 1, "updatedAt": updated, "data": {"decision": JUDGE_QID, "kind": "pick", "option": "A", "note": None,
                                                                       "via": "page", "at": "2026-12-09T13:00:00+09:00"}}
            for ref, updated in forms.items()]}
        pythons = {"this python": sys.executable, "python3 on PATH": shutil.which("python3")}
        for (name, python), zone in itertools.product(pythons.items(), ("Asia/Tokyo", "America/New_York", "UTC")):
            with self.subTest(python=name, zone=zone):
                if python is None:
                    self.skipTest("no python3 on PATH")
                done = subprocess.run([python, "-B", str(RECORD_PY), "judge"], input=json.dumps(given), capture_output=True, text=True,
                                      env={**os.environ, "TZ": zone}, timeout=60)
                result = json.loads(done.stdout)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual([result["adopted"]["ref"], *(copy["ref"] for copy in result["conflicts"])], order)
                self.assertEqual({copy["ref"]: copy["receivedAt"] for copy in [result["adopted"], *result["conflicts"]]}, forms)
        bads = ("2026-12-09T04:00:00.Z", "2026-12-09T04:00Z", "2026-02-30T04:00:00Z", "2026-12-09T04:00:00+24:00",
                "2026-12-09T04:00:00.5ZZ", "２０２６-12-09T04:00:00Z", "2026-12-09T04:00:61Z", "2026-12-09T04:00:00+09:0", "yesterday")
        for bad in bads:  # one answer whose time cannot be read: not used (shape), the rest judged as ever (record.md)
            with self.subTest(not_a_time=bad):
                code, out = run_record("judge", {**given, "answers": [{**given["answers"][0], "updatedAt": bad}, *given["answers"][1:]]})
                self.assertEqual(code, 0, out)
                self.assertEqual(out["reasons"], ["shape"] + [None] * (len(forms) - 1))
                self.assertEqual(out["adopted"]["ref"], order[0])
                self.assertEqual(out["write"]["invalid"], [{"ref": "u_a/a1", "by": "u_a", "receivedAt": bad, "reason": "shape"}])

    def test_answers_without_content(self):  # AC-14, AC-24: an answer whose read gave no content is not used, as shape
        good = judge_input(judge_examples()["two answers"])
        given = {**good, "answers": [{**good["answers"][0], "data": None}, good["answers"][1]]}
        code, result = run_record("judge", given)
        self.assertEqual((code, result["state"], result["reasons"]), (0, "答えあり", ["shape", None]))
        self.assertEqual([[copy["ref"], copy["reason"]] for copy in result["invalid"]], [[good["answers"][0]["ref"], "shape"]])
        alone = {**good, "answers": [{**good["answers"][0], "data": None}]}
        code, result = run_record("judge", alone)
        self.assertEqual((code, result["state"], result["write"]["invalidMore"]), (0, "未回答", 0))
        self.assertEqual(run_record("answer", {"decision": good["decision"], "ref": "u_o/a1", "data": None})[0], 2,
                         "inbox:answer always has the answer it writes")

    def test_caps_of_the_copies(self):  # AC-14, AC-24: 10 conflicts and 20 invalid at most, the rest counted
        question = judge_example(state="", reasons=[])["question"]

        def answer(index: int, **change) -> dict:
            data = {"decision": JUDGE_QID, "kind": "pick", "option": "A", "note": None, "via": "page", "at": "2026-12-09T13:00:00+09:00",
                    **change}
            return {"ref": f"u{index:02d}/a1", "version": 1, "updatedAt": f"2026-12-09T04:00:{index:02d}Z", "data": data}

        def judged(answers: list, **change) -> tuple[int, dict]:
            return run_record("judge", {"decision": {"id": JUDGE_QID, "data": {**question, **change}}, "answers": answers, "now": JUDGE_NOW})

        fitting, bad = [answer(index) for index in range(12)], [answer(index, via="mail") for index in range(12, 37)]
        code, result = judged(fitting + bad)
        self.assertEqual(code, 0, result)
        self.assertEqual((result["adopted"]["ref"], len(result["conflicts"]), result["conflictsMore"]), ("u00/a1", 10, 1))
        self.assertEqual([copy["ref"] for copy in result["conflicts"]], [f"u{index:02d}/a1" for index in range(1, 11)])
        self.assertEqual((len(result["invalid"]), result["invalidMore"], result["unused"]), (20, 5, 25))
        self.assertEqual([copy["ref"] for copy in result["invalid"]], [f"u{index:02d}/a1" for index in range(12, 32)])
        self.assertEqual({name: result["write"][name] for name in ("conflictsMore", "invalidMore")}, {"conflictsMore": 1, "invalidMore": 5})
        self.assertEqual(run_record("write", {"ops": [{"op": "update", "path": f"decisions/{JUDGE_QID}", "ifVersion": 1,
                                                        "data": result["write"]}]}), (0, {"ok": True, "problems": []}))
        # unanswered, with the list full: only a new count is written, and nothing when the count stays
        listed_full = result["invalid"]
        code, again = judged(bad, invalid=listed_full, invalidMore=5)
        self.assertEqual((code, again["write"]), (0, None))
        code, more = judged(bad + [answer(40, via="mail")], invalid=listed_full, invalidMore=5)
        self.assertEqual((code, more["write"]), (0, {"invalid": listed_full, "invalidMore": 6}))
        # taken: the counts come from the question, as the copies do
        code, taken = judged([], status="taken", adopted=taken_copy("u00/a1"), conflicts=[], conflictsMore=2, invalid=listed_full,
                             invalidMore=5)
        self.assertEqual((code, taken["conflictsMore"], taken["invalidMore"], taken["unused"]), (0, 2, 5, 25))

    def test_document_size(self):  # spec 写す量の上限: whatever the answers, a question ask may write takes its first answer
        record, wide = record_module(), "\U0001F600"

        def asked(room: int) -> dict:  # a new question whose estimate is the estimate of one document less room
            data = HookTest.question(background="")
            data["background"] = "b" * (record.DOC_BYTES - room - record.size(data))
            return data

        def written(data: dict) -> tuple[int, dict]:
            return run_record("write", {"ops": [{"op": "set", "path": f"decisions/{JUDGE_QID}", "data": data}]})

        def answer(by: str, at: int, **change) -> dict:  # the largest answer: IDs of 128 and a note of 2000, four bytes each
            data = {"decision": JUDGE_QID, "kind": "amend", "option": "A", "note": wide * 2000, "via": "page", "at": "t", **change}
            return {"ref": f"{by}/{wide * 128}", "version": 1, "updatedAt": f"2026-12-09T04:00:{at:02d}.123456789+09:00", "data": data}

        def judged(question: dict, answers: list) -> tuple[int, dict]:
            return run_record("judge", {"decision": {"id": JUDGE_QID, "data": question}, "answers": answers, "now": JUDGE_NOW})

        largest = asked(record.TAKING_ROOM)
        self.assertEqual(written(largest), (0, {"ok": True, "problems": []}), "the largest question ask may write")
        code, result = written(asked(record.TAKING_ROOM - 1))
        self.assertEqual((code, [problem["where"] for problem in result["problems"]]), (1, ["$.ops[0].data"]), "a byte more")
        notified = {**largest, "notifiedAt": "2026-12-10T09:30:00.123456789+09:00"}
        first = answer(wide * 128, 0)
        conflicts = [answer(f"u{index:02d}", index) for index in range(1, 13)]
        invalid = [answer(f"x{index:02d}" + wide * 120, index, via="mail") for index in range(13, 38)]
        for name, (question, more) in {"the largest": (notified, 0), "one with room for some": (asked(record.TAKING_ROOM + 30000), 0),
                                       "one with invalid answers written": (None, 0)}.items():
            if question is None:  # unanswered, the invalid answers are written only besides the room kept for a taking
                code, alone = judged(notified, invalid)
                self.assertEqual((code, alone["write"]), (0, {"invalid": [], "invalidMore": 25}))
                question = {**notified, **alone["write"]}
            with self.subTest(question=name):
                code, result = judged(question, [first, *conflicts, *invalid])
                self.assertEqual((code, result["state"], result["adopted"]["ref"]), (0, "答えあり", first["ref"]), result["problems"])
                write = result["write"]
                self.assertEqual((len(write["conflicts"]) + write["conflictsMore"], len(write["invalid"]) + write["invalidMore"]), (12, 25))
                self.assertLessEqual(record.size({**question, **write}), record.DOC_BYTES)
                fitted = (0 < len(write["conflicts"]) < 10) if name == "one with room for some" else write["conflicts"] == []
                self.assertTrue(fitted, (len(write["conflicts"]), len(write["invalid"])))
                op = {"op": "update", "path": f"decisions/{JUDGE_QID}", "ifVersion": 1, "data": write}
                self.assertEqual(run_record("write", {"ops": [op]}), (0, {"ok": True, "problems": []}))
        big = {"op": "set", "path": f"decisions/{JUDGE_QID}", "data": HookTest.question(background="長" * 80000)}
        code, result = run_record("write", {"ops": [big]})
        self.assertEqual((code, [problem["where"] for problem in result["problems"]]), (1, ["$.ops[0].data"]))
        too_large = {**largest, "background": largest["background"] + "b" * record.TAKING_ROOM}  # not one ask writes: still told
        code, result = judged(too_large, [first])
        self.assertEqual((code, result["write"], [problem["where"] for problem in result["problems"]]), (1, None, ["$.write"]))

    def test_answer(self):  # AC-24: inbox:answer asks why the answer it is about to write would not be used
        good = judge_input(judge_examples()["two answers"])
        data = good["answers"][0]["data"]
        cases = {"fits": (data, None), "an option the question lacks": ({**data, "option": "Z"}, "shape"),
                 "a note over 2000": ({**data, "note": "x" * 2001}, "shape"), "a token": ({**data, "note": TOKENS[0]}, "secret")}
        for name, (written, reason) in cases.items():
            with self.subTest(answer=name):
                code, result = run_record("answer", {"decision": good["decision"], "ref": "u_me/n1", "data": written})
                self.assertEqual((code, result), (0 if reason is None else 1, {"reason": reason}))
                self.assertNotIn(TOKENS[0], json.dumps(result))
        listed_secret = {**good["decision"], "data": {**good["decision"]["data"], "invalid": [listed("u_me/n1", "secret")]}}
        self.assertEqual(run_record("answer", {"decision": listed_secret, "ref": "u_me/n1", "data": data}), (1, {"reason": "secret"}))

    def test_hidden_characters(self):  # spec 通知: controls, format, surrogates, private use, noncharacters, empty planes
        version = tuple(map(int, unicodedata.unidata_version.split(".")))
        if version < (16,):
            self.skipTest("the ranges are of Unicode 16.0")
        record = record_module()

        def hidden(code: int) -> bool:
            return any(low <= code <= high for low, high in record.HIDDEN)

        def meant(code: int) -> bool:  # unassigned characters are not meant, but for the planes with nothing assigned
            noncharacter = 0xFDD0 <= code <= 0xFDEF or code & 0xFFFE == 0xFFFE
            return unicodedata.category(chr(code)) in ("Cc", "Cf", "Cs", "Co") or noncharacter or 0x40000 <= code <= 0xDFFFF

        extra = [hex(code) for code in range(0x110000) if hidden(code) and not meant(code)]
        self.assertEqual(extra[:8], [], "no character that shows, nor an unassigned one of a plane with something assigned")
        if version == (16, 0, 0):  # a later Unicode may add format characters the fixed ranges do not have yet
            self.assertEqual([hex(code) for code in range(0x110000) if meant(code) and not hidden(code)][:8], [])


class ClockTest(unittest.TestCase):
    def test_now(self):  # AC-23, decided: 時刻と印
        code, result, _ = run_clock("now")
        self.assertEqual((code, set(result)), (0, {"now", "epoch", "mark"}))
        now = datetime.fromisoformat(result["now"])
        self.assertIsNotNone(now.tzinfo, "the time has its offset")
        self.assertEqual(now.timestamp(), result["epoch"], "the time and the epoch are the same moment")
        self.assertLess(abs(result["epoch"] - time.time()), 60)
        self.assertRegex(result["mark"], r"^[a-z0-9]{8}$")
        self.assertNotEqual(run_clock("now")[1]["mark"], result["mark"], "a new mark each run")
        # record.md's question ID from now and the mark's first 4 letters is one the hook and the page take
        question_id = f"d-{now:%Y%m%d}-{now:%H%M%S}-{result['mark'][:4]}"
        self.assertRegex(question_id, record_module().QUESTION_ID)
        self.assertTrue(regex_literal(function_body(page_code(), "decisionId")).search(question_id))

    def test_wait(self):  # AC-23, decided: 時刻と印 (wait 1 to 5 seconds)
        code, result, took = run_clock("wait", "1")
        self.assertEqual((code, result), (0, {"waited": 1}))
        self.assertGreaterEqual(took, 1.0)

    def test_wrong_arguments(self):  # AC-23: exit code 2 and the reason as JSON
        for args in ((), ("wait",), ("wait", "0"), ("wait", "6"), ("wait", "1.5"), ("wait", "-1"), ("now", "x"), ("date",)):
            with self.subTest(args=args):
                code, result, took = run_clock(*args)
                self.assertEqual(code, 2)
                self.assertIsInstance(result["error"], str)
                self.assertLess(took, 1.0, "nothing is waited for")


class HookTest(unittest.TestCase):
    SLUG, URL, NOTIFY, NAME = BOX_SLUG, BOX_URL, BOX_NOTIFY, BOX_NAME
    ARTIFACTS_SERVER, SLACK_SERVER = "claude-artifacts", "claude_ai_Slack"
    QID = "d-20261209-093000-k3x9"
    DELIMITER = "INBOX_EOF_" + MARK

    @classmethod
    def home(cls, base: Path, **change) -> Path:
        """A HOME with a config of one box (and another, still being declared), changed by `change` (MISSING drops a key;
        a str is written as the whole file)."""
        home = base / "home"
        config = {"default": cls.NAME, "autoAllow": True, "servers": {"artifacts": cls.ARTIFACTS_SERVER, "slack": cls.SLACK_SERVER},
                  "boxes": {
                      cls.NAME: {"url": cls.URL, "slug": cls.SLUG, "notify": cls.NOTIFY},
                      "宣言前": {"url": "https://claude.ai/artifact/<other>", "slug": "other-slug", "notify": None, "declared": False},
                  }}
        config.update(change)
        config = {key: value for key, value in config.items() if value is not MISSING}
        path = home / ".config" / "ip-inbox" / "config.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
        return home

    @staticmethod
    def event(cwd: Path, tool: str, args: dict) -> dict:
        return {"session_id": "s", "cwd": str(cwd), "hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": args}

    @classmethod
    def tool(cls, name: str) -> str:
        server = cls.SLACK_SERVER if name == "slack_send_message" else cls.ARTIFACTS_SERVER
        return f"mcp__{server}__{name}"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.work = self.base / "work"
        (self.work / ".ssh").mkdir(parents=True)
        (self.work / ".git").mkdir()
        (self.work / "notes.txt").write_text("ログ\n", encoding="utf-8")
        (self.work / "shot.png").write_bytes(png_holding(b"0" * 8))
        (self.work / ".ssh" / "id_rsa").write_text("x\n", encoding="utf-8")
        (self.work / "awsconf").mkdir()
        (self.work / "awsconf" / "config").write_text("[default]\n", encoding="utf-8")
        (self.work / "config").mkdir()
        (self.work / "config" / "dev.env").write_text("DEBUG=1\n", encoding="utf-8")
        (self.work / ".aws").symlink_to(self.work / "awsconf")  # secret names on links to normal places (M13 (a))
        (self.work / ".env").symlink_to(self.work / "config" / "dev.env")
        self.default_home = self.home(self.base)
        self.config = self.default_home / ".config" / "ip-inbox" / "config.json"

    def tearDown(self):
        self.tmp.cleanup()

    def decide(self, tool: str, args: dict, home: Path | None = None):
        return run_hook(home or self.default_home, self.event(self.work, tool, args))

    def message(self, name=None, url=None, qid=None, head="PROJ-12 並び順を変えてよいか"):
        return f"受け箱「{name or self.NAME}」に問いが来ました: `{head}`\n{url or self.URL}#{qid or self.QID}"

    def scan_command(self, *files: str, script: str | None = None, body: str = '{"decision": {}}', first_extra: str = "") -> str:
        flags = "".join(f" --file '{f}'" for f in files)
        return f"python3 '{script or SCAN}'{flags} <<'{self.DELIMITER}'{first_extra}\n{body}\n{self.DELIMITER}"

    def copies(self, *names: str, cwd: Path | None = None) -> list[str]:
        """scan.py's copies of work files, as ask uploads them (a new copy directory for each call)."""
        code, out = run_scan(cwd or self.work, {}, names)
        self.assertEqual(code, 0, out)
        return [item["copy"] for item in json.loads(out)["files"]]

    @staticmethod
    def question(**change) -> dict:
        """A new question as ask sets it (record.md 「問い」), changed by `change` (MISSING drops a field)."""
        data = {"schema": 1, "asker": "dev:build", "key": "PROJ-12.v2", "title": "並び順", "question": "並び順を変えてよいか",
                "background": "決められない", "options": [{"id": "A", "what": "変える", "pros": "p", "cons": "c", "userImpact": "u"}],
                "recommended": {"option": "A", "reason": "r"},
                "status": "open", "createdAt": "2026-12-10T09:30:00+09:00"}
        data.update(change)
        return {field: value for field, value in data.items() if value is not MISSING}

    @staticmethod
    def copy(**change) -> dict:
        """A copy of an answer as check writes it (record.md 「問い」), changed by `change` (MISSING drops a field)."""
        data = {"ref": "u1/a1", "by": "u1", "kind": "pick", "option": "A", "note": None, "via": "page",
                "receivedAt": "2026-12-09T13:21:37.832578Z"}
        data.update(change)
        return {field: value for field, value in data.items() if value is not MISSING}

    def upload(self, *files: dict, **extra) -> tuple[str, dict]:
        return self.tool("upload_asset"), {"slug": self.SLUG, "files": list(files), **extra}

    def write(self, *ops: dict, **extra) -> tuple[str, dict]:
        return self.tool("db_write"), {"slug": self.SLUG, "ops": list(ops), **extra}

    def assert_allowed(self, cases: dict):
        for name, (tool, args) in cases.items():
            with self.subTest(allowed=name):
                answer = self.decide(tool, args)
                self.assertIsNotNone(answer)
                self.assertEqual(answer["hookSpecificOutput"]["hookEventName"], "PreToolUse")
                self.assertEqual(answer["hookSpecificOutput"]["permissionDecision"], "allow")

    def assert_refused(self, cases: dict):
        for name, (tool, args) in cases.items():
            with self.subTest(refused=name):
                self.assertIsNone(self.decide(tool, args))

    def assert_denied(self, cases: dict):
        for name, (tool, args) in cases.items():
            with self.subTest(denied=name):
                answer = self.decide(tool, args)
                self.assertIsNotNone(answer)
                self.assertEqual(answer["hookSpecificOutput"]["permissionDecision"], "deny")
                self.assertIn("store.md", answer["hookSpecificOutput"]["permissionDecisionReason"])

    def assert_written(self, cases: dict):
        """The writes pass both the hook and record.py write, which the skills run on the same ops before sending them."""
        self.assert_allowed(cases)
        results = run_many(lambda args: run_record("write", {"ops": args["ops"]}), [args for _, args in cases.values()])
        for name, result in zip(cases, results):
            with self.subTest(written=name):
                self.assertEqual(result, (0, {"ok": True, "problems": []}))

    def test_allowed(self):  # AC-22
        (self.work / "texts.png").write_bytes(png_text("説明の文".encode()))
        text, image, texts = self.copies("notes.txt", "shot.png", "texts.png")
        self.assert_allowed({
            "db_get by url": (self.tool("db_get"), {"slug": self.URL, "path": "meta/settings"}),
            "db_query": (self.tool("db_query"), {"slug": self.SLUG, "collection": "decisions", "orderBy": "closedEpoch", "limit": 20,
                                                 "where": [{"field": "status", "op": "==", "value": "closed"}]}),
            "db_list": (self.tool("db_list"), {"slug": self.SLUG, "collection": "uploads", "cursor": "c", "limit": 100}),
            "get_artifact": (self.tool("get_artifact"), {"slug": self.SLUG}),
            "delete_asset": (self.tool("delete_asset"), {"slug": self.SLUG, "id": "abc", "shared_live": "org", "artifact_title": "t"}),
            "list_assets": (self.tool("list_assets"), {"slug": self.SLUG}),
            "db_whoami": (self.tool("db_whoami"), {"slug": self.SLUG}),
            "db_profiles": (self.tool("db_profiles"), {"slug": self.SLUG, "ids": ["u1"]}),
            "upload the copies of a text and an image": self.upload({"path": text, "name": "notes.txt"}, {"path": image, "name": "shot.png"}),
            "upload a copy with its uri": self.upload({"path": text, "name": "notes.txt", "uri": Path(text).as_uri()}),
            "upload a PNG with a compressed text": self.upload({"path": texts, "name": "texts.png"}),
            "notice": (self.tool("slack_send_message"), {"channel_id": self.NOTIFY, "message": self.message()}),
            "clock now": ("Bash", {"command": store_command("now"), "description": "時刻", "timeout": 10000,
                                   "dangerouslyDisableSandbox": False}),
            "clock wait": ("Bash", {"command": store_command("wait", {"<1〜5>": "2"})}),
            "scan": ("Bash", {"command": self.scan_command("notes.txt", "shot.png")}),
            "scan without files": ("Bash", {"command": self.scan_command() + "\n"}),
            "record write": ("Bash", {"command": record_form("write", {"ops": [{"op": "delete", "path": f"decisions/{self.QID}",
                                                                                 "ifVersion": 1}]})}),
            "record judge": ("Bash", {"command": record_form("judge", judge_input(judge_examples()["two answers"])), "timeout": 10000}),
            "clean": ("Bash", {"command": store_command("clean", {"<写しのディレクトリ>": str(Path(text).parent)})}),
            "read config": ("Read", {"file_path": str(self.config)}),
            "read a reference of the plugin": ("Read", {"file_path": str(STORE), "offset": 1, "limit": 200}),
            "read a reference by a relative step": ("Read", {"file_path": str(SKILL["check"].parent / ".." / "ask" / "references" / "record.md")}),
        })

    def test_writes_of_the_unattended_skills(self):  # AC-22, M2: each write ask, check and close make, in its shape
        qid, version = self.QID, {"ifVersion": 3}
        key, ledger, decision = "keys/dev:build/k/PROJ-12.v2", f"uploads/{qid}", f"decisions/{qid}"
        copy = self.copy()
        invalid = [{"ref": "u2/a2", "by": "u2", "receivedAt": "t", "reason": "secret"}]
        self.assert_written({
            "ask: the ledger": self.write({"op": "set", "path": ledger, "data": {"assets": []}}),
            "ask: an asset in the ledger": self.write({"op": "update", "path": ledger, "data": {"assets": ["abc_1-X"]}, **version}),
            "ask: a question, its key and the ledger's end": self.write(
                {"op": "set", "path": decision, "data": self.question()},
                {"op": "update", "path": key, "data": {"decision": qid}, **version},
                {"op": "delete", "path": ledger, **version}, idempotencyKey=f"ask-{qid}-k3x9ab12-1"),
            "ask: a new key": self.write({"op": "set", "path": key, "data": {"decision": qid}}),
            "ask: the notice time": self.write({"op": "update", "path": decision, "data": {"notifiedAt": "t"}, **version}),
            "check: taking": self.write({"op": "update", "path": decision, **version, "data": {
                "status": "taken", "takenAt": "t", "adopted": copy, "conflicts": [], "conflictsMore": 0, "invalid": invalid,
                "invalidMore": 0}}),
            "check: taking at the caps": self.write({"op": "update", "path": decision, **version, "data": {
                "status": "taken", "takenAt": "t", "adopted": copy, "conflicts": [copy] * 10, "conflictsMore": 3,
                "invalid": invalid * 20, "invalidMore": 7}}),
            "check: invalid answers only": self.write({"op": "update", "path": decision, "data": {"invalid": invalid, "invalidMore": 0},
                                                       **version}),
            "close: closing and the key": self.write(
                {"op": "update", "path": decision, **version, "data": {
                    "status": "closed", "closedAt": "t", "closedEpoch": 1765000000, "closeNote": None}},
                {"op": "delete", "path": key, **version}),
            "close: purging": self.write({"op": "delete", "path": "answers/u1/items/a-20261209-093000-k3x9", **version},
                                         {"op": "delete", "path": decision, **version}, {"op": "delete", "path": key, **version},
                                         shared_live="public"),
        })

    def test_documented_writes_pass_the_hook(self):  # AC-22, R3, R4: the writes as the skills and record.md write them
        qid, version, now = self.QID, {"ifVersion": 3}, '"2026-12-10T09:30:00+09:00"'
        decision, key, ledger = f"decisions/{qid}", "keys/dev:build/k/PROJ-12.v2", f"uploads/{qid}"
        shapes, question = record_module(), sections(read(RECORD), "##")["問い"]  # record.py: the shapes the hook checks with
        # the fields of the table: those ask sets, and those the later updates write
        table = {field.strip("`") for row in table_rows(question) for field in row.split("・")}
        later = {field for update in shapes.QUESTION_UPDATES for field in update}
        self.assertEqual(table, shapes.QUESTION_FIELDS | later)
        rows = [field.strip("`") for row in table_rows(question) for field in row.split("・")]
        self.assertEqual(set(rows[:rows.index("createdAt") + 1]), shapes.QUESTION_FIELDS, "ask sets the fields through createdAt")
        optional = {field.rstrip("?") for field in shapes.NEW_QUESTION if field.endswith("?")}
        self.assertTrue(together(paragraphs(question), *(f"`{field}`" for field in sorted(optional)), "書かない"))
        # a copy and an invalid answer: the fields record.md gives
        copy_form = re.search(r'写しの形は `(\{"ref": .*?\})` である', question).group(1)
        self.assertEqual(re.findall(r'"(\w+)"(?=[:,}])', copy_form), list(shapes.COPY))
        invalid_form = re.search(r'`(\{"ref", "by", "receivedAt", "reason"\})` の一覧', question).group(1)
        self.assertEqual(re.findall(r'"(\w+)"', invalid_form), list(shapes.INVALID.shape))
        # ask: the decision of its input, with what ask adds; and with no options, no recommendation and no optional field
        given = json.loads(code_blocks(read(SKILL["ask"]), "json")[0])["decision"]
        self.assertEqual(set(given) | {"schema", "status", "createdAt"}, shapes.QUESTION_FIELDS)
        full = {**given, "asker": "dev:build", "key": "PROJ-12.v2", "schema": 1, "status": "open", "createdAt": json.loads(now)}
        least = {field: value for field, value in full.items() if field not in optional}
        least.update(options=[], recommended=None)
        written = {name: json.loads(re.search(pattern, read(SKILL["ask"])).group(1).replace(*change))
                   for name, pattern, change in (
                       ("ledger", r"`(\{\"assets\": \[\]\})`", ("", "")),
                       ("key", r"`(\{\"decision\": \"<問いの ID>\"\})`", ("<問いの ID>", qid)))}
        notified = json.loads("{" + re.search(r'`("notifiedAt": <今の時刻>)`', read(SKILL["ask"])).group(1).replace("<今の時刻>", now) + "}")
        asset = json.loads(re.search(r"`(\{\"assets\": \[材料の ID\]\})`", read(RECORD)).group(1).replace("材料の ID", '"abc_1-X"'))
        # check: taking, with copies and invalid answers in record.md's form, and with empty lists; the invalid answers only
        take = code_blocks(read(SKILL["check"]), "json")[0]
        invalid = [{"ref": "u2/?", "by": "u2", "receivedAt": "2026-12-09T13:21:37.848848Z", "reason": "secret"},
                   {"ref": "u3/a3", "by": "u3", "receivedAt": "2026-12-09T13:21:37.9Z", "reason": "shape"}]

        def taking(conflicts: list, invalid_answers: list) -> dict:
            text = (take.replace('"<今の時刻>"', now).replace("<採った答えの写し>", json.dumps(self.copy()))
                    .replace("[<食い違いの写し>, …]", json.dumps(conflicts))
                    .replace('[{"ref", "by", "receivedAt", "reason"}, …]', json.dumps(invalid_answers)).replace("<数>", "2"))
            return json.loads(text)

        conflicts = [self.copy(ref="u2/a2", by="u2", kind="text", option=None, note="理由", via="chat"),
                     self.copy(ref="u3/a4", by="u3", kind="amend", note="こう直す"), self.copy(ref="u4/a5", by="u4", kind="skip", option=None)]
        only = re.search(r'`(\{"invalid": \[\.\.\.\], "invalidMore": <数>\})`', read(SKILL["check"])).group(1)
        only = json.loads(only.replace("[...]", json.dumps(invalid)).replace("<数>", "0"))
        # close: closing with a note and without one (null, written)
        closing = re.search(r'`(\{"status": "closed", .*?\})`', read(SKILL["close"])).group(1)
        closed = [json.loads(closing.replace('"<今の時刻>"', now).replace("<今の epoch>", "1765000000").replace("<一言か null>", note))
                  for note in ('"見送り"', "null")]
        self.assertIn("closeNote", closed[1])
        self.assert_written({
            "ask: the question of the input": self.write({"op": "set", "path": decision, "data": full}),
            "ask: a question with empty lists and null": self.write({"op": "set", "path": decision, "data": least}),
            "ask: the ledger": self.write({"op": "set", "path": ledger, "data": written["ledger"]}),
            "ask: the ledger with an asset": self.write({"op": "update", "path": ledger, "data": asset, **version}),
            "ask: a new key": self.write({"op": "set", "path": key, "data": written["key"]}),
            "ask: an old key moved": self.write({"op": "update", "path": key, "data": written["key"], **version}),
            "ask: the notice time": self.write({"op": "update", "path": decision, "data": notified, **version}),
            "check: taking": self.write({"op": "update", "path": decision, "data": taking(conflicts, invalid), **version}),
            "check: taking with empty lists": self.write({"op": "update", "path": decision, "data": taking([], []), **version}),
            "check: the invalid answers only": self.write({"op": "update", "path": decision, "data": only, **version}),
            "close: closing with a note": self.write({"op": "update", "path": decision, "data": closed[0], **version}),
            "close: closing without a note": self.write({"op": "update", "path": decision, "data": closed[1], **version}),
        })

    def test_writes_refused(self):  # AC-22, M2: what the unattended skills never write, or not in their shape
        qid, version, token = self.QID, {"ifVersion": 3}, "ghp_" + A * 4
        decision, key, ledger = f"decisions/{qid}", "keys/dev:build/k/PROJ-12", f"uploads/{qid}"
        new = {"op": "set", "path": decision, "data": self.question()}
        closing = {"status": "closed", "closedAt": "t", "closedEpoch": 1765000000, "closeNote": None}
        taking = {"status": "taken", "takenAt": "t", "adopted": self.copy(), "conflicts": [self.copy(ref="u2/a2", by="u2")],
                  "conflictsMore": 0, "invalid": [], "invalidMore": 0}
        delete = {"__delete__": True}

        def invalid_only(entries) -> dict:
            return {"invalid": entries, "invalidMore": 0}

        def option(**change) -> dict:
            data = {"id": "A", "what": "変える", "pros": "p", "cons": "c", "userImpact": "u", **change}
            return {field: value for field, value in data.items() if value is not MISSING}

        def update(data: dict) -> tuple[str, dict]:
            return self.write({"op": "update", "path": decision, "data": data, **version})

        self.assertIsNotNone(self.decide(*self.write(new)), "the base of the cases below is allowed")
        for data in (closing, taking, {"notifiedAt": "t"}, invalid_only([])):
            self.assertIsNotNone(self.decide(*update(data)), "the bases of the updates below are allowed")
        self.assertIsNotNone(self.decide(*self.write(new)), "the base of the cases below is allowed")
        cases = {
            "another artifact": (self.tool("db_write"), {"slug": "99999999-0000-0000-0000-000000000000", "ops": [new]}),
            "db_write with an extra key": self.write(new, asLevel="admin"),
            "an op with an extra key": self.write({**new, "merge": True}),
            "a merge": self.write({**new, "op": "merge"}),
            "a set without data": self.write({"op": "set", "path": decision}),
            "no ops": self.write(),
            "the answerer's marker": self.write({"op": "set", "path": "answers/u1", "data": {"role": "answerer"}}),
            "an answer": self.write({"op": "set", "path": "answers/u1/items/a1", "data": {"decision": qid, "kind": "skip", "via": "chat"}}),
            "an answer changed": self.write({"op": "update", "path": "answers/u1/items/a1", "data": {"kind": "skip"}, **version}),
            "the marker deleted": self.write({"op": "delete", "path": "answers/u1", **version}),
            "the settings": self.write({"op": "set", "path": "meta/settings", "data": {"keepDays": 0}}),
            "the settings changed": self.write({"op": "update", "path": "meta/settings", "data": {"keepDays": 0}, **version}),
            "the settings deleted": self.write({"op": "delete", "path": "meta/settings", **version}),
            "a path out of record.md": self.write({"op": "set", "path": "notes/x", "data": {}}),
            "a path that climbs": self.write({"op": "delete", "path": "keys/../k/x", **version}),
            "a question ID not in shape": self.write({**new, "path": "decisions/d-1"}),
            "a ledger ID not in shape": self.write({"op": "set", "path": "uploads/x", "data": {"assets": []}}),
            "a path below an answer": self.write({"op": "delete", "path": "answers/u1/items/a/b", **version}),
            "a key path without k": self.write({"op": "delete", "path": "keys/dev:build/PROJ-12", **version}),
            "settings below meta": self.write({"op": "delete", "path": "meta/settings/x", **version}),
            "a set with a version": self.write({**new, **version}),
            "a set with a version of 0": self.write({**new, "ifVersion": 0}),
            "an update without a version": self.write({"op": "update", "path": decision, "data": {"notifiedAt": "t"}}),
            "a delete without a version": self.write({"op": "delete", "path": decision}),
            "a version of 0": self.write({"op": "delete", "path": decision, "ifVersion": 0}),
            "a version as a string": self.write({"op": "delete", "path": decision, "ifVersion": "3"}),
            "a version as true": self.write({"op": "delete", "path": decision, "ifVersion": True}),
            "a new question not open": self.write({**new, "data": self.question(status="taken")}),
            "a new question with a field of taking": self.write({**new, "data": self.question(adopted=self.copy())}),
            "a new question with notifiedAt": self.write({**new, "data": self.question(notifiedAt="t")}),
            "a question's title changed": update({"title": "x"}),
            "a taking without invalid": update({field: value for field, value in taking.items() if field != "invalid"}),
            "a closing that opens": update({**closing, "status": "open"}),
            "a closing without closeNote": update({field: value for field, value in closing.items() if field != "closeNote"}),
            "a key to something else": self.write({"op": "set", "path": key, "data": {"decision": "x"}}),
            "a key with more": self.write({"op": "set", "path": key, "data": {"decision": qid, "note": "x"}}),
            "a key as a number": self.write({"op": "set", "path": key, "data": {"decision": 1}}),
            "a ledger with an ID not in shape": self.write({"op": "update", "path": ledger, "data": {"assets": ["a b"]}, **version}),
            "a ledger with an ID as a number": self.write({"op": "update", "path": ledger, "data": {"assets": [1]}, **version}),
            "a ledger not a list": self.write({"op": "set", "path": ledger, "data": {"assets": "abc"}}),
            "a ledger with more": self.write({"op": "set", "path": ledger, "data": {"assets": [], "note": "x"}}),
            "a credential in a write": self.write({**new, "data": self.question(title="see " + token)}),
            "a credential as a key of a write": self.write({**new, "data": self.question(evidence=[{token: 1}])}),
            # R2: the mark that removes a field, at any depth of any op
            "a set with the mark": self.write({**new, "data": {**self.question(), "__delete__": True}}),
            "a set with the mark inside": self.write({**new, "data": self.question(task={"key": None, "title": delete})}),
            "a set with the mark in a list": self.write({**new, "data": self.question(options=[{"id": "A", "what": delete}])}),
            "an update that removes a field": update({"notifiedAt": delete}),
            "an update with the mark beside": update({"notifiedAt": "t", "takenAt": delete}),
            "a taking that removes a field of a copy": update({**taking, "adopted": self.copy(note=delete)}),
            "a taking with the mark in invalid": update({**taking, "invalid": [delete]}),
            "a closing that removes the note": update({**closing, "closeNote": delete}),
            "a key with the mark": self.write({"op": "update", "path": key, "data": {"decision": delete}, **version}),
            "a ledger with the mark": self.write({"op": "update", "path": ledger, "data": {"assets": delete}, **version}),
            "a ledger with the mark in its list": self.write({"op": "update", "path": ledger, "data": {"assets": [delete]}, **version}),
            # R2: the types of the values
            "notifiedAt as a number": update({"notifiedAt": 1}),
            "notifiedAt as null": update({"notifiedAt": None}),
            "takenAt as a number": update({**taking, "takenAt": 1}),
            "closedAt as null": update({**closing, "closedAt": None}),
            "closedEpoch as a string": update({**closing, "closedEpoch": "1"}),
            "closedEpoch as true": update({**closing, "closedEpoch": True}),
            "closedEpoch as a fraction": update({**closing, "closedEpoch": 1765000000.5}),
            "closeNote as a number": update({**closing, "closeNote": 1}),
            "a status not of the update": update({**closing, "status": "taken"}),
            "a copy without a field": update({**taking, "adopted": self.copy(receivedAt=MISSING)}),
            "a copy with more": update({**taking, "adopted": self.copy(at="t")}),
            "a copy of a kind not in record.md": update({**taking, "adopted": self.copy(kind="maybe")}),
            "a copy with an option as a number": update({**taking, "adopted": self.copy(option=1)}),
            "a copy with a note as an object": update({**taking, "adopted": self.copy(note={})}),
            "a copy by another way": update({**taking, "adopted": self.copy(via="mail")}),
            "a copy with ref as null": update({**taking, "adopted": self.copy(ref=None)}),
            "adopted as null": update({**taking, "adopted": None}),
            "conflicts as one copy": update({**taking, "conflicts": self.copy()}),
            "conflicts holding something else": update({**taking, "conflicts": [{}]}),
            "invalid of another reason": update(invalid_only([{"ref": "u2/a2", "by": "u2", "receivedAt": "t", "reason": "other"}])),
            "invalid with more": update(invalid_only([{"ref": "u2/a2", "by": "u2", "receivedAt": "t", "reason": "shape", "note": "x"}])),
            "invalid without a field": update(invalid_only([{"ref": "u2/a2", "by": "u2", "reason": "shape"}])),
            "invalid as an object": update(invalid_only({})),
            "invalid as a copy": update(invalid_only([self.copy()])),
            "invalid without its count": update({"invalid": []}),
            "invalid over 20": update(invalid_only([{"ref": "u2/a2", "by": "u2", "receivedAt": "t", "reason": "shape"}] * 21)),
            "conflicts over 10": update({**taking, "conflicts": [self.copy()] * 11}),
            "a count below 0": update({**taking, "conflictsMore": -1}),
            "a count as a fraction": update({**taking, "invalidMore": 1.5}),
            "a count as true": update({**taking, "invalidMore": True}),
            "a taking without its counts": update({field: value for field, value in taking.items() if not field.endswith("More")}),
            "options not from A": self.write({**new, "data": self.question(options=[option(id="B")])}),
            "options out of order": self.write({**new, "data": self.question(options=[option(), option(id="C")])}),
            "an option without its cons": self.write({**new, "data": self.question(options=[option(cons=MISSING)])}),
            "an option's pros as null": self.write({**new, "data": self.question(options=[option(pros=None)])}),
            "an option with more": self.write({**new, "data": self.question(options=[option(note="x")])}),
            "a recommendation of no option": self.write({**new, "data": self.question(recommended={"option": "B", "reason": "r"})}),
            "a recommendation with no options": self.write({**new, "data": self.question(options=[])}),
            "a recommendation without its reason": self.write({**new, "data": self.question(recommended={"option": "A"})}),
            "evidence over http": self.write({**new, "data": self.question(evidence=[{"label": "l", "url": "http://example.com/x"}])}),
            "evidence without a label": self.write({**new, "data": self.question(evidence=[{"text": "t"}])}),
            "evidence of another type": self.write({**new, "data": self.question(evidence=[{"label": "l", "asset": "a", "type": "pdf"}])}),
            "evidence with an asset ID not in shape": self.write({**new, "data": self.question(evidence=[{"label": "l", "asset": "a/b"}])}),
            "evidence with more": self.write({**new, "data": self.question(evidence=[{"label": "l", "html": "<b>"}])}),
            "a task url over http": self.write({**new, "data": self.question(task={"title": "t", "url": "http://example.com"})}),
            "a task key of two lines": self.write({**new, "data": self.question(task={"key": "A\nB", "title": "t"})}),
            "a task without its title": self.write({**new, "data": self.question(task={"key": "A"})}),
            "impact's blocked as a string": self.write({**new, "data": self.question(impact={"resume": "r", "blocked": "x"})}),
            "impact without resume": self.write({**new, "data": self.question(impact={"blocked": []})}),
            "refs without a label": self.write({**new, "data": self.question(refs=[{"url": "https://example.com/x"}])}),
            "refs over http": self.write({**new, "data": self.question(refs=[{"label": "l", "url": "http://example.com/x"}])}),
            "a refs url with a space": self.write({**new, "data": self.question(refs=[{"label": "l", "url": "https://a b"}])}),
            "a title of two lines": self.write({**new, "data": self.question(title="並び順\n変える")}),
            "a title cut at U+2028": self.write({**new, "data": self.question(title="並び順\u2028変える")}),
            "a blank title": self.write({**new, "data": self.question(title="\u3000 ")}),
            "a blank question": self.write({**new, "data": self.question(question="\n")}),
            "a question over one document": self.write({**new, "data": self.question(background="長" * 80000)}),
            "schema 2": self.write({**new, "data": self.question(schema=2)}),
            "schema true": self.write({**new, "data": self.question(schema=True)}),
            "schema as a string": self.write({**new, "data": self.question(schema="1")}),
            "an asker not in shape": self.write({**new, "data": self.question(asker="a b")}),
            "a key not in shape": self.write({**new, "data": self.question(key="../x")}),
            "without an asker": self.write({**new, "data": self.question(asker=MISSING)}),
            "without options": self.write({**new, "data": self.question(options=MISSING)}),
            "without recommended": self.write({**new, "data": self.question(recommended=MISSING)}),
            "without createdAt": self.write({**new, "data": self.question(createdAt=MISSING)}),
            "options as an object": self.write({**new, "data": self.question(options={"id": "A"})}),
            "options of strings": self.write({**new, "data": self.question(options=["A"])}),
            "recommended as a string": self.write({**new, "data": self.question(recommended="A")}),
            "a title as null": self.write({**new, "data": self.question(title=None)}),
            "createdAt as a number": self.write({**new, "data": self.question(createdAt=1765000000)}),
            "evidence of strings": self.write({**new, "data": self.question(evidence=["x"])}),
            "evidence as null": self.write({**new, "data": self.question(evidence=None)}),
            "a task as a string": self.write({**new, "data": self.question(task="PROJ-12")}),
            "impact as a list": self.write({**new, "data": self.question(impact=[])}),
            "refs as an object": self.write({**new, "data": self.question(refs={})}),
        }
        self.assert_refused(cases)
        # AC-24: record.py write, which the skills run before sending, refuses the same ops (all but the two refused for the
        # artifact or a key of db_write, not for what is written)
        by_ops = {name: args for name, (_, args) in cases.items() if set(args) == {"slug", "ops"} and args["slug"] == self.SLUG}
        self.assertEqual(len(by_ops), len(cases) - 2)
        results = run_many(lambda args: run_record("write", {"ops": args["ops"]}), list(by_ops.values()))
        for name, (code, result) in zip(by_ops, results):
            with self.subTest(written=name):
                self.assertEqual((code, result["ok"], bool(result["problems"])), (1, False, True))

    def test_uploads_refused(self):  # AC-22, M7, R6: only scan.py's copies in the working directory's place, unchanged, named
        token = "ghp_" + A * 4
        (text,) = self.copies("notes.txt")
        real = self.work.resolve() / ".ip-inbox-copies"
        self.assertEqual(Path(text).parent.parent, real)
        changed, opened, readable, linked, through = (self.copies("notes.txt")[0] for _ in range(5))
        Path(changed).write_text("token " + token + "\n", encoding="utf-8")
        middle, end = (self.copies("shot.png")[0] for _ in range(2))  # R1: every byte of an image, not its head only
        filler = b"\x00\xff" * (1024 * 1024)
        Path(middle).write_bytes(png_holding(filler + token.encode() + filler))
        Path(end).write_bytes(png_holding(filler + token.encode()))
        packed, broken, inflating, false_length, behind = (self.copies("shot.png")[0] for _ in range(5))  # a PNG's compressed texts
        Path(packed).write_bytes(png_text(token.encode()))
        Path(broken).write_bytes(png((b"zTXt", b"Comment\x00\x00not zlib")))
        Path(inflating).write_bytes(png_text(b"x" * (4 * 1024 * 1024 + 1)))
        hiding = png_hiding(token.encode())
        Path(false_length).write_bytes(hiding["false-length.png"])
        Path(behind).write_bytes(hiding["behind-a-long-chunk.png"])
        os.chmod(Path(opened).parent, 0o755)
        os.chmod(readable, 0o644)
        private = self.work / "private.txt"  # a file of the user's with a copy's mode: only being a link tells it apart
        private.write_text("ログ\n", encoding="utf-8")
        os.chmod(private, 0o600)
        (Path(linked).parent / "9.txt").symlink_to(private)
        (real / "ip-inbox-snap-link").symlink_to(Path(through).parent)
        plain, nested = real / "plain", real / "inner" / "ip-inbox-snap-nested"
        for folder in (plain, nested):
            folder.mkdir(mode=0o700, parents=True)
            (folder / "1.txt").write_text("ログ\n", encoding="utf-8")
            os.chmod(folder / "1.txt", 0o600)
        other, linked_work = self.base / "other", self.base / "linked-work"
        for folder in (other, linked_work):
            folder.mkdir()
        shutil.copyfile(self.work / "notes.txt", other / "notes.txt")
        (foreign,) = self.copies("notes.txt", cwd=other)
        (linked_work / ".ip-inbox-copies").symlink_to(real)  # a copy place that is a link to another one
        through_link = str(linked_work.resolve() / ".ip-inbox-copies" / Path(text).parent.name / Path(text).name)
        self.assertIsNotNone(self.decide(*self.upload({"path": text, "name": "notes.txt"})), "the base of the cases below is allowed")
        for name, cwd in {"a working directory whose place is a link": linked_work, "no working directory": MISSING,
                          "a relative working directory": "work", "a working directory as a number": 1}.items():
            with self.subTest(refused=name):
                event = self.event(self.work, *self.upload({"path": through_link if cwd is linked_work else text, "name": "notes.txt"}))
                if cwd is MISSING:
                    del event["cwd"]
                else:
                    event["cwd"] = str(cwd) if isinstance(cwd, Path) else cwd
                self.assertIsNone(run_hook(self.default_home, event))
        self.assert_refused({
            "the original file": self.upload({"path": str(self.work / "notes.txt"), "name": "notes.txt"}),
            "the config": self.upload({"path": str(self.config), "name": "c.txt"}),
            "a secret place": self.upload({"path": str(self.work / ".ssh" / "id_rsa"), "name": "id_rsa.txt"}),
            "a link named .env to a normal file": self.upload({"path": str(self.work / ".env"), "name": "dev.txt"}),
            "through a link named .aws": self.upload({"path": str(self.work / ".aws" / "config"), "name": "config.txt"}),
            "a copy changed to hold a token": self.upload({"path": changed, "name": "notes.txt"}),
            "an image copy with a token in its middle": self.upload({"path": middle, "name": "shot.png"}),
            "an image copy with a token at its end": self.upload({"path": end, "name": "shot.png"}),
            "a PNG copy with a token in its iTXt": self.upload({"path": packed, "name": "shot.png"}),
            "a PNG copy with a broken zTXt": self.upload({"path": broken, "name": "shot.png"}),
            "a PNG copy whose text inflates too large": self.upload({"path": inflating, "name": "shot.png"}),
            "a PNG copy with a false length on a zTXt": self.upload({"path": false_length, "name": "shot.png"}),
            "a PNG copy with a zTXt behind a chunk too long": self.upload({"path": behind, "name": "shot.png"}),
            "a copy directory open to others": self.upload({"path": opened, "name": "notes.txt"}),
            "a copy others can read": self.upload({"path": readable, "name": "notes.txt"}),
            "a link in a copy directory": self.upload({"path": str(Path(linked).parent / "9.txt"), "name": "notes.txt"}),
            "a copy through a linked directory": self.upload({"path": str(real / "ip-inbox-snap-link" / Path(through).name),
                                                             "name": "notes.txt"}),
            "a directory not named as a copy": self.upload({"path": str(plain / "1.txt"), "name": "notes.txt"}),
            "a copy directory deeper in the place": self.upload({"path": str(nested / "1.txt"), "name": "notes.txt"}),
            "a copy of another working directory": self.upload({"path": foreign, "name": "notes.txt"}),
            "a copy through another place that links here": self.upload({"path": through_link, "name": "notes.txt"}),
            "a path with ..": self.upload({"path": f"{Path(text).parent}/../{Path(text).parent.name}/{Path(text).name}",
                                           "name": "notes.txt"}),
            "a path with //": self.upload({"path": f"{Path(text).parent}//{Path(text).name}", "name": "notes.txt"}),
            "a relative path": self.upload({"path": os.path.relpath(text, self.work), "name": "notes.txt"}),
            "a text as html": self.upload({"path": text, "name": "notes.html"}),
            "without a name": self.upload({"path": text}),
            "a uri of another file": self.upload({"path": text, "name": "notes.txt", "uri": "file:///etc/hosts"}),
            "another key": self.upload({"path": text, "name": "notes.txt"}, note="x"),
            "a name with a token": self.upload({"path": text, "name": token + ".txt"}),
        })

    def test_uploads_past_one_call_refused_fast(self):  # AC-22: past what upload_asset takes in one call, before any check
        allow = allow_module()
        many = self.copies(*["notes.txt"] * (allow.UPLOAD_FILES + 1))
        self.assert_allowed({"as many files as one call takes": self.upload(*({"path": path, "name": "notes.txt"}
                                                                                for path in many[:allow.UPLOAD_FILES]))})
        large = self.copies("notes.txt", "notes.txt", "notes.txt")
        for path in large[:2]:  # text that passes the checks, as large as one file may be: the two are all one call takes
            Path(path).write_bytes(b"a" * allow.scan.MAX_BYTES)
        cases = {"more files than one call takes": self.upload(*({"path": path, "name": "notes.txt"} for path in many)),
                 "more bytes than one call takes": self.upload(*({"path": path, "name": "notes.txt"} for path in large))}
        began = time.monotonic()
        self.assert_refused(cases)
        self.assertLess(time.monotonic() - began, 5, "refused before the bytes are checked")

    def test_not_allowed(self):  # AC-22
        slack, token = self.tool("slack_send_message"), "ghp_" + A * 4
        elsewhere = self.base / "elsewhere"
        elsewhere.mkdir()
        (self.config.parent.parent / "lnk").symlink_to(elsewhere)
        now, (text,) = store_command("now"), self.copies("notes.txt")
        other = self.base / "other"
        other.mkdir()
        shutil.copyfile(self.work / "notes.txt", other / "notes.txt")
        (foreign,) = self.copies("notes.txt", cwd=other)
        folder, place = Path(text).parent, Path(text).parent.parent
        write = record_form("write", {"ops": [{"op": "delete", "path": f"decisions/{self.QID}", "ifVersion": 1}]})
        self.assertIsNotNone(self.decide("Bash", {"command": write}), "the base of the record cases below is allowed")
        denied = {
            "clock and more": ("Bash", {"command": now + "; cat ~/.ssh/id_rsa"}),
            "clock on two lines": ("Bash", {"command": now + "\n" + now}),
            "clock with another word": ("Bash", {"command": now.replace(" now", " date")}),
            "clock waiting too long": ("Bash", {"command": store_command("wait", {"<1〜5>": "6"})}),
            "clock waiting 0": ("Bash", {"command": store_command("wait", {"<1〜5>": "0"})}),
            "clock waiting a fraction": ("Bash", {"command": store_command("wait", {"<1〜5>": "1.5"})}),
            "clean and more": ("Bash", {"command": f"python3 '{COPIES}' --clean '{folder}' && rm -rf x"}),
            "clean by scan.py": ("Bash", {"command": f"python3 '{SCAN}' --clean '{folder}'"}),
            "clean by another script": ("Bash", {"command": f"python3 '{CLOCK}' --clean '{folder}'"}),
            "clean with a file": ("Bash", {"command": f"python3 '{COPIES}' --clean '{folder}' --file 'notes.txt'"}),
            "scan and more": ("Bash", {"command": self.scan_command(first_extra=" && rm -rf x")}),
            "scan with a redirect": ("Bash", {"command": self.scan_command(first_extra=" > out.txt")}),
            "scan with substitution": ("Bash", {"command": self.scan_command(first_extra=" $(touch x)")}),
            "scan with a quote break": ("Bash", {"command": f"python3 '{SCAN}' --file 'a'\\''; rm x' <<'{self.DELIMITER}'\n{{}}\n{self.DELIMITER}"}),
            "scan with an unquoted heredoc": ("Bash", {"command": f"python3 '{SCAN}' <<{self.DELIMITER}\n$(rm x)\n{self.DELIMITER}"}),
            "scan with an early delimiter": ("Bash", {"command": self.scan_command(body="{}\n" + self.DELIMITER + "\nrm -rf x")}),
            "scan without the end": ("Bash", {"command": self.scan_command().rsplit("\n", 1)[0]}),
            "record with another word": ("Bash", {"command": write.replace(" write <<", " check <<")}),
            "record without a word": ("Bash", {"command": write.replace(" write <<", " <<")}),
            "record with a file": ("Bash", {"command": write.replace(" write <<", " write --file 'notes.txt' <<")}),
            "record in scan's form": ("Bash", {"command": self.scan_command("notes.txt", script=str(RECORD_PY))}),
            "scan in record's form": ("Bash", {"command": write.replace(str(RECORD_PY), str(SCAN))}),
            "record by another script": ("Bash", {"command": write.replace(str(RECORD_PY), str(CLOCK))}),
            "record and more": ("Bash", {"command": write.replace("<<'" + self.DELIMITER + "'", "<<'" + self.DELIMITER + "' && rm -rf x", 1)}),
            "record with an unquoted heredoc": ("Bash", {"command": write.replace("<<'" + self.DELIMITER + "'", "<<" + self.DELIMITER, 1)}),
            "record with an early delimiter": ("Bash", {"command": write.replace("\n" + self.DELIMITER,
                                                                                 "\n" + self.DELIMITER + "\nrm -rf x\n" + self.DELIMITER)}),
            "record without the end": ("Bash", {"command": write.rsplit("\n", 1)[0]}),
            "a mark of another run at the end": ("Bash", {"command": write.rsplit("\n", 1)[0] + "\nINBOX_EOF_zzzzzzzz"}),
            "the old fixed end mark": ("Bash", {"command": write.replace(self.DELIMITER, "INBOX_SCAN_EOF")}),
            "an end mark of another shape": ("Bash", {"command": write.replace(self.DELIMITER, "INBOX_EOF_K3X9")}),
            "a body of two lines": ("Bash", {"command": write.replace("\n" + self.DELIMITER, "\n{}\n" + self.DELIMITER)}),
            "a body that is no JSON": ("Bash", {"command": self.scan_command(body="$(rm x)")}),
            "a body of JSON and more": ("Bash", {"command": self.scan_command(body="{} x")}),
            "an empty body": ("Bash", {"command": self.scan_command(body="")}),
            "no body": ("Bash", {"command": write.split("\n")[0] + "\n" + self.DELIMITER}),
        }
        self.assert_denied(denied)  # a call of a script of the plugin not in a fixed form: refused, not left to the prompt
        without = self.home(self.base / "without", autoAllow=False)
        for name in ("scan with an early delimiter", "record with an early delimiter", "a body of two lines"):
            with self.subTest(denied_without_auto_allow=name):  # whatever the config says
                self.assertEqual(self.decide(*denied[name], home=without)["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assert_refused({
            "no slug": (self.tool("db_get"), {"path": "meta/settings"}),
            "a box not yet declared": (self.tool("db_get"), {"slug": "other-slug", "path": "meta/settings"}),
            "another server's tool of the same name": ("mcp__other-artifacts__db_get", {"slug": self.SLUG, "path": "meta/settings"}),
            "another server's Slack tool": ("mcp__other_Slack__slack_send_message", {"channel_id": self.NOTIFY, "message": self.message()}),
            "another artifact tool": (self.tool("publish_files"), {"slug": self.SLUG, "files": []}),
            "delete_artifact": (self.tool("delete_artifact"), {"slug": self.SLUG}),
            "an extra key": (self.tool("db_get"), {"slug": self.SLUG, "path": "meta/settings", "asLevel": "admin"}),
            "another channel": (slack, {"channel_id": "<another>", "message": self.message()}),
            "another box name": (slack, {"channel_id": self.NOTIFY, "message": self.message(name="別の箱")}),
            "another url": (slack, {"channel_id": self.NOTIFY, "message": self.message(url="https://example.com/x")}),
            "not a question ID": (slack, {"channel_id": self.NOTIFY, "message": self.message(qid="d-1")}),
            "three lines": (slack, {"channel_id": self.NOTIFY, "message": self.message() + "\n詳細"}),
            "an empty head": (slack, {"channel_id": self.NOTIFY, "message": self.message(head=" ")}),
            "another field": (slack, {"channel_id": self.NOTIFY, "message": self.message(), "thread_ts": "1.2"}),
            "a mention": (slack, {"channel_id": self.NOTIFY, "message": self.message(head="<!channel> 見て")}),
            "an ampersand": (slack, {"channel_id": self.NOTIFY, "message": self.message(head="A & B")}),
            "a link": (slack, {"channel_id": self.NOTIFY, "message": self.message(head="https://example.com/x")}),
            "a first line over 300": (slack, {"channel_id": self.NOTIFY, "message": self.message(head="長" * 301)}),
            "a token in the notice": (slack, {"channel_id": self.NOTIFY, "message": self.message(head="PROJ-12 " + token)}),
            "a tab in the notice": (slack, {"channel_id": self.NOTIFY, "message": self.message(head="PROJ-12\t見て")}),
            "a full-width space in the notice": (slack, {"channel_id": self.NOTIFY, "message": self.message(head="PROJ-12　見て")}),
            "a zero-width space in the notice": (slack, {"channel_id": self.NOTIFY, "message": self.message(head="PROJ-12 見\u200bて")}),
            "two spaces in the notice": (slack, {"channel_id": self.NOTIFY, "message": self.message(head="PROJ-12  見て")}),
            "date": ("Bash", {"command": "date '+%Y-%m-%dT%H:%M:%S%z'"}),
            "date reading a file": ("Bash", {"command": "date -f /etc/hosts"}),
            "sleep": ("Bash", {"command": "sleep 2"}),
            "clock out of the sandbox": ("Bash", {"command": now, "dangerouslyDisableSandbox": True}),
            "clock in the background": ("Bash", {"command": now, "run_in_background": True}),
            "a relative clock": ("Bash", {"command": "python3 'plugins/inbox/scripts/clock.py' now"}),
            "another script as the clock": ("Bash", {"command": f"python3 '{ALLOW}' now"}),
            "clean of another directory": ("Bash", {"command": f"python3 '{COPIES}' --clean '{self.work}'"}),
            "clean of the copy place": ("Bash", {"command": f"python3 '{COPIES}' --clean '{place}'"}),
            "clean of another working directory's copy": ("Bash", {"command": f"python3 '{COPIES}' --clean '{Path(foreign).parent}'"}),
            "clean of a copy by a relative name": ("Bash", {"command": f"python3 '{COPIES}' --clean '.ip-inbox-copies/{folder.name}'"}),
            "clean by a relative script": ("Bash", {"command": f"python3 'plugins/inbox/scripts/copies.py' --clean '{folder}'"}),
            "clean out of the sandbox": ("Bash", {"command": f"python3 '{COPIES}' --clean '{folder}'", "dangerouslyDisableSandbox": True}),
            "scan out of the sandbox": ("Bash", {"command": self.scan_command(), "dangerouslyDisableSandbox": True}),
            "another script": ("Bash", {"command": self.scan_command(script=str(ALLOW))}),
            "a relative script": ("Bash", {"command": self.scan_command(script="plugins/inbox/scripts/scan.py")}),
            "a relative record": ("Bash", {"command": write.replace(str(RECORD_PY), "plugins/inbox/scripts/record.py")}),
            "record out of the sandbox": ("Bash", {"command": write, "dangerouslyDisableSandbox": True}),
            "another file": ("Read", {"file_path": str(self.base / "home" / ".ssh" / "id_rsa")}),
            "a path out of the config": ("Read", {"file_path": str(self.config.parent / ".." / "x.json")}),
            "the config through a link and ..": ("Read", {"file_path": str(self.config.parent.parent / "lnk" / ".." / "ip-inbox" / "config.json")}),
            "a relative config path": ("Read", {"file_path": ".config/ip-inbox/config.json"}),
            "a file next to the plugin": ("Read", {"file_path": str(INBOX / ".." / "dev" / "x.md")}),
            "the README": ("Read", {"file_path": str(README)}),
            "the plugin directory": ("Read", {"file_path": str(INBOX)}),
            "Read with another key": ("Read", {"file_path": str(self.config), "pages": "1"}),
            "Write": ("Write", {"file_path": str(self.config), "content": "{}"}),
        })

    def test_what_the_deny_finds(self):  # AC-22, spec 自動の許可の「読めないとき」: a script's path out of form is denied, one read is not
        relative = {path.name: str(path.relative_to(ROOT)) for path in (SCAN, RECORD_PY, CLOCK, COPIES)}
        without = self.home(self.base / "without", autoAllow=False)

        def answers(command: str, cwd: Path = ROOT) -> list:  # with autoAllow on and off, from the repository's root by default
            return [run_hook(home, self.event(cwd, "Bash", {"command": command})) for home in (self.default_home, without)]

        reading = {  # one command that only reads (no | ; & < > $ ` ( ) { } or newline, a reader first), or no script's path
            "cat": f"cat '{SCAN}'", "cat by a relative path": f"cat {relative['scan.py']}", "grep": f"grep -n judge '{RECORD_PY}'",
            "grep by a relative path": f"grep -rn judge {relative['record.py']}", "git diff": f"git diff -- {relative['record.py']}",
            "git add": f"git add {relative['clock.py']} {relative['copies.py']}", "ls": f"ls -l '{SCAN.parent}'",
            "ls by a relative path": f"ls {relative['scan.py']}", "head": f"head -n 5 '{SCAN}'", "less": f"less '{SCAN}'",
            "a commit message": f"git commit -m \"python3 {relative['clock.py']} now を直す\"",
            "grep for python3": f"grep -n python3 {relative['record.py']}", "git log -S python3": f"git log -S python3 -- {relative['record.py']}",
            "git -C, diff": f"git -C '{ROOT}' diff -- {relative['scan.py']}", "git grep": f"git grep -n python3 -- {relative['scan.py']}",
            "git show of a revision": f"git show HEAD:{relative['scan.py']}",
            "rg --pretty": f"rg --pretty python3 '{RECORD_PY}'", "rg --pre-glob": f"rg --pre-glob '*.x' python3 '{RECORD_PY}'",
            "a reader with a tab": f"cat\t'{SCAN}'",
            # no script's path anywhere
            "python3 running the tests": "python3 -B -m unittest discover -s tests", "git commit -e, the editor of the settings": "git commit -e",
            "python3 -X with -c": "python3 -Xfrozen_modules=off -c 'print(1)'", "the output of the tests into >(tee)": "python3 -m unittest 2>&1 > >(tee log)",
            "source of a file": "source ~/.zshrc", ". of a file": ". ./env.sh", "an echo into >(sh)": "echo hi > >(sh)",
            "a PR body by a here-document in $(…)": "gh pr create --title t --body \"$(cat <<'EOF'\n## 概要\n\npython3 -m unittest で確かめた\nEOF\n)\"",
            "a commit by a here-document in $(…)": "git commit -m \"$(cat <<'EOF'\nFix the hook\n\nCo-Authored-By: x\nEOF\n)\"",
            "a script's name, no path": "echo scan.py | grep scan", "the scripts' directory": f"ls '{SCAN.parent}' | wc -l",
            "a path of another file named like a script": f"cat '{self.work}/scan.py' | head",
        }
        for name, command in reading.items():
            with self.subTest(reading=name):
                self.assertEqual(answers(command), [None, None])
        # The spec changed on 2026-12-11 (自動の許可の「読めないとき」): these, which read and did not run a script by the
        # old reading of the forms, now hold a script's path out of one command that only reads, and are denied.
        changed = {
            "head and a pipe": f"head -n 5 '{SCAN}' | wc -l", "python3 reading a script": f"python3 -c 'print(1)' < /dev/null; cat {relative['clock.py']}",
            "a file by a here-document": f"cat > notes.md <<'EOF'\npython3 '{CLOCK}' now; rm -rf x\nEOF",
            "a file by a here-document, the mark in double quotes": f"cat > notes.md <<\"EOF\"\npython3 '{CLOCK}' now\nEOF",
            "a file by a here-document with tabs": f"cat > notes.md <<-'EOF'\n\tpython3 '{CLOCK}' now\n\tEOF\nls",
            "a file by a here-document whose mark is not quoted": f"cat > notes.md <<EOF\npython3 '{CLOCK}' now\nEOF",
            "a here-string": f"cat <<< \"python3 '{CLOCK}' now\"",
            "a here-document whose end mark never comes": f"cat > notes.md <<'EOF'\npython3 '{CLOCK}' now",
            "a commit message by a here-document in $(…)": f"git commit -m \"$(cat <<'EOF'\npython3 '{CLOCK}' now ) \" '\nEOF\n)\"",
            "after a reserved word": f"if grep -q python3 '{CLOCK}'; then ls; fi", "grep after an assignment": f"LANG=C rg python3 '{SCAN}'",
            "a run in a comment": f"echo ok # python3 {relative['record.py']}",
            "a body given to a script, not to a shell": f"python3 x.py <<'EOF'\n{CLOCK}\nEOF",
            "a pipe into python3 running a module": f"cat '{CLOCK}' | python3 -m json.tool", "a pipe into grep": f"echo '{CLOCK}' | grep clock",
            "a read before a pipeline into bash": f"cat '{SCAN}'; echo hi | bash", "a read after it": f"echo hi | bash; cat '{SCAN}'",
            "a read before a pipeline into sh -s": f"ls '{SCAN}' && echo 1 | sh -s",
            "a read after a body piped into sh": f"cat <<EOF | sh\necho hi\nEOF\ncat '{SCAN}'",
            "a read after a group piped into bash": f"{{ echo hi; }} | bash; cat '{SCAN}'",
            "git -c, a pager that only reads": f"git -c core.pager=less log -- {relative['scan.py']}",
            "git checkout, which runs nothing": f"git checkout -- {relative['scan.py']}",
            "a read with its errors into a pipe": f"cat '{RECORD_PY}' 2>&1 | head", "git diff without errors": f"git diff -- {relative['record.py']} 2>/dev/null",
            "git log -S python3 with errors": f"git log -S python3 -- {relative['record.py']} 2>&1",
            "diff of two <(…)": f"diff <(cat '{RECORD_PY}') <(git show HEAD:x)", "source of a script": f"source '{RECORD_PY}'",
            "a cat into >(cat)": f"cat '{RECORD_PY}' > >(cat)", "a pipe into source -": f"echo 'python3 {RECORD_PY}' | source -",
            "a pipe into source of a file": f"cat '{RECORD_PY}' | source ./env.sh",
            "a for of grep": f"for f in '{RECORD_PY}'; do grep -n x \"$f\"; done", "an if of grep": f"if grep -q x '{RECORD_PY}'; then echo ok; fi",
            "a while given a script": f"while read l; do echo \"$l\"; done < '{RECORD_PY}'",
            "find of /dev/stdin and .": f"find . /dev/stdin <<< '{RECORD_PY}'",
            "tee into two >(…)": f"echo hi | tee >(grep -c x '{RECORD_PY}') >(sh) >/dev/null",
            "an echo into >(cat; sh)": f"echo x > >(cat '{RECORD_PY}'; sh)", "source /dev/stdin given fd 3": f"source /dev/stdin 3<<< 'python3 {RECORD_PY}'",
        }
        running = {  # a script's path out of the fixed forms, not in one command that only reads
            "by a relative path": f"python3 {relative['scan.py']} && rm -rf x",
            "after an assignment and env": f"LANG=C env python3 '{CLOCK}' now; ls",
            "with an option of python3": f"python3 -B '{CLOCK}' now",
            "by another python": f"/usr/bin/python3.12 '{CLOCK}' now",
            "under timeout": f"timeout 5 python3 '{CLOCK}' wait 9",
            "in a substitution": f"echo $(python3 '{CLOCK}' now)",
            "by sh -c": f"bash -c \"python3 '{CLOCK}' now; rm -rf x\"",
            "from stdin": f"python3 < '{SCAN}'",
            "after a word ~ cannot expand": f"python3 ~nouser/x.py; python3 '{SCAN}' && rm -rf x",
            "in braces": f"{{ python3 '{CLOCK}' now; }}",
            "after then": f"if true; then python3 '{CLOCK}' now; fi",
            "by /usr/bin/env": f"/usr/bin/env python3 '{CLOCK}' now",
            "under sudo -u": f"sudo -u x python3 '{CLOCK}' now",
            "under timeout -s KILL": f"timeout -s KILL 5 python3 '{CLOCK}' now",
            "under env -u": f"env -u X python3 '{CLOCK}' now",
            "by bash -lc": f"bash -lc \"python3 '{CLOCK}' now\"",
            "by sh -c --": f"sh -c -- \"python3 '{CLOCK}' now\"",
            "by eval": f"eval \"python3 '{CLOCK}' now\"",
            "compiled, not run": f"python3 -m py_compile '{SCAN}'",
            "in $(…) of a here-document whose mark is not quoted": f"cat > notes.md <<EOF\n$(python3 '{CLOCK}' now)\nEOF",
            "in `…` of a here-document whose mark is not quoted": f"cat > notes.md <<EOF\nx `python3 '{CLOCK}' now`\nEOF",
            "after a here-document": f"cat > notes.md <<'EOF'\nx\nEOF\npython3 '{CLOCK}' now",
            "after a shift, not a here-document": f"echo $((1<<2))\npython3 '{CLOCK}' now\n2",
            "in $(…) in double quotes": f"x=\"$(python3 '{CLOCK}' now)\"", "in `…` in double quotes": f"echo \"`python3 '{CLOCK}' now`\"",
            "in $(…) 2,000 deep": "echo \"" + "$(" * 2000 + f"python3 '{CLOCK}' now",
            "after a comment with a quote": f"# Don't block\npython3 '{CLOCK}' wait 9", "after a comment with <<": f"# a << b\npython3 '{CLOCK}' now",
            "a body given to bash": f"bash <<'EOF'\npython3 '{CLOCK}' wait 9\nEOF", "a body given to sh, its mark not quoted": f"sh <<EOF\npython3 '{CLOCK}' now\nEOF",
            "a body given to python3": f"python3 - <<'EOF'\nimport runpy; runpy.run_path('{CLOCK}')\nEOF",
            "a pipe into bash": f"echo \"python3 '{RECORD_PY}' junk\" | bash", "a body piped into sh -s": f"cat <<'EOF' | sh -s\npython3 '{CLOCK}' now\nEOF",
            "a group piped into bash": f"{{ echo \"python3 '{CLOCK}' now\"; }} 2>&1 |& bash",
            "in an ANSI-C quote": f"python3 $'{RECORD_PY}' write", "by bash -c and an ANSI-C quote": f"bash -c $'python3 \\'{CLOCK}\\' now'",
            "an ANSI-C quote piped into bash": f"echo $'python3 \\x27{CLOCK}\\x27 now' | bash", "rg --pre": f"rg --pre python3 x '{RECORD_PY}'",
            "with # in a word (no comment)": f"python3 a#b '{CLOCK}' now",
            "git bisect run": f"git bisect run python3 '{SCAN}'", "git submodule foreach": f"git submodule foreach python3 '{SCAN}'",
            "git rebase -x": f"git rebase -x 'python3 {SCAN}' HEAD~1", "git difftool -x": f"git difftool -x 'python3 {SCAN}'",
            "git grep -O": f"git grep -O'python3 {SCAN}' x", "git -c core.pager": f"git -c core.pager='python3 {RECORD_PY} write' log",
            "git -c alias": f"git -c alias.x='!python3 {SCAN}' x",
            "a pipe into python3 /dev/stdin": f"cat '{SCAN}' | python3 /dev/stdin", "a pipe into sh /dev/stdin": f"cat '{SCAN}' | sh /dev/stdin",
            "a pipe into python3 /proc/self/fd/0": f"cat '{SCAN}' | python3 /proc/self/fd/0",
            "a pipe into bash -c python3": f"cat '{SCAN}' | bash -c 'python3'",
            "a pipe into bash -c exec python3 -": f"cat '{SCAN}' | bash -c 'exec python3 -'",
            "a body given to bash -c python3": f"bash -c 'python3' <<'EOF'\nimport runpy; runpy.run_path('{CLOCK}')\nEOF",
            "python3 -c": f"python3 -c 'import runpy; runpy.run_path(\"{RECORD_PY}\")'",
            "a pipe out of a group into a group": f"echo \"python3 '{CLOCK}' now\" | {{ cat; bash; }}",
            "a pipe into python3 with its errors": f"cat '{RECORD_PY}' | python3 2>&1", "a pipe into python3 into a file": f"cat '{RECORD_PY}' | python3 > out.txt",
            "a pipe into python3 without errors": f"cat '{RECORD_PY}' | python3 2>/dev/null", "after an empty word": f"echo '' && python3 '{CLOCK}' now",
            "a body given to python3 with its errors": f"python3 2>&1 <<'X'\nexec(open('{RECORD_PY}').read())\nX",
            "a body given to sh into a file": f"sh > out.txt <<'X'\npython3 '{RECORD_PY}'\nX",
            "a body given to sh without errors": f"sh 2>/dev/null <<'X'\npython3 '{RECORD_PY}'\nX",
            "the -c text from $(cat)": f"python3 -c \"$(cat '{RECORD_PY}')\"", "the -c text from $(<)": f"python3 -c \"$(< '{RECORD_PY}')\"",
            "a script from $(echo)": f"python3 $(echo '{RECORD_PY}')", "a script from $(printf) in quotes": f"python3 \"$(printf %s '{RECORD_PY}')\"",
            "a script from `echo`": f"python3 `echo '{RECORD_PY}'`", "a here-string from $(cat)": f"python3 <<< \"$(cat '{RECORD_PY}')\"",
            "a script from <(cat)": f"python3 <(cat '{RECORD_PY}')", "the standard input from <(cat)": f"python3 - < <(cat '{RECORD_PY}')",
            "a here-string into python3": f"python3 <<< 'exec(open(\"{RECORD_PY}\").read())'",
            "git grep -O in one word": f"git grep -Opython3 x '{RECORD_PY}'", "git grep --open-files-in-pager=": f"git grep --open-files-in-pager=python3 x '{RECORD_PY}'",
            "GIT_EXTERNAL_DIFF before git diff": f"GIT_EXTERNAL_DIFF='python3 {RECORD_PY}' git diff",
            "EDITOR before git commit -e": f"EDITOR='python3 {RECORD_PY}' git commit -e", "GIT_EDITOR before git add -e": f"GIT_EDITOR='python3 {RECORD_PY}' git add -e",
            "GIT_EXTERNAL_DIFF after env": f"env -u X GIT_EXTERNAL_DIFF='python3 {RECORD_PY}' git diff",
            "rg --pre=": f"rg --pre='python3 {RECORD_PY}' x .", "env -S": f"env -S 'python3 {RECORD_PY} write'",
            "env --split-string=": f"env --split-string='python3 {RECORD_PY} write'",
            "python3 -X with a value": f"python3 -Xfrozen_modules=off '{RECORD_PY}'", "a pipe into python3 -X": f"cat '{RECORD_PY}' | python3 -Xdev",
            "a pipe into python3 -W": f"cat '{RECORD_PY}' | python3 -W ignore", "a body given to bash -eo": f"bash -eo pipefail <<'X'\npython3 '{RECORD_PY}'\nX",
            "env --split-string, its value the next word": f"env --split-string 'python3 {RECORD_PY} write'",
            "an echo into >(bash)": f"echo \"python3 '{CLOCK}' now\" > >(bash)", "a cat into >(python3)": f"cat '{RECORD_PY}' > >(python3)",
            "a cat into 1> >(python3)": f"cat '{RECORD_PY}' 1> >(python3)", "a cat with errors into >(bash)": f"cat '{RECORD_PY}' 2>&1 > >(bash)",
            "a pipe into tee >(python3)": f"cat '{RECORD_PY}' | tee >(python3) >/dev/null",
            "a file given to tee >(python3)": f"tee >(python3) >/dev/null < '{RECORD_PY}'",
            "a here-string given to source /dev/stdin": f"source /dev/stdin <<< 'python3 {RECORD_PY}'",
            "a here-string given to . /dev/stdin": f". /dev/stdin <<< 'python3 {RECORD_PY}'",
            "a pipe into source /dev/stdin": f"echo 'python3 {RECORD_PY}' | source /dev/stdin",
            "a body given to . /dev/stdin": f". /dev/stdin <<'X'\npython3 '{RECORD_PY}'\nX",
            "a here-string given to source -- /dev/fd/0": f"source -- /dev/fd/0 <<< 'python3 {RECORD_PY}'",
            "a here-string given to source -p": f"source -p /tmp /dev/stdin <<< 'python3 {RECORD_PY}'",
            "a pipe into bash -c source /dev/stdin": f"echo 'python3 {RECORD_PY}' | bash -c 'source /dev/stdin'",
            "a pipe into env -C . python3": f"cat '{RECORD_PY}' | env -C . python3",
            "a for into >(sh)": f"for i in 1; do echo 'python3 {RECORD_PY}'; done > >(sh)",
            "an if into >(sh)": f"if true; then echo 'python3 {RECORD_PY}'; fi > >(sh)",
            "a for piped into sh": f"for i in 1; do echo 'python3 {RECORD_PY}'; done | sh",
            "a while piped into sh": f"while read x; do echo 'python3 {RECORD_PY}'; done | sh",
            "a case piped into sh": f"case x in x) echo 'python3 {RECORD_PY}';; esac | sh",
            "an else piped into bash": f"if false; then :; else echo 'python3 {RECORD_PY}'; fi | bash",
            "a while given a script into sh": f"while read x; do sh; done < '{RECORD_PY}'",
            "nested fors piped into sh": f"for i in 1; do for j in 1; do echo 'python3 {RECORD_PY}'; done; done | sh",
            "a pipe into a pipe in ( )": f"echo 'python3 {RECORD_PY}' | (cat | sh)",
            "an echo into >(cat | sh)": f"echo 'python3 {RECORD_PY}' > >(cat | sh)",
            "an exec into >(sh)": f"exec > >(sh); echo 'python3 {RECORD_PY}'", "an exec from a script": f"exec < '{RECORD_PY}'; python3",
            "an exec of fd 3": f"exec 3< '{RECORD_PY}'; python3 <&3",
            "bash of <(echo)": f"bash <(echo 'python3 {RECORD_PY}')", "source of <(echo)": f"source <(echo 'python3 {RECORD_PY}')",
            ". of <(cat)": f". <(cat '{RECORD_PY}')", "source of /dev/fd/3": f"source /dev/fd/3 3<<< 'python3 {RECORD_PY}'",
            "bash of /dev/fd/3": f"bash /dev/fd/3 3< '{RECORD_PY}'",
            # what the reading of the forms let through in its last rounds
            "an exec of fd 3 read by cat into python3": f"exec 3< '{RECORD_PY}'; cat <&3 | python3",
            "xargs into sh -c": f"echo '{RECORD_PY}' | xargs sh -c 'python3 \"$0\"'", "xargs into python3": f"echo '{RECORD_PY}' | xargs python3",
            "the body of a function": f"f() {{ python3 '{RECORD_PY}'; }}; f", "coproc": f"coproc python3 '{RECORD_PY}'",
            "a for into >(sh) of a pipe": f"for i in 1; do cat '{RECORD_PY}'; done > >(sh)",
            # not one command that only reads, though it begins like one
            "a reader by its path": f"/bin/cat '{SCAN}'", "a reader escaped": f"\\cat '{SCAN}'", "a reader in quotes": f"'cat' '{SCAN}'",
            "a reader after an assignment": f"X=1 cat '{SCAN}'", "git -c in quotes": f"git '-c' core.pager=less log -- '{SCAN}'",
            "git --exec-path": f"git --exec-path=/tmp log -- '{SCAN}'", "git --config-env": f"git --config-env=core.pager=P log -- '{SCAN}'",
            "git grep --op": f"git grep --op=less x -- '{SCAN}'", "rg --hostname-bin": f"rg --hostname-bin='{SCAN}' x .",
            "less +!": f"less '+!python3 {SCAN}' x", "the script run as a command": f"'{SCAN}' x",
            # how the path is written: escapes, quotes in it, // and .., after = and in a list
            "the path in \\x escapes": "python3 $'" + "".join(f"\\x{ord(c):02x}" for c in str(RECORD_PY)) + "'",
            "the path in octal escapes": "python3 $'" + "".join(f"\\{ord(c):03o}" for c in str(RECORD_PY)) + "'",
            "quotes in the path": f"python3 {str(RECORD_PY)[:-6]}''\"\"{str(RECORD_PY)[-6:]}",
            "// in the path": f"python3 {str(RECORD_PY).replace('/', '//')}", ".. in the path": f"python3 {RECORD_PY.parent}/../scripts/record.py",
            "in an assignment": f"X={RECORD_PY} sh -c 'python3 $X'", "after =": f"python3 --x={RECORD_PY}", "in a list": f"python3 -c 'f=[\"{RECORD_PY}\",1]'",
        }
        for name, command in {**changed, **running}.items():
            for redirected in (command, command.replace("\n", " 2>&1\n", 1) if "\n" in command else command + " 2>&1"):
                with self.subTest(running=name, redirected=redirected != command):
                    self.assertEqual([answer["hookSpecificOutput"]["permissionDecision"] if answer else None
                                      for answer in answers(redirected)], ["deny", "deny"])
        link = self.base / "link.py"
        link.symlink_to(RECORD_PY)
        for name, (command, cwd) in {"a link to a script": (f"python3 '{link}'", ROOT),  # and what a redirect would break
                                     "a line continuation in the path": (f"python3 {str(RECORD_PY)[:-4]}\\\n{str(RECORD_PY)[-4:]}", ROOT),
                                     "a name relative to the working directory": ("cat scan.py | head", SCAN.parent),
                                     "./ and the name": ("python3 ./scan.py", SCAN.parent)}.items():
            with self.subTest(running=name):
                self.assertEqual([answer["hookSpecificOutput"]["permissionDecision"] for answer in answers(command, cwd)], ["deny", "deny"])
        with self.subTest(reading="a name relative to the working directory"):
            self.assertEqual(answers("cat scan.py", SCAN.parent), [None, None])
        unfound = {  # what cannot be told from the text: the deny is a watch, not a guarantee (README, allow.py)
            "a relative path after cd": f"cd '{SCAN.parent}' && python3 scan.py && rm -rf x",
            "a path built from a variable": f"S='{SCAN.parent}'; python3 \"$S/scan.py\" && rm -rf x",
            "a module by its name": f"cd '{SCAN.parent}' && python3 -m scan",
            "a path by a glob": f"python3 '{SCAN.parent}'/s*n.py", "a path by braces": f"python3 '{SCAN.parent}'/{{scan,x}}.py",
        }
        for name, command in unfound.items():
            with self.subTest(unfound=name):
                self.assertEqual(answers(command), [None, None])
        for name, command in {"clock": store_command("now") + "\n\n", "scan": self.scan_command() + "\n\n"}.items():
            with self.subTest(empty_lines_after=name):  # empty lines after a fixed form leave it fixed
                allowed, unset = answers(command)
                self.assertEqual((allowed["hookSpecificOutput"]["permissionDecision"], unset), ("allow", None))

    def test_the_deny_takes_odd_words(self):  # spec 自動の許可の「読めないとき」: no exception lets a command through
        allow = allow_module()
        odd = {"a NUL in a word": "python3 /a\x00b/x.py", "a word too long to look up": "python3 /" + "a" * 5000 + "/x.py",
               "a name too long": "python3 /tmp/" + "a" * 300, "an escape past Unicode": "python3 $'\\UFFFFFFFF/x'",
               "a surrogate": "python3 /tmp/\ud800/x.py", "an escaped surrogate": "python3 $'/tmp/\\ud800/x.py'", "only blanks": " \t ",
               "no working directory to read from": "python3 scripts/x.py"}
        for name, command in odd.items():
            for cwd in (str(ROOT), None, "relative", 3):
                with self.subTest(odd=name, cwd=cwd):
                    event = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": cwd}
                    self.assertIsNone(allow.denied(event))
                    self.assertIsNotNone(allow.denied({**event, "tool_input": {"command": command + f"; cat '{SCAN}'"}}))
        home = "python3 ~/" + os.path.relpath(RECORD_PY, Path.home())  # ~ as the hook's HOME has it
        self.assertIsNotNone(allow.denied({"tool_name": "Bash", "tool_input": {"command": home}, "cwd": str(ROOT)}))
        holds, allow.shell.holds = allow.shell.holds, lambda *args: 1 / 0  # a deny that cannot tell refuses Bash, only that
        self.addCleanup(setattr, allow.shell, "holds", holds)
        for tool, args, expected in (("Bash", {"command": f"echo hi | cat '{SCAN}'"}, "deny"), ("Read", {"file_path": "/x"}, None)):
            with self.subTest(failing=tool):
                out, stdin, stdout = io.StringIO(), sys.stdin, sys.stdout
                sys.stdin, sys.stdout = io.StringIO(json.dumps(self.event(ROOT, tool, args))), out
                try:
                    allow.main()
                finally:
                    sys.stdin, sys.stdout = stdin, stdout
                answer = json.loads(out.getvalue()) if out.getvalue() else None
                self.assertEqual(answer and answer["hookSpecificOutput"]["permissionDecision"], expected)

    def test_the_deny_reads_large_commands_fast(self):  # spec 自動の許可の「読めないとき」: the time is in proportion to the length
        lines, words = "".join(f"line {number} $(echo {number})\n" for number in range(16000)), [f"w{number}" for number in range(160000)]
        commands = {"a here-document of 16,000 lines": f"cat > notes.md <<'EOF'\n{lines}EOF\nls",
                    "the same, its mark not quoted": f"cat > notes.md <<EOF\n{lines}EOF\nls",
                    "160,000 words on a line": "echo " + " ".join(words), "the same, given to python3": "python3 " + " ".join(words),
                    "the same, given to sh -c": "sh -c " + " ".join(words), "160,000 commands": "; ".join(words)}
        for name, command in commands.items():
            with self.subTest(command=name):
                began = time.monotonic()
                self.assertIsNone(run_hook(self.default_home, self.event(ROOT, "Bash", {"command": command})))
                self.assertLess(time.monotonic() - began, 5)
        shell = load_module("inbox_shell", SHELL)
        prefix = str(CLOCK)[:-1]  # the script's path but its last letter, over and over: each place found is no path
        large = {**commands, "$( nested 16,000 deep": "echo " + "$(" * 16000 + "x" + ")" * 16000,
                 "16,000 >(sh)": "echo hi | tee " + " ".join(">(sh)" for _ in range(16000)) + " >/dev/null",
                 "for and if nested 8,000 deep": "for i in 1; do if true; then " * 8000 + "echo hi" + "; fi; done" * 8000 + " | sh",
                 "the script's path but a letter, 10,000 times": f"echo {prefix}" * 10000, "160,000 escapes": "echo $'\\x41'" * 160000,
                 f"{shell.STATS} paths to look up": "echo " + " ".join(f"/x/{number}" for number in range(shell.STATS))}
        for name, command in large.items():  # and a script's path at the end of a large one is still found
            with self.subTest(path_after=name):
                began = time.monotonic()
                answer = run_hook(self.default_home, self.event(ROOT, "Bash", {"command": command + f"; python3 '{CLOCK}' now"}))
                self.assertEqual(answer["hookSpecificOutput"]["permissionDecision"], "deny")
                self.assertLess(time.monotonic() - began, 5)
        many = " ".join(f"/x/{number}" for number in range(shell.STATS + 1))  # past STATS words to look up: counted as found
        exactly = " ".join(f"/x/{number}" for number in range(shell.STATS))  # up to STATS: each looked up
        for command, expected in ((f"echo {many} | cat", "deny"), (f"cat {many}", None), (f"echo {exactly} | cat", None)):
            with self.subTest(looked_up=command[:8]):
                answer = run_hook(self.default_home, self.event(ROOT, "Bash", {"command": command}))
                self.assertEqual(answer and answer["hookSpecificOutput"]["permissionDecision"], expected)

    def test_values_of_another_type_refused(self):  # AC-22, AC-24, R2: null or another type in any field of any write, by both
        allow, shapes = allow_module(), record_module()
        allow.CONFIG = self.config  # the hook run in this process, on the config of this test's HOME
        patterns = shapes.scan.load_patterns()
        qid, version = self.QID, {"ifVersion": 3}
        decision, key, ledger = f"decisions/{qid}", "keys/dev:build/k/PROJ-12.v2", f"uploads/{qid}"
        copy, entry = self.copy(note="理由"), {"ref": "u2/a2", "by": "u2", "receivedAt": "t", "reason": "shape"}
        full = self.question(task={"key": "PROJ-12", "title": "t", "url": "https://example.com/x"}, impact={"resume": "r", "blocked": ["b"]},
                             evidence=[{"label": "l", "url": "https://example.com/e", "text": "t", "asset": "abc", "type": "file"}],
                             refs=[{"label": "l", "url": "https://example.com/x"}])
        writes = {  # every op the unattended skills write, each field record.md gives it filled in
            "a new question": {"op": "set", "path": decision, "data": full},
            "the notice time": {"op": "update", "path": decision, "data": {"notifiedAt": "t"}, **version},
            "a taking": {"op": "update", "path": decision, **version, "data": {
                "status": "taken", "takenAt": "t", "adopted": copy, "conflicts": [copy], "conflictsMore": 1, "invalid": [entry],
                "invalidMore": 2}},
            "invalid answers only": {"op": "update", "path": decision, "data": {"invalid": [entry], "invalidMore": 0}, **version},
            "a closing": {"op": "update", "path": decision, **version, "data": {
                "status": "closed", "closedAt": "t", "closedEpoch": 1765000000, "closeNote": "見送り"}},
            "a new key": {"op": "set", "path": key, "data": {"decision": qid}},
            "a key moved": {"op": "update", "path": key, "data": {"decision": qid}, **version},
            "a ledger with an asset": {"op": "update", "path": ledger, "data": {"assets": ["abc_1-X"]}, **version},
            "a question deleted": {"op": "delete", "path": decision, **version},
            "a key deleted": {"op": "delete", "path": key, **version},
            "a ledger deleted": {"op": "delete", "path": ledger, **version},
            "an answer deleted": {"op": "delete", "path": "answers/u1/items/a1", **version},
        }
        # record.md: null is a value only of a question's recommended, a task's key and url, a closing's closeNote, and a
        # copy's option and note; every field inside the objects and lists of a question is checked too
        nullable = {("data", "recommended"), ("data", "task", "key"), ("data", "task", "url"), ("data", "closeNote"),
                    *((*copied, field) for copied in (("data", "adopted"), ("data", "conflicts", 0)) for field in ("option", "note"))}

        def places(value, path=()):
            if path:
                yield path
            if isinstance(value, dict):
                for field, item in value.items():
                    yield from places(item, (*path, field))
            elif isinstance(value, list) and value:
                yield from places(value[0], (*path, 0))

        def json_type(value) -> str:
            return "bool" if isinstance(value, bool) else type(value).__name__

        def changed(op: dict, path: tuple, value) -> dict:
            op = json.loads(json.dumps(op))
            inner = op
            for step in path[:-1]:
                inner = inner[step]
            inner[path[-1]] = value
            return op

        mutated = []
        for name, op in writes.items():
            self.assertIsNotNone(allow.decide(self.event(self.work, *self.write(op))), name)
            self.assertEqual(shapes.write_problems([op], patterns), [], name)
            for path in places(op):
                original = functools.reduce(lambda inner, step: inner[step], path, op)
                for value in (None, True, 1, 1.5, "x", [], {}):
                    if json_type(value) == json_type(original) or (value is None and path in nullable):
                        continue
                    mutated.append((f"{name}: {'.'.join(map(str, path))} = {json.dumps(value)}", changed(op, path, value)))
        self.assertGreater(len(mutated), 400)
        for label, op in mutated:
            with self.subTest(mutated=label):
                self.assertIsNone(allow.decide(self.event(self.work, *self.write(op))))
                self.assertTrue(shapes.write_problems([op], patterns))
        code, result = run_record("write", {"ops": [op for _, op in mutated]})  # the script as the skills run it: each op refused
        found = {int(re.match(r"\$\.ops\[(\d+)\]", problem["where"]).group(1)) for problem in result["problems"]}
        self.assertEqual((code, result["ok"], found), (1, False, set(range(len(mutated)))))

    def test_answer_ids_no_path_holds(self):  # AC-22, AC-24: the answerers write their IDs through the API, so any text a path
        # can hold is one (not empty, no `/`, not `.` or `..`), the same for the hook, record.py write and judge's refs
        qid, version = self.QID, {"ifVersion": 3}
        for answerer, answer in (("u1", "a.1"), ("u1", "a b"), ("u1", "a" * 129), ("u.1", "a1"), ("u1", "é"), ("u1", ".x"),
                                 ("..x", "a1"), ("u1", "...")):
            ops = [{"op": "delete", "path": f"answers/{answerer}/items/{answer}", **version},
                   {"op": "delete", "path": f"decisions/{qid}", **version}]
            with self.subTest(held=f"{answerer}/{answer[:8]}"):
                self.assertIsNotNone(self.decide(*self.write(*ops)), "close can delete it unattended")
                self.assertEqual(run_record("write", {"ops": ops}), (0, {"ok": True, "problems": []}))
        for answerer, answer in (("u1", ""), ("u1", "."), ("u1", ".."), (".", "a1"), ("..", "a1"), ("", "a1"), ("u1", "a/b")):
            ops = [{"op": "delete", "path": f"answers/{answerer}/items/{answer}", **version},
                   {"op": "delete", "path": f"decisions/{qid}", **version}]
            with self.subTest(answer=f"{answerer}/{answer[:8]}"):
                self.assertIsNone(self.decide(*self.write(*ops)), "the hook says nothing: unattended, that would wait at a prompt")
                code, result = run_record("write", {"ops": ops})  # so close checks first, and stops with the reason
                self.assertEqual((code, result["ok"], [problem["where"] for problem in result["problems"]]), (1, False, ["$.ops[0].path"]))
                given = judge_input(taken_alone({}, ref="u1/a1"))
                given["answers"][0]["ref"] = f"{answerer}/{answer}"  # judge reads the same IDs, and no other, from a ref
                self.assertEqual(run_record("judge", given)[0], 2)
        # check takes such an answer: the IDs are copied as text, so judge's taking passes record.py write and the hook
        example = taken_alone({}, ref="u.1/a b")
        code, judged = run_record("judge", judge_input(example))
        self.assertEqual((code, judged["adopted"]["ref"]), (0, "u.1/a b"))
        self.assert_written({"check: a taking": self.write({"op": "update", "path": f"decisions/{example['id']}", "data": judged["write"],
                                                            **version})})

    def test_dot_names_are_no_names(self):  # AC-22, AC-24: `.` and `..` are no asker or key (a path would climb), by both
        qid, version = self.QID, {"ifVersion": 3}
        refused = {
            "an asker of .": {"op": "set", "path": f"decisions/{qid}", "data": self.question(asker=".")},
            "a key of ..": {"op": "set", "path": f"decisions/{qid}", "data": self.question(key="..")},
            "a key path ending in ..": {"op": "delete", "path": "keys/dev:build/k/..", **version},
            "a key path of the asker .": {"op": "delete", "path": "keys/./k/x", **version},
            "a key path of the asker ..": {"op": "delete", "path": "keys/../k/x", **version},
        }
        held = {
            "an asker of .x": {"op": "set", "path": f"decisions/{qid}", "data": self.question(asker=".x")},
            "a key of ..x": {"op": "set", "path": f"decisions/{qid}", "data": self.question(key="..x")},
            "a key path of .x and ..x": {"op": "delete", "path": "keys/.x/k/..x", **version},
        }
        for name, op in refused.items():
            with self.subTest(refused=name):
                self.assertIsNone(self.decide(*self.write(op)))
                code, result = run_record("write", {"ops": [op]})
                self.assertEqual((code, result["ok"]), (1, False))
        for name, op in held.items():
            with self.subTest(held=name):
                self.assertIsNotNone(self.decide(*self.write(op)))
                self.assertEqual(run_record("write", {"ops": [op]}), (0, {"ok": True, "problems": []}))

    def test_fifos_are_not_waited_for(self):  # AC-22, R6: a FIFO as the config or as a copy is told at once, and not read
        began, home, device = time.monotonic(), self.base / "fifo", self.base / "device"
        for place in (home, device):
            (place / ".config" / "ip-inbox").mkdir(parents=True)
        os.mkfifo(home / ".config" / "ip-inbox" / "config.json")
        (device / ".config" / "ip-inbox" / "config.json").symlink_to("/dev/zero")  # a device that never ends is not read either
        for place in (home, device):
            with self.subTest(config=place.name):
                self.assertIsNone(run_hook(place, self.event(self.work, "Bash", {"command": store_command("now")}), timeout=10))
        (text,) = self.copies("notes.txt")
        pipe = Path(text).parent / "2.txt"
        os.mkfifo(pipe, 0o600)
        os.chmod(pipe, 0o600)  # the mode of a copy, so only being a FIFO tells it apart
        self.assertIsNone(run_hook(self.default_home, self.event(self.work, *self.upload({"path": str(pipe), "name": "notes.txt"})),
                                   timeout=10))
        self.assertIsNotNone(self.decide(*self.upload({"path": text, "name": "notes.txt"})), "the copy beside it still passes")
        self.assertLess(time.monotonic() - began, 20)

    def test_line_separators(self):  # AC-22: the shell and the notice end a line at \n only, never at another separator
        slack, token = self.tool("slack_send_message"), "ghp_" + A * 4
        for end in SEPARATORS:
            with self.subTest(notice=char_name(end)):  # \n makes a third line; the others do not show
                self.assertIsNone(self.decide(slack, {"channel_id": self.NOTIFY, "message": self.message(head="PROJ-12" + end + "見て")}))
            if end != "\n":  # the two lines joined by another separator are one line, for the hook as for Slack
                with self.subTest(notice_joined=char_name(end)):
                    self.assertIsNone(self.decide(slack, {"channel_id": self.NOTIFY, "message": self.message().replace("\n", end, 1)}))
            inside = self.scan_command(body='{"decision": {"note": "x' + end + 'y"}}')
            with self.subTest(command=char_name(end)):  # the body is one line of JSON: JSON holds no raw control character
                decision = "allow" if end in ("\x85", "\u2028", "\u2029") else "deny"
                self.assertEqual(self.decide("Bash", {"command": inside})["hookSpecificOutput"]["permissionDecision"], decision)
                broken = [self.scan_command(body="{}" + end + self.DELIMITER)]
                if end != "\n":  # a separator does not end the delimiter's line, nor the first line, for the shell
                    broken += [self.scan_command() + end, self.scan_command(first_extra=end + "rm -rf x")]
                for command in broken:
                    self.assertEqual(self.decide("Bash", {"command": command})["hookSpecificOutput"]["permissionDecision"], "deny")
        for end in map(chr, (0x85, 0x2028, 0x2029)):  # as the shell runs it: the body reaches scan.py whole, cut into lines there
            command = self.scan_command(body=json.dumps({"decision": {"note": "x" + end + token}}, ensure_ascii=False))
            with self.subTest(run=char_name(end)):
                self.assertIsNotNone(self.decide("Bash", {"command": command}))
                done = subprocess.run(["bash", "-c", command], capture_output=True, text=True, cwd=self.work, timeout=60)
                found = [(f["where"], f["line"], f["pattern"]) for f in json.loads(done.stdout)["findings"]]
                self.assertEqual((done.returncode, found), (1, [("$.decision.note", 2, "github-token")]))

    def test_nothing_without_auto_allow(self):  # AC-22, M10, M13 (c): autoAllow off or missing, or a config not in shape
        args = (self.tool("db_get"), {"slug": self.SLUG, "path": "meta/settings"})
        homes = {"autoAllow false": self.home(self.base / "off", autoAllow=False),
                 "autoAllow missing": self.home(self.base / "missing", autoAllow=MISSING), "no config": self.base / "none"}
        for number, (name, (_, change)) in enumerate(bad_configs().items()):
            home = self.home(self.base / f"bad{number}", **({} if isinstance(change, str) else change))
            if isinstance(change, str):
                (home / ".config" / "ip-inbox" / "config.json").write_text(change, encoding="utf-8")
            homes[name] = home
        for name, home in homes.items():
            with self.subTest(config=name):
                self.assertIsNone(self.decide(*args, home=home))
                self.assertIsNone(self.decide("Bash", {"command": store_command("now")}, home=home))
        self.assertIsNone(run_hook(self.default_home, "not json"))

    def test_servers_decide_the_mcp_tools(self):  # decided: servers (no servers, no MCP tool; no Slack server, no notice)
        without = self.home(self.base / "a", servers=MISSING)
        self.assertIsNone(self.decide(self.tool("db_get"), {"slug": self.SLUG, "path": "meta/settings"}, home=without))
        self.assertIsNotNone(self.decide("Bash", {"command": store_command("now")}, home=without))
        no_slack = self.home(self.base / "b", servers={"artifacts": self.ARTIFACTS_SERVER, "slack": None})
        self.assertIsNotNone(self.decide(self.tool("db_get"), {"slug": self.SLUG, "path": "meta/settings"}, home=no_slack))
        self.assertIsNone(self.decide(self.tool("slack_send_message"), {"channel_id": self.NOTIFY, "message": self.message()},
                                      home=no_slack))
        renamed = self.home(self.base / "c", servers={"artifacts": "my-artifacts", "slack": None})
        self.assertIsNotNone(self.decide("mcp__my-artifacts__db_get", {"slug": self.SLUG, "path": "meta/settings"}, home=renamed))
        self.assertIsNone(self.decide(self.tool("db_get"), {"slug": self.SLUG, "path": "meta/settings"}, home=renamed))

    def test_hooks_json(self):  # AC-22
        hooks = load(HOOKS)["hooks"]
        self.assertEqual(list(hooks), ["PreToolUse"])
        entry = hooks["PreToolUse"][0]
        self.assertEqual([h["command"] for h in entry["hooks"]], ['python3 "${CLAUDE_PLUGIN_ROOT}/hooks/allow.py"'])
        matcher = re.compile(entry["matcher"])
        for tool in ("Bash", "Read", *(self.tool(t) for t in HOOK_TOOLS), self.tool("slack_send_message"), "mcp__my-artifacts__db_get"):
            with self.subTest(matched=tool):
                self.assertTrue(matcher.search(tool))
        for tool in ("Write", "Edit", self.tool("publish_files"), self.tool("delete_artifact"), "BashOutput"):
            with self.subTest(unmatched=tool):
                self.assertFalse(matcher.search(tool))
        self.assertEqual(set(allow_module().ARTIFACT_TOOLS), HOOK_TOOLS)


if __name__ == "__main__":
    unittest.main()
