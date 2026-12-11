#!/usr/bin/env python3
"""Whether ./allow.py refuses a Bash command out of the fixed forms (spec 自動の許可（フック）の「読めないとき」): a path of a
script of this plugin stands anywhere in its text (holds: in a here-document's body, in quotes, in a substitution too) and
it is not one command that only reads (reads_only). The text is not read as the shell reads it, and what is not known is
refused. holds finds a word that looks like a path (it has a /), absolute, after ~ or relative to the working directory,
that is the same file as a script (os.stat), and a script's path written out (one with blanks in it too), each after the
quotes and backslashes are taken out, and again after \\xHH, \\NNN, \\uHHHH, \\n, ... are turned into what they stand for.
A relative path after cd and a path built from a variable, a substitution, a glob or braces are not found: the deny is a
watch, not a guarantee. The time is in proportion to the length; past STATS words to look up, it counts as found."""

from __future__ import annotations

import os
import re

# What makes a command more than one simple command (pipes, redirects, substitutions, separators and a newline)
SPECIAL = frozenset("|;&<>$`(){}\n")
# The first words that only read (spec 読むだけのコマンド), the subcommands git only reads with (grep without -O; add -e,
# add -p and commit without -m open the editor of the user's settings, which the text does not name), git's global
# options that take the next word, and what makes git, rg, less or more run a command the text names.
READERS = frozenset("cat grep egrep fgrep rg ls head tail wc diff cmp less more file stat nl od xxd hexdump strings md5 "
                    "md5sum shasum sha1sum sha256sum cksum".split())
GIT_READS = frozenset("add blame cat-file commit describe diff diff-tree grep log ls-files ls-tree rev-list rev-parse "
                      "shortlog show status".split())
GIT_TAKES, GIT_RUNS = frozenset({"-C", "--git-dir", "--work-tree", "--namespace"}), ("-c", "--config-env", "--exec-path")
GIT_PAGER, RG_RUNS = re.compile(r"-[^-]*O|--op"), re.compile(r"--pre(?:=|$)|--hostname-bin")
LESS_RUNS = re.compile(r"\+|--l|-[^-]*k")  # +<commands>, --lesskey…, -k <lesskey file>: what may name a command
# The quotes and backslashes the shell takes out (and the $ of $'…' and $"…"), the escapes of $'…', echo -e and printf,
# what ends a word that may be a path, and how many words are looked up at most and how long one is.
QUOTES = re.compile(r"\$(?=['\"])|['\"\\]")
ESCAPES = re.compile(r"\\(?:x([0-9A-Fa-f]{1,2})|u([0-9A-Fa-f]{1,4})|U([0-9A-Fa-f]{1,8})|([0-7]{1,3})|[abeEfnrtv])")
BREAKS, EDGE = re.compile(r"[\s\x00;&|()<>`{}\[\]=,:]+"), re.compile(r"[\w.-]")
STATS, LONGEST = 4096, 4096


def git_reads(args: list[str]) -> bool:
    """Whether git with these words after it only reads: no -c, --config-env or --exec-path before its subcommand,
    which is in GIT_READS (grep with no -O or --open-files-in-pager)."""
    rest = iter(args)
    for word in rest:
        if word.startswith(GIT_RUNS):
            return False
        if word in GIT_TAKES:
            next(rest, None)
        elif not word.startswith("-"):
            return word in GIT_READS and not (word == "grep" and any(GIT_PAGER.match(each) for each in rest))
    return True


def reads_only(command: str) -> bool:
    """Whether a command is one command that only reads: none of SPECIAL in it, and its first word, as written (no
    assignment before it, no quote, no path), in READERS (rg with no --pre or --hostname-bin, less and more with no +,
    --l… or -k) or git whose subcommand only reads (git_reads)."""
    if any(character in SPECIAL for character in command):
        return False
    # the words, split at blanks and tabs only, as the shell does; the quotes and backslashes out of all but the first (a
    # quoted blank splits a word here too: that may only make a reader look like none)
    first, *args = re.split(r"[ \t]+", command.strip(" \t"))
    args = [QUOTES.sub("", word) for word in args]
    if first == "git":
        return git_reads(args)
    if first == "rg":
        return not any(RG_RUNS.match(word) for word in args)
    if first in ("less", "more"):
        return not any(LESS_RUNS.match(word) for word in args)
    return first in READERS


def unescaped(text: str) -> str:
    """text with \\xHH, \\NNN, \\uHHHH and \\UHHHHHHHH turned into the characters they stand for, \\n, \\t, … into a blank."""
    def one(found) -> str:
        number = next(((value, base) for value, base in zip(found.groups(), (16, 16, 16, 8)) if value), None)
        code = int(*number) if number else 32
        return chr(code) if 0 < code <= 0x10FFFF else " "
    return ESCAPES.sub(one, text)


def readings(command: str) -> list[str]:
    """The texts a path is looked for in: the command with its line continuations joined and quotes and backslashes taken
    out, and the same after its escapes are turned into characters."""
    joined = command.replace("\\\n", "")
    return [QUOTES.sub("", joined), QUOTES.sub("", unescaped(joined))]


def same_file(word: str, cwd, files: frozenset) -> bool:
    """Whether word is the path of one of files ((st_dev, st_ino)), ~ expanded, relative to cwd if it is not absolute.
    A word the OS cannot look up (too long, NUL, no such file, …) is none of them."""
    if len(word) > LONGEST:
        return False
    try:
        path = os.path.expanduser(word)
        if not os.path.isabs(path) and isinstance(cwd, str) and os.path.isabs(cwd):
            path = os.path.join(cwd, path)
        found = os.stat(path)
    except (OSError, ValueError):  # ValueError: a NUL, or a character the file system cannot encode
        return False
    return (found.st_dev, found.st_ino) in files


def written(text: str, path: str) -> bool:
    """Whether path stands in text as a path of its own: no letter, digit, _, . or - next to it on either side."""
    start = text.find(path)
    while start >= 0:
        before, after = text[start - 1:start], text[start + len(path):start + len(path) + 1]
        if not EDGE.fullmatch(before or " ") and not EDGE.fullmatch(after or " "):
            return True
        start = text.find(path, start + 1)
    return False


def holds(command: str, cwd, files: frozenset, paths: tuple) -> bool:
    """Whether a path of a script stands in command: a word with a / that is one of files (same_file), or one of paths
    (the scripts' absolute paths) or their paths relative to cwd written out. Past STATS words to look up: True."""
    texts, names = readings(command), set(paths)
    if isinstance(cwd, str) and os.path.isabs(cwd):
        names.update(os.path.relpath(path, cwd) for path in paths)
    if any(written(text, name) for text in texts for name in names):
        return True
    looked = {word for text in texts for word in BREAKS.split(text) if "/" in word}
    if len(looked) > STATS:
        return True
    return any(same_file(word, cwd, files) for word in looked)
