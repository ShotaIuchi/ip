#!/usr/bin/env python3
"""Check a question for the inbox before it is posted, and copy the checked materials (record.md 「載せてはいけないもの」).

The question comes on stdin as JSON (the arguments of inbox:ask, or what inbox:answer is about to write; record.py
matches with the same shapes). Every string in it, keys included, is matched line by line against the shapes of
skills/ask/references/secret-patterns.txt (`<name><TAB><regex>`). read_material() reads each --file: the working
directory must not be the home directory or above it, and the file must sit under it with no part of its absolute
path, as written or with links followed, naming a place that keeps secrets (case ignored). inspect() judges the bytes:
at most 32 MiB, UTF-8 text or a PNG, JPEG, GIF or WebP image (told by the content). Both are matched against the shapes,
an image read one byte to one character (latin-1), so a text behind an image's head is not let through; the compressed
texts of a PNG (zTXt, iTXt) are inflated and matched too, and a PNG whose chunks do not fill its bytes up to IEND or
whose compressed text is broken or inflates past INFLATED_MAX is refused.

When nothing is found or refused, copies.py writes the checked bytes as they are to a new copy directory in
`.ip-inbox-copies/` under the working directory. The skill uploads these copies, so a file that changes after the check
cannot put unchecked bytes in the inbox; the hook ../hooks/allow.py lets upload_asset through only for such a copy whose
bytes pass inspect() again. Every run removes the copy directories older than an hour.

Usage:
    python3 scan.py [--file PATH]... < question.json

The result is one JSON object on stdout. It says where (the item and line, or the file and line) and the name of the
shape that matched, never the matched value. A key or a file path is shown by itself only when it matches no shape (a
key also only when it is a plain name), else as `?`:
    {"ok": bool, "findings": [{"where", "line", "pattern"}], "files": [{"path", "type", "ext", "copy"}],
     "refused": [{"path", "reason"}], "copies": <the copy directory> | null}
`type` is "image" or "file" (the evidence type), `ext` the extension told by the content (".png", ".jpg", ".gif",
".webp" or ".txt"), `copy` the copy to upload (null unless ok). Exit code 0 when ok, 1 when something was found or
refused, 2 when the input could not be read ({"error": ...}).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import stat
import sys
import zlib
from pathlib import Path, PurePath

sys.dont_write_bytecode = True  # importing copies.py leaves no __pycache__ in the plugin's directory
sys.path.insert(0, str(Path(__file__).resolve().parent))
import copies  # noqa: E402  (copies.py, next to this file)

PATTERNS = Path(__file__).resolve().parent.parent / "skills" / "ask" / "references" / "secret-patterns.txt"
MAX_BYTES = 32 * 1024 * 1024  # upload_asset's limit for one file
INFLATED_MAX = 4 * 1024 * 1024  # what the compressed texts of one PNG may inflate to in all (no inflation bomb)

# Places that keep secrets: a path is refused when any of its parts, lower-cased, names one.
SECRET_DIRS = {".ssh", ".aws", ".gnupg", ".kube", ".docker", ".azure"}
SECRET_PAIRS = ((".config", "gh"), (".config", "gcloud"), (".git", "config"))
SECRET_NAMES = {".netrc", ".npmrc", ".pypirc", ".pgpass", ".dockercfg", ".vault-token", ".htpasswd", ".s3cfg"}
SECRET_WORDS = ("credentials", "kubeconfig", "secret")  # anywhere in a part's name (secrets too)
SERVICE_ACCOUNT_WORDS = ("service-account", "service_account", "serviceaccount")  # in the name of a JSON file (a key)
SECRET_PREFIXES = (".env", "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "terraform.tfstate")
SECRET_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".p8", ".jks", ".keystore", ".tfstate")

IMAGE_HEADS = ((b"\x89PNG\r\n\x1a\n", ".png"), (b"\xff\xd8\xff", ".jpg"), (b"GIF87a", ".gif"), (b"GIF89a", ".gif"))
NOT_TEXT = "UTF-8 のテキストでも画像（PNG・JPEG・GIF・WebP）でもない"
TOO_LARGE = "32 MiB を超える"
BROKEN_TEXT = "PNG の圧縮された文字（zTXt・iTXt）が壊れている"
BROKEN_PNG = "PNG のチャンクの並びが壊れている（長さがデータの終わりと合わないか、IEND で終わらない）"
LARGE_TEXT = "PNG の圧縮された文字（zTXt・iTXt）を展開すると 4 MiB を超える"
PLAIN_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")
PATTERN_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


class InputError(Exception):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message):  # a wrong argument is an unreadable input too: exit 2 with the JSON error
        raise InputError(f"引数が正しくない（{message}）")


def load_patterns() -> list[tuple[str, re.Pattern]]:
    """(name, regular expression) for each `<name><TAB><regular expression>` line of secret-patterns.txt."""
    try:
        lines = PATTERNS.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as error:
        raise InputError(f"secret-patterns.txt を読めない（{error}）") from None
    patterns = []
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        name, tab, source = line.partition("\t")
        if not tab or not PATTERN_NAME.fullmatch(name):
            raise InputError(f"secret-patterns.txt の {number} 行目が「<名前><タブ><正規表現>」でない")
        try:
            patterns.append((name, re.compile(source)))
        except re.error as error:
            raise InputError(f"secret-patterns.txt の {number} 行目が正規表現でない（{error}）") from None
    return patterns


def match_lines(text: str, patterns) -> list[tuple[int, str]]:
    """(line number, shape name) for each line of the text and each shape found in it."""
    found = []
    for number, line in enumerate(text.splitlines() or [""], 1):
        for name, pattern in patterns:
            if pattern.search(line):
                found.append((number, name))
    return found


def match_json(value, patterns, where: str = "$") -> list[dict]:
    """Findings for every string in a JSON value, keys included. The walk keeps its own stack, so any depth is fine.
    A key is shown by its name only when it is a plain name that matches no shape; else as `?`, so no value shows."""
    findings, stack = [], [(where, value)]
    while stack:
        where, value = stack.pop()
        if isinstance(value, str):
            findings += [{"where": where, "line": line, "pattern": name} for line, name in match_lines(value, patterns)]
        elif isinstance(value, list):
            stack += reversed([(f"{where}[{index}]", item) for index, item in enumerate(value)])
        elif isinstance(value, dict):
            children = []
            for key, item in value.items():
                hits = match_lines(key, patterns)
                shown = f"{where}.{key}" if PLAIN_KEY.fullmatch(key) and not hits else f"{where}.?"
                findings += [{"where": shown, "line": line, "pattern": name} for line, name in hits]
                children.append((shown, item))
            stack += reversed(children)
    return findings


def secret_place(path: str) -> bool:
    parts = [part.lower() for part in PurePath(path).parts]
    for index, part in enumerate(parts):
        if part in SECRET_DIRS or part in SECRET_NAMES or any(word in part for word in SECRET_WORDS):
            return True
        if part.startswith(SECRET_PREFIXES) or part.endswith(SECRET_SUFFIXES):
            return True
        if part.endswith(".json") and any(word in part for word in SERVICE_ACCOUNT_WORDS):
            return True
        if index and (parts[index - 1], part) in SECRET_PAIRS:
            return True
    return False


def home_or_above(top: Path) -> bool:
    """Whether the working directory is the home directory or one of its ancestors (unknown home: treated as so)."""
    try:
        home = Path.home().resolve()
    except (RuntimeError, OSError):
        return True
    return top == home or top in home.parents


def image_ext(data: bytes) -> str | None:
    for head, ext in IMAGE_HEADS:
        if data.startswith(head):
            return ext
    return ".webp" if data[:4] == b"RIFF" and data[8:12] == b"WEBP" else None


def png_texts(data: bytes) -> tuple[str | None, list[str]]:
    """(why the PNG is refused, []) or (None, the inflated texts) of its zTXt chunks and its iTXt chunks with the
    compression flag 1, inflated INFLATED_MAX at most in all. The chunks must fill the bytes exactly up to IEND, the
    last one: a chunk whose length runs past the end (cut, or a false length), no IEND, or bytes after it leave chunks
    that cannot be walked, so the PNG is refused as broken whatever the chunks' types."""
    texts, at, room, kind = [], 8, INFLATED_MAX, b""
    while at < len(data) and kind != b"IEND":
        size, kind = int.from_bytes(data[at:at + 4], "big"), data[at + 4:at + 8]
        body, at = data[at + 8:at + 8 + size], at + 12 + size
        if at > len(data):
            return BROKEN_PNG, []
        if kind not in (b"zTXt", b"iTXt"):
            continue
        _, zero, rest = body.partition(b"\x00")
        method, packed, encoding = rest[:1], rest[1:], "latin-1"
        if kind == b"iTXt":
            parts = rest[2:].split(b"\x00", 2)  # the language tag, the translated keyword, the text
            if rest[:1] not in (b"\x00", b"\x01") or len(parts) != 3:
                return BROKEN_TEXT, []
            if rest[:1] == b"\x00":  # not compressed: read with the bytes
                continue
            method, packed, encoding = rest[1:2], parts[2], "utf-8"
        if not zero or method != b"\x00":
            return BROKEN_TEXT, []
        inflater = zlib.decompressobj()
        try:
            text = inflater.decompress(packed, room + 1)
        except zlib.error:
            return BROKEN_TEXT, []
        if len(text) > room:
            return LARGE_TEXT, []
        if not inflater.eof:
            return BROKEN_TEXT, []
        room -= len(text)
        texts.append(text.decode(encoding, "replace"))
    return (None, texts) if kind == b"IEND" and at == len(data) else (BROKEN_PNG, [])


