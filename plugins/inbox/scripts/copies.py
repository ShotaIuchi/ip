#!/usr/bin/env python3
"""Copies of material files (record.md 「載せてはいけないもの」): made, read back and removed only here.

scan.py writes the bytes it checked to a new directory `ip-inbox-snap-…` (mode 0700, files 0600) in the copy place
`.ip-inbox-copies/` under the working directory (made 0700 with a .gitignore of `*`, so git shows none of it). inbox:ask
uploads the copies, then removes their directory with the command below in the same working directory. ../hooks/allow.py
lets upload_asset and that command through only for a copy directly in the copy place of the call's working directory
(in_place()). Every run of scan.py and of this command removes the user's copy directories there older than an hour.

Usage:
    python3 copies.py --clean DIRECTORY

prints {"cleaned": DIRECTORY} with exit code 0 (a directory already gone is fine), or {"error": ...} with exit code 2.
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import stat
import sys
import tempfile
import time

PLACE = ".ip-inbox-copies"
PREFIX = "ip-inbox-snap-"
OLD_SECONDS = 3600  # copy directories older than this are removed by the next run


class CopyError(Exception):
    pass


def place(root: str) -> str:
    """The copy place of a working directory, with the links of the working directory resolved."""
    return os.path.join(os.path.realpath(root), PLACE)


def owned_dir(path: str, mode: int | None = None) -> os.stat_result | None:
    """The lstat of a directory itself (not a link to one) of this user, with the mode when one is given; else None."""
    try:
        info = os.lstat(path)
    except OSError:
        return None
    mine = stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid()
    return info if mine and mode in (None, stat.S_IMODE(info.st_mode)) else None


def in_place(folder, root) -> bool:
    """A copy directory's name as make() gives it: `ip-inbox-snap-…`, normal, under root's copy place's own name."""
    if not (isinstance(folder, str) and isinstance(root, str)) or "\x00" in folder + root or not os.path.isabs(root):
        return False
    home = place(root)
    return (os.path.dirname(folder) == home and os.path.normpath(folder) == folder
            and os.path.basename(folder).startswith(PREFIX) and owned_dir(home) is not None)


def create(path: str, data: bytes) -> None:
    """Write a new file (never an existing one or a link) that only the user can read."""
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        os.fchmod(handle.fileno(), 0o600)
        handle.write(data)


def make(items: list[tuple[bytes, str]], root: str) -> tuple[str, list[str]]:
    """Write each (bytes, extension) to a new copy directory of root (making the copy place when it is missing)."""
    home = place(root)
    try:
        os.makedirs(home, 0o700, exist_ok=True)
        if owned_dir(home) is None:
            raise CopyError(f"{PLACE} が自分のディレクトリでない")
        with contextlib.suppress(FileExistsError):
            create(os.path.join(home, ".gitignore"), b"*\n")
        folder = tempfile.mkdtemp(prefix=PREFIX, dir=home)
    except OSError as error:
        raise CopyError(f"写しの置き場所を作れない（{error.strerror}）") from None
    paths = [os.path.join(folder, f"{number}{ext}") for number, (_, ext) in enumerate(items, 1)]
    try:
        os.chmod(folder, 0o700)
        for path, (data, _) in zip(paths, items):
            create(path, data)
    except OSError as error:
        shutil.rmtree(folder, ignore_errors=True)
        raise CopyError(f"材料の写しを作れない（{error.strerror}）") from None
    return folder, paths


def read(path, root, limit: int) -> tuple[str | None, bytes | None]:
    """(why the path is not a copy in root's copy place, None) or (None, at most limit + 1 of its bytes). A copy is a
    regular file (no link) of this user with mode 0600, in a copy directory (no link) of this user with mode 0700."""
    if not isinstance(path, str) or "\x00" in path or not os.path.isabs(path) or os.path.normpath(path) != path:
        return "絶対パスでない", None
    if not in_place(os.path.dirname(path), root) or owned_dir(os.path.dirname(path), 0o700) is None:
        return "材料の写しでない", None
    try:  # opened without waiting (a FIFO opens at once) and told by what is open, so nothing changes in between
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return "材料の写しが無い", None
    with os.fdopen(descriptor, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600:
            return "写しのファイルの形でない", None
        return None, handle.read(limit + 1)


def clean(folder, root: str) -> None:
    """Remove one copy directory of root's copy place, and nothing else (a directory already gone is fine)."""
    if not in_place(folder, root) or (os.path.lexists(folder) and owned_dir(folder) is None):
        raise CopyError("材料の写しのディレクトリでない")
    try:
        shutil.rmtree(folder)
    except FileNotFoundError:
        pass
    except OSError as error:
        raise CopyError(f"材料の写しを消せない（{error.strerror}）") from None


def sweep(root: str) -> None:
    """Remove this user's copy directories in root's copy place that are older than OLD_SECONDS (best effort)."""
    limit = time.time() - OLD_SECONDS
    try:
        entries = list(os.scandir(place(root))) if owned_dir(place(root)) else []
    except OSError:
        return
    for entry in entries:
        info = owned_dir(entry.path) if entry.name.startswith(PREFIX) else None
        if info and info.st_mtime < limit:
            shutil.rmtree(entry.path, ignore_errors=True)


def main(argv: list[str]) -> int:
    try:
        if len(argv) != 2 or argv[0] != "--clean":
            raise CopyError("引数が正しくない（--clean <写しのディレクトリ> だけ）")
        sweep(os.getcwd())
        clean(argv[1], os.getcwd())
        result, code = {"cleaned": argv[1]}, 0
    except CopyError as error:
        result, code = {"error": str(error)}, 2
    except OSError as error:  # the working directory itself is gone or unreadable
        result, code = {"error": f"作業ディレクトリを読めない（{error.strerror}）"}, 2
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False).encode("utf-8") + b"\n")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
