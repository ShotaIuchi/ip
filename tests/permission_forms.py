"""The shell forms that Claude Code's permission rules refuse even when allow rules name the commands.

Not a test module (unittest's discovery loads only test*.py); the tests import it after putting this directory on the path.
The tests of every skill whose commands run under `--permission-mode dontAsk` check their command lines with `denied_forms`.
"""

from __future__ import annotations

import re
import shlex

# The one program that runs a command in a place without a `cd` (auto:task's git.md 「共通」「コマンドを走らせる場所」, and the
# canonical 「コマンドの形」 of the unattended rules): a coordinator's `cd` stays for its next calls, and a skill it calls runs in its
# conversation too. It ends with 125 when it cannot change to the place and with 127 when the command is not there.
PERL_RUN = "perl -e 'chdir shift or exit 125; exec { $ARGV[0] } @ARGV or exit 127'"

SHELL_SEPARATORS = set("();|&")
SHELL_REDIRECTS = {"<", ">", ">>", ">|", ">&", "<<", "<<<", "&>", "<&"}


def simple_commands(line: str) -> list[str]:
    """The simple commands of a shell line, as Claude Code's Bash permission rules compare them: split at `&&`, `||`, `;`, `|`,
    `&` and a group's parentheses and braces, each joined back from its words with a leading `command` dropped, then the ones a
    `$( … )` runs. A `<placeholder>` (also nested) stands for one word, `X`."""
    text = line
    while (filled := re.sub(r"<[^<>\s][^<>]*>", "X", text)) != text:
        text = filled
    lexer = shlex.shlex(text, posix=True, punctuation_chars="();<>|&")
    lexer.whitespace_split = True
    found, current = [], []
    for word in [*lexer, ";"]:
        if word and set(word) <= SHELL_SEPARATORS and word not in SHELL_REDIRECTS or word in ("{", "}") and not current:
            if current:
                found.append(re.sub(r"^command ", "", " ".join(current)))
            current = []
        else:
            current.append(word)
    inner, quote, at = [], None, 0  # the `$( … )` outside single quotes (in double quotes too)
    while at < len(text):
        if quote == "'":
            quote = None if text[at] == "'" else quote
        elif text[at] == "'" and quote is None:
            quote = "'"
        elif text[at] == '"':
            quote = None if quote == '"' else '"'
        elif text.startswith("$(", at):
            depth, end = 1, at + 2
            while end < len(text) and depth:
                depth += {"(": 1, ")": -1}.get(text[end], 0)
                end += 1
            inner.append(text[at + 2:end - 1])
            at = end
            continue
        at += 1
    return found + [command for code in inner for command in simple_commands(code)]


def denied_forms(line: str) -> list[str]:
    """The forms of a shell line that Claude Code refuses under `--permission-mode dontAsk` even when allow rules name its
    commands (auto:task's git.md 「共通」「コマンドの形」, the canonical list; found with claude 2.1.349): parentheses (a subshell or a group), a command substitution,
    a variable's expansion (but `$HOME`), a `{ …; }` group, git after `cd`, a redirect to a file (not /dev/null) after `cd`, a glob given to rm,
    `find -delete`, a name given to unset in quotes, a `$name` in single quotes in a command that starts with env (a jq program's variable);
    and, in a line that takes the Webhook's variables out for git, a command after git. Else what single quotes hold (a perl or bash -c
    program) is an argument and not looked into."""
    text = line
    while (filled := re.sub(r"<[^<>\s][^<>]*>", "X", text)) != text:
        text = filled
    bare, quote = [], None  # the line with what single quotes hold left out (a NUL where they were)
    for char in text:
        if quote == "'":
            quote = None if char == "'" else quote
            bare.append("\0" if char == "'" else "")
        elif char == "'" and quote is None:
            quote = "'"
        else:
            quote = (None if quote == '"' else '"') if char == '"' else quote
            bare.append(char)
    bare = "".join(bare)
    found = []
    unsubstituted = bare
    while (inner := re.sub(r"\$\([^()]*\)", "S", unsubstituted)) != unsubstituted:
        unsubstituted = inner
    if re.search(r"[()]", unsubstituted):
        found.append("parentheses")
    if "$(" in bare or "`" in bare:
        found.append("command substitution")
    if re.search(r"\$(?:\{|(?!HOME\b)[A-Za-z_])", bare):
        found.append("a variable")
    if re.search(r"(?:^|[;&|]\s*)\{\s", bare):
        found.append("a group")
    commands = simple_commands(line)
    if any(command.startswith("cd ") for command in commands[:next((at for at, command in enumerate(commands) if command.startswith("git ")), 0)]):
        found.append("git after cd")
    files = [target for target in re.findall(r"(?:^|[^<>&0-9])[0-9]?(?:>>|>\||>)\s*(&?[^\s;&|]+)", bare) if target != "/dev/null" and not target.startswith("&")]
    if files and any(command.startswith("cd ") for command in commands):  # without cd, a file under an Edit rule (「場所」) is let through
        found.append("a redirect after cd")
    if re.search(r"(?:^|[;&|]\s*)rm\b[^;&|]*\*", bare):
        found.append("a glob for rm")
    if re.search(r"(?:^|[;&|]\s*)find\b[^;&|]*\s-delete\b", bare):
        found.append("find -delete")
    if re.search(r"(?:^|[;&|]\s*)unset\b[^;&|]*[\0\"]", bare):
        found.append("a quoted name for unset")
    words: list[str] = []  # one simple command's pieces, what single quotes hold kept whole
    for piece in re.findall(r"'[^']*'|&&|\|\||[;|]|[^'&|;]+|&", text) + [";"]:
        if piece in ("&&", "||", ";", "|"):
            if "".join(words).lstrip().startswith("env ") and any(word.startswith("'") and re.search(r"\$[A-Za-z_]", word) for word in words):
                found.append("a name in quotes after env")
            words = []
        else:
            words.append(piece)
    if commands and commands[0].startswith("unset ") and any(command.startswith("git ") for command in commands) and not commands[-1].startswith("git "):
        found.append("git not last")
    return found