def refuse(reason: str) -> dict:
    return {"type": None, "ext": None, "findings": [], "reason": reason}


def inspect(data: bytes, patterns) -> dict:
    """What a material's bytes are: {"type", "ext", "findings": [{"line", "pattern"}], "reason"}. `type` is "image" or
    "file", `ext` the extension told by the content, `findings` the shapes found (in an image, read as latin-1, and
    in a PNG's inflated texts, counted as the lines after its bytes), `reason` why the bytes are refused (None when they
    are not; when they are, the rest are None and empty)."""
    if len(data) > MAX_BYTES:
        return refuse(TOO_LARGE)
    ext = image_ext(data)
    if ext:
        reason, texts = png_texts(data) if ext == ".png" else (None, [])
        if reason:
            return refuse(reason)
        read = "\n".join([data.decode("latin-1"), *texts])
        findings = [{"line": line, "pattern": name} for line, name in match_lines(read, patterns)]
        return {"type": "image", "ext": ext, "findings": findings, "reason": None}
    if b"\x00" in data:
        return refuse(NOT_TEXT)
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return refuse(NOT_TEXT)
    findings = [{"line": line, "pattern": name} for line, name in match_lines(text, patterns)]
    return {"type": "file", "ext": ".txt", "findings": findings, "reason": None}


