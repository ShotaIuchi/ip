#!/usr/bin/env python3
"""The time and a random mark for the inbox skills, and a fixed wait (skills/ask/references/store.md 「スクリプト」).

Usage:
    python3 clock.py now
    python3 clock.py wait <1-5>

`now` prints {"now": <the local time in ISO 8601 with the offset>, "epoch": <the same instant in whole seconds since
the epoch>, "mark": <8 lower-case letters and digits from the secrets module>}. The skills take the time, the four
characters of a question's or an answer's ID, the mark of an idempotencyKey and the end mark of a here-document
(INBOX_EOF_<mark>) from here: a string an agent picks by itself is not random enough, and two writes with the same
idempotencyKey make the later one silently do nothing.
`wait` sleeps that many seconds (1 to 5) and prints {"waited": <seconds>}. With these two fixed commands the skills
need no `date` or `sleep`, so the hook (../hooks/allow.py) lets only these forms through.
Exit code 0, or 2 with {"error": ...} when the arguments are not one of the two forms.
"""

from __future__ import annotations

import json
import re
import secrets
import string
import sys
import time
from datetime import datetime, timezone

ALPHABET = string.ascii_lowercase + string.digits
MARK_LENGTH = 8
WAIT = re.compile(r"[1-5]")


def now() -> dict:
    epoch = int(time.time())
    local = datetime.fromtimestamp(epoch, tz=timezone.utc).astimezone()
    mark = "".join(secrets.choice(ALPHABET) for _ in range(MARK_LENGTH))
    return {"now": local.isoformat(timespec="seconds"), "epoch": epoch, "mark": mark}


def emit(result: dict) -> None:
    sys.stdout.write(json.dumps(result, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main(argv: list[str]) -> int:
    if argv == ["now"]:
        emit(now())
        return 0
    if len(argv) == 2 and argv[0] == "wait" and WAIT.fullmatch(argv[1]):
        seconds = int(argv[1])
        time.sleep(seconds)
        emit({"waited": seconds})
        return 0
    emit({"error": "引数が正しくない（now か wait <1〜5> だけ）"})
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