def read_limited(handle) -> tuple[str | None, bytes | None]:
    if os.fstat(handle.fileno()).st_size > MAX_BYTES:
        return TOO_LARGE, None
    data = handle.read(MAX_BYTES + 1)
    return (TOO_LARGE, None) if len(data) > MAX_BYTES else (None, data)


def read_material(given: str, root: Path) -> tuple[str | None, bytes | None]:
    """(why the file is refused, None) or (None, its bytes) for one material file given under the working directory."""
    if not given or "\n" in given or "\x00" in given:
        return "パスが空か、改行か NUL がある", None
    try:
        top = root.resolve(strict=True)
    except (OSError, RuntimeError):
        return "作業ディレクトリが無い", None
    if home_or_above(top):
        return "作業ディレクトリがホームかその上にある", None
    written = os.path.normpath(os.path.join(root, given))  # the absolute path as written, before following links
    try:
        # the file the OS opens (links followed before `..`), which is what is read and copied
        resolved = (root / given).resolve(strict=True)
    except (OSError, RuntimeError):
        return "ファイルが無い", None
    if top not in resolved.parents:
        return "作業ディレクトリの外にある", None
    if secret_place(written) or secret_place(str(resolved)):
        return "秘密を置く場所にある", None
    if not resolved.is_file():
        return "ふつうのファイルでない", None
    try:  # what was checked is what is read: a file put in its place (a FIFO, a link) after the check is not
        descriptor = os.open(resolved, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                return "ふつうのファイルでない", None
            return read_limited(handle)
    except OSError as error:
        return f"読めない（{error.strerror}）", None


def scan(question, files: list[str], root: Path) -> dict:
    patterns = load_patterns()
    findings, kinds, refused, checked = match_json(question, patterns), [], [], []
    for given in files:
        shown = "?" if match_lines(given, patterns) else given  # a path never shows a credential either
        reason, data = read_material(given, root)
        result = refuse(reason) if reason else inspect(data, patterns)
        if result["reason"]:
            refused.append({"path": shown, "reason": result["reason"]})
            continue
        kinds.append({"path": shown, "type": result["type"], "ext": result["ext"], "copy": None})
        checked.append((data, result["ext"]))
        findings += [{"where": shown, **hit} for hit in result["findings"]]
    ok = not findings and not refused
    folder = None
    if ok and checked:  # copies only of what is going to be uploaded
        folder, paths = copies.make(checked, str(root))
        for kind, path in zip(kinds, paths):
            kind["copy"] = path
    return {"ok": ok, "findings": findings, "files": kinds, "refused": refused, "copies": folder}


def read_question() -> object:
    raw = sys.stdin.buffer.read()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise InputError(f"標準入力が UTF-8 でない（{error.start} バイト目）") from None
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        raise InputError(f"標準入力が JSON でない（{error.lineno} 行目 {error.colno} 文字目）") from None
    except RecursionError:
        raise InputError("標準入力の JSON の入れ子が深すぎる") from None


def emit(result: dict) -> None:
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False).encode("utf-8") + b"\n")
    sys.stdout.flush()


def main(argv: list[str]) -> int:
    try:
        parser = Parser(description="Check an inbox question and its material files before posting.")
        parser.add_argument("--file", action="append", default=[], help="a material file (repeat for each file)")
        args = parser.parse_args(argv)
        copies.sweep(os.getcwd())
        result = scan(read_question(), args.file, Path.cwd())
    except (InputError, copies.CopyError) as error:
        emit({"error": str(error)})
        return 2
    except Exception as error:  # anything else that keeps the input from being read: never an exit without the JSON
        emit({"error": f"入力を読めない（{type(error).__name__}）"})
        return 2
    emit(result)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
